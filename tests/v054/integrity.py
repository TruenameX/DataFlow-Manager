"""Read-only public-file and diagnostics scan. Never echo matches or driver exceptions."""
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
from secrets import token_hex
import subprocess
import sys
import tarfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KEY = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
NAMES = {"password", "admin_password", "admin-password", "test_password", "root_password",
         "secret_key", "access_key", "session_token", "fernet_key", "passphrase", "wallet_password",
         "private_key", "sa-password", "token", "admin-password.txt"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL)


def known_values():
    spec = spec_from_file_location("baseline_integrity", HERE.parent / "v053/integrity.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    prior = module.fixture_secrets()
    current = set()

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if (key.lower() in NAMES and isinstance(item, str) and len(item) >= 16
                        and not (key == "private_key" and not KEY.search(item.encode()))):
                    current.add(item.strip().encode())
                elif isinstance(item, (dict, list)):
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    for base in [HERE / ".private", *(ROOT / ".secrets").glob("*054*")]:
        if base.is_symlink():
            raise RuntimeError("unexpected symlink")
        for path in base.rglob("*"):
            if (path.is_symlink() or not path.is_file() or path.stat().st_size > 1048576
                    or "data" in path.relative_to(base).parts):
                continue
            if path.suffix == ".json" and path.name not in {"people.json", "check.json", "_manifest.json"}:
                collect(json.loads(path.read_bytes()))
            if path.name in NAMES or path.suffix in {".key", ".p12"} or path.name == "host":
                data = path.read_bytes().strip()
                if len(data) >= 16:
                    current.add(data)
            if path.name == "account":
                current.add(path.read_bytes().strip().split(b":", 1)[1])
    if len(current) < 8 or any(len(v) < 12 for v in current):
        raise RuntimeError("incomplete v054 fixture inputs")
    return prior, current


def detection(data, secrets):
    return bool(KEY.search(data)) or any(secret in data for secret in secrets)


def canaries():
    from dataflow_manager.connectors.configuration import S3Auth
    from dataflow_manager.connectors.sftp import SFTPAuth
    from pydantic import ValidationError
    values = [token_hex(24) for _ in range(6)]
    probes = {value.encode() for value in values}
    for value in probes:
        assert detection(b"log=" + value + b" end", probes)
    assert detection(b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----", probes)
    assert not detection(b"safe callback", probes)
    models = [S3Auth(access_key=values[0], secret_key=values[1], session_token=values[2]),
              SFTPAuth(username="synthetic", password=values[3]),
              SFTPAuth(username="synthetic", private_key=values[4], passphrase=values[5])]
    for model in models:
        assert not detection((repr(model) + model.model_dump_json()).encode(), probes)
    try:
        SFTPAuth(username="synthetic", private_key=values[4], password=values[3])
    except ValidationError as error:
        assert not detection(str(error).encode(), probes)
    else:
        raise AssertionError("conflicting authentication accepted")
    return len(probes)


def main():
    if not __debug__:
        raise RuntimeError("assertions required")
    evidence = HERE / "integrity.json"
    prior, current = known_values()
    secrets = prior | current
    counters = Counter()
    hits = Counter()
    archives = []
    count = canaries()

    def check(group, data):
        counters[group] += 1
        if detection(data, secrets):
            hits[group] += 1

    paths = set(git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0"))
    for raw in sorted(paths - {b""}):
        path = ROOT / raw.decode("utf8")
        if path.is_symlink():
            raise RuntimeError("unexpected public symlink")
        if path.is_file():
            check("git_visible", path.read_bytes())

    for folder in (HERE / ".private", ROOT / "frontend/test-results", ROOT / ".pytest_cache",
                   ROOT / ".npm-cache/_logs", ROOT / "frontend/dist", ROOT / "src/dataflow_manager/static",
                   *(ROOT / ".secrets").glob("*054*")):
        if folder.is_symlink():
            raise RuntimeError("unexpected diagnostic symlink")
        for path in folder.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            if folder.name in {"dist", "static", ".pytest_cache", "test-results"}:
                check("build_and_cache", path.read_bytes())
            elif (path.suffix.lower() in {".log", ".tmp", ".txt", ".out", ".trace", ".err", ".png", ".html"}
                  or path.name in ("run.json", "engine-failure.json") or "traceback" in path.name):
                check("diagnostics", path.read_bytes())
    for path in ROOT.iterdir():
        if not path.is_symlink() and path.is_file() and path.suffix in {".log", ".out", ".tmp", ".err"}:
            check("diagnostics", path.read_bytes())

    for path in (ROOT / "dist/dataflow_manager-0.5.4.dev0-py3-none-any.whl",
                 ROOT / "dist/dataflow_manager-0.5.4.dev0.tar.gz"):
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("missing package")
        archives.append({"file": path.name, "sha256": sha256(path.read_bytes()).hexdigest()})
        if path.suffix == ".whl":
            with ZipFile(path) as archive:
                for item in archive.infolist():
                    if not item.is_dir():
                        check("wheel", archive.read(item))
        else:
            with tarfile.open(path) as archive:
                for item in archive:
                    if item.issym() or item.islnk():
                        raise RuntimeError("unexpected archive link")
                    if item.isfile():
                        check("sdist", archive.extractfile(item).read())
    assert counters["diagnostics"] and counters["wheel"] and counters["sdist"]
    refs = {tag: git("rev-parse", tag + "^{}").decode().strip() for tag in
            ("v0.1.0", "v0.2.0", "v0.3.0", "v0.4.0", "v0.5.0", "v0.5.1", "v0.5.2", "v0.5.3")}
    expected = json.loads((HERE.parent / "v053/release-integrity.json").read_text())["stable_release_commits"]
    assert all(refs[k] == value for k, value in expected.items())
    assert refs["v0.5.3"].startswith("ecc4892") and git("cat-file", "-t", "v0.5.3").strip() == b"tag"
    historical = git("diff", "--name-only", "v0.5.3", "--", "tests/v053", "tests/v052", "tests/v051",
                     "tests/v05", "tests/v04", "tests/v03", "tests/v02", "tests/ui_scaling", "tests/release_acceptance")
    # The trusted ID set gained Local/SFTP/HDFS. No historical evidence is writable.
    unexpected = set(historical.splitlines()) - {b"tests/v053/test_sdk.py"}
    result = dict(status="FAIL" if hits or unexpected else "PASS", scopes=dict(counters), hits_by_scope=dict(hits),
        known_values=len(secrets), legacy_helper_values=len(prior), v054_values=len(current),
        synthetic_canaries_checked=count, archives=archives, tags=refs,
        historical_test_paths_changed=len(historical.splitlines()),
        registry_id_assertion_updated=b"tests/v053/test_sdk.py" in historical.splitlines(),
        unexpected_historical_changes=len(unexpected),
        scope="Current Git-visible working files, unpacked wheel/sdist, project build assets, selected diagnostics. "
              "Exact retained fixture values and private key PEM markers only. Control inputs overlap. "
              "No assurance for erased temporary secrets, remote copies, transformed fragments, image OCR, Git history or system logs.")
    evidence.write_text(json.dumps(result, indent=2) + "\n")
    print(result["status"], "counts", dict(counters), "matches", dict(hits), "historical changes", len(historical.splitlines()))
    return int(bool(hits or unexpected))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("INCOMPLETE", type(exc).__name__)
        sys.exit(1)
