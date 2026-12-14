"""Disposable native loopback MinIO. No inherited server config, shared data or keys."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from ipaddress import ip_network
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from time import monotonic, sleep

from dataflow_manager.connectors.configuration import S3Auth, S3Config
from dataflow_manager.connectors.formats import REGISTRY, read_batches, write_batch
from dataflow_manager.connectors.network import pinned_destination, pinned_pool
from dataflow_manager.connectors.s3 import S3Connector
from dataflow_manager.connectors.sdk import Operation, ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy, NetworkTarget

HERE = Path(__file__).resolve().parent
BINARY = HERE.parent / "v051/.private/bin/minio"
DIGEST = "4759080aeef7385aaceaac1131c30aaeb99605921553967dc6d3ef4e16ac64f9"
BUCKET = "dfm-v054"
HOST = "127.0.0.1"


@dataclass(repr=False)
class Stand:
    connector: S3Connector
    config: S3Config
    auth: S3Auth
    policy: NetworkPolicy
    ca_file: str
    work: Path
    version: str

    def client(self):
        return S3Connector(self.config, self.auth, policy=self.policy, ca_file=self.ca_file)


def _session(config, root, policy, ca_file):
    """Issue a short-lived session limited to this disposable bucket."""
    import boto3
    from botocore.config import Config
    arn = "arn:aws:s3:::" + config.bucket
    scope = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:ListBucketMultipartUploads",
                                       "s3:GetBucketVersioning"], "Resource": [arn]},
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:GetObjectVersion", "s3:PutObject",
            "s3:ListMultipartUploadParts", "s3:AbortMultipartUpload"], "Resource": [arn + "/runs/*"]}]}
    endpoint = f"https://{HOST}:{config.port}"
    with closing(boto3.session.Session().client("sts", endpoint_url=endpoint, region_name=config.region,
            aws_access_key_id=root.access_key.get_secret_value(),
            aws_secret_access_key=root.secret_key.get_secret_value(),
            verify=ca_file, config=Config(connect_timeout=3, read_timeout=8, proxies={},
                retries={"total_max_attempts": 1}, ignore_configured_endpoint_urls=True))) as sts:
        transport = sts._endpoint.http_session
        transport._manager.clear()
        transport._manager = pinned_pool(pinned_destination(policy, HOST, config.port), ca_file)
        try:
            data = sts.assume_role(RoleArn="arn:aws:iam::123456789012:role/preview",
                RoleSessionName="dfm-v054", DurationSeconds=3600,
                Policy=json.dumps(scope, separators=(",", ":")))["Credentials"]
            return S3Auth(access_key=data["AccessKeyId"], secret_key=data["SecretAccessKey"],
                          session_token=data["SessionToken"])
        except Exception:
            raise RuntimeError("MINIO_STS_UNAVAILABLE") from None


@contextmanager
def minio():
    """Only the checksum-verified executable is reused from v051."""
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("v054_tls", HERE.parent / "v05/tls.py")
    tls = module_from_spec(spec)
    spec.loader.exec_module(tls)
    if BINARY.is_symlink() or sha256(BINARY.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("MINIO_BINARY_NOT_VERIFIED")
    private = HERE / ".private"
    private.mkdir(mode=0o700, exist_ok=True)
    if private.is_symlink() or private.stat().st_mode & 0o077:
        raise RuntimeError("INSECURE_TEST_ROOT")
    with TemporaryDirectory(dir=private, prefix="minio-") as tmp:
        work = Path(tmp)
        ca, cert, key = tls.write_tls(work / "tls")
        certs = work / "certs"
        certs.mkdir(mode=0o700)
        cert.rename(certs / "public.crt")
        key.rename(certs / "private.key")
        for name in ("user", "password"):
            with open(work / name, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
                stream.write(token_hex(16 if name == "user" else 32))
        root = S3Auth(access_key=(work / "user").read_text(), secret_key=(work / "password").read_text())
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            port = listener.getsockname()[1]
        policy = NetworkPolicy((NetworkTarget(HOST, frozenset([port]), (ip_network("127.0.0.1/32"),)),))
        config = S3Config(host=HOST, port=port, bucket=BUCKET, prefixes=("runs/",))
        env = {"PATH": os.defpath, "HOME": tmp, "MINIO_ROOT_USER_FILE": str(work / "user"),
               "MINIO_ROOT_PASSWORD_FILE": str(work / "password"), "MINIO_BROWSER": "off",
               "MINIO_UPDATE": "off", "MINIO_CALLHOME_ENABLE": "off"}
        version = subprocess.check_output([BINARY, "--version"], cwd=tmp, env=env,
                                          stderr=subprocess.DEVNULL, text=True).splitlines()[0]
        process = subprocess.Popen([BINARY, "server", str(work / "data"), "--address", f"{HOST}:{port}",
                                    "--console-address", f"{HOST}:0", "--certs-dir", str(certs)],
                                   cwd=tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with S3Connector(config, root, policy=policy, ca_file=str(ca)) as admin:
                until = monotonic() + 20
                while True:
                    if process.poll() is not None or monotonic() > until:
                        raise RuntimeError("MINIO_START_FAILED")
                    try:
                        admin.client.list_buckets()
                        break
                    except Exception:
                        sleep(0.25)
                admin.client.create_bucket(Bucket=BUCKET)
                admin.client.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
            auth = _session(config, root, policy, str(ca))
            with S3Connector(config, auth, policy=policy, ca_file=str(ca)) as connector:
                connector.check()
                yield Stand(connector, config, auth, policy, str(ca), work, version)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def operation(fmt):
    return Operation(write_granted=True, confirmed=True, privileges=frozenset({"put_object"}),
                     mode="create", format=fmt, conditional_create_verified=True)


def check_concurrent(stand, *, multipart):
    key = "runs/race-multipart" if multipart else "runs/race-put"
    barrier = Barrier(2)
    n = (8 << 20) + 16 if multipart else 256

    def attempt(mark):
        path = stand.work / (key[5:] + str(mark))
        path.write_bytes(bytes([mark]) * n)
        with stand.client() as instance:
            barrier.wait(timeout=15)
            try:
                instance.put_new(key, path, operation("csv"))
                return mark
            except ConnectorError as error:
                if error.code != "object_exists":
                    raise
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [result for result in pool.map(attempt, (65, 66)) if result is not None]
    assert len(winners) == 1
    dest = stand.work / ("result-" + key[5:])
    stand.connector.download(key, dest)
    assert dest.read_bytes() == bytes(winners) * n
    assert not stand.connector._call("list_multipart_uploads", Prefix=key).get("Uploads")


def verify(stand):
    import pyarrow as pa
    import boto3
    connector = stand.connector
    evidence = {"version": stand.version, "binary_sha256": DIGEST, "boto3": boto3.__version__,
                "transport": "pinned loopback HTTPS, synthetic IP SAN, scoped STS AssumeRole (3600 s)",
                "formats": {}}
    assert connector.versioning() == "Enabled"
    evidence["versioning"] = "Enabled"
    try:
        connector._call("put_object", Key="forbidden/test", Body=b"synthetic")
    except ConnectorError as error:
        assert error.code == "authentication_error"
    else:
        raise AssertionError("UNEXPECTED_PRIVILEGE")
    for fmt in REGISTRY:
        expected = [{"id": 1, "name": "Москва"}, {"id": 2, "name": ""}, {"id": 3, "name": None}]
        batch = pa.RecordBatch.from_pylist(expected)
        prefix = f"runs/{fmt}/"
        key = prefix + "part." + fmt
        path = stand.work / fmt
        write_batch(path, batch, fmt)
        obj = connector.put_new(key, path, operation(fmt))
        assert obj["version_id"] not in (None, "null")
        head = connector.metadata(key)
        assert head["version_id"] == obj["version_id"]
        assert connector.read_range(key, 1, 5, expected=head) == path.read_bytes()[1:6]
        try:
            connector.read_range(key, 1, 5, expected=dict(head, version_id="wrong"))
        except ConnectorError as exc:
            assert exc.code == "schema_drift"
        else:
            raise AssertionError("STALE_VERSION_ACCEPTED")
        assert [r["key"] for r in connector.discover(prefix=prefix)["items"]] == [key]
        assert connector.sample(key) == path.read_bytes()[:65536]
        if fmt == "parquet":
            assert connector.parquet_schema(key)[0] == batch.schema
        effect = connector.publish(prefix, [obj], stand.work / (fmt + ".manifest"), operation(fmt))
        assert effect.published_objects == (key,)
        assert connector.manifest(prefix + "_manifest.json", prefix)[0] == [obj]
        dest = stand.work / ("download." + fmt)
        connector.download(key, dest, expected=obj)
        assert sha256(dest.read_bytes()).digest() == sha256(path.read_bytes()).digest()
        assert [row for b in read_batches(dest, fmt, batch.schema, batch_rows=2)
                for row in b.to_pylist()] == expected
        evidence["formats"][fmt] = {"write": "PASS", "read": "PASS", "bytes": obj["size"],
                                    "exact_rows": len(expected), "version_id": True, "range": True, "stale_version_denied": True, "manifest": True}
    children = []
    cursor = None
    for _ in range(10):
        page = connector.discover(cursor=cursor, limit=2)
        children.extend(page["prefixes"])
        cursor = page["cursor"]
        if not cursor:
            break
    assert sorted(children) == sorted(f"runs/{fmt}/" for fmt in REGISTRY)
    check_concurrent(stand, multipart=False)
    check_concurrent(stand, multipart=True)
    count = 0

    def cancel():
        nonlocal count
        count += 1
        if count == 3:
            raise ConnectorError("cancelled")

    try:
        connector.put_new("runs/cancel", stand.work / "race-multipart65", operation("csv"), cancel=cancel)
    except ConnectorError as error:
        assert error.code in ("cancelled", "unknown_write_result") and count == 3
        evidence["cancel_outcome"] = error.code
    else:
        raise AssertionError("CANCEL_IGNORED")
    assert not connector._call("list_multipart_uploads", Prefix="runs/").get("Uploads")
    assert not connector.discover(prefix="runs/cancel")["items"]
    # Journal replay after process loss must not touch a second uploader on the same key.
    key = "runs/recovery"
    first, second = [connector._call("create_multipart_upload", Key=key)["UploadId"] for _ in range(2)]
    with stand.client() as restarted:
        try:
            restarted.recover_uploads([key])
        except ConnectorError as exc:
            assert exc.code == "cleanup_failed"
        else:
            raise AssertionError("RECOVERY_WITHOUT_ID")
        assert restarted.recover_uploads([key], first)["aborted_uploads"] == 1
        remaining = connector._call("list_multipart_uploads", Prefix=key)["Uploads"]
        assert [v["UploadId"] for v in remaining] == [second]
        assert restarted.recover_uploads([key], second)["aborted_uploads"] == 1
        assert not connector._call("list_multipart_uploads", Prefix=key).get("Uploads")
    evidence["recovery_requires_upload_id_preserves_other_session"] = "PASS"
    evidence.update({"concurrent_conditional_put": "PASS", "concurrent_conditional_multipart": "PASS",
                     "cancel_after_part_and_abort_verified": "PASS", "prefix_pagination": "PASS",
                     "scoped_credential_denial": "PASS", "sample_range_and_parquet_footer": "PASS"})
    return evidence


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("ASSERTIONS_REQUIRED")
    with minio() as stand:
        results = verify(stand)
    assert not stand.work.exists()
    results["lifecycle"] = "terminated and removed unique disposable tree"
    (HERE / "minio-results.json").write_text(json.dumps(results, indent=2) + "\n")
    print("PASS disposable MinIO, seven formats and conditional creation")
