"""Flows 5–7. Fresh, sequential, disposable SQL servers and isolated SFTP paths."""
import asyncio
from contextlib import contextmanager
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import sleep, monotonic
import traceback
from uuid import uuid4

from live import Harness, Stand, HERE, simple, remote_info, EXPECTED
from postgres import docker, write_tls
from dataflow_manager.connectors.metadata import ch_object, relational_object

IMAGES = {"clickhouse": "clickhouse/clickhouse-server:25.8", "mysql": "mysql:8.4", "mariadb": "mariadb:11.4"}
NUMBERS = {"clickhouse": 5, "mariadb": 6, "mysql": 7}


def clickhouse(work, password):
    (work / "config.xml").write_text("""<clickhouse>
        <logger><level>warning</level><console>true</console></logger>
        <https_port>8443</https_port><listen_host>0.0.0.0</listen_host>
        <path>/var/lib/clickhouse/</path><tmp_path>/var/lib/clickhouse/tmp/</tmp_path>
        <user_directories><users_xml><path>/fixture/users.xml</path></users_xml></user_directories>
        <openSSL><server><certificateFile>/fixture/tls/server.pem</certificateFile>
        <privateKeyFile>/fixture/tls/server.key</privateKeyFile></server></openSSL>
        <max_server_memory_usage>1073741824</max_server_memory_usage>
        <mark_cache_size>67108864</mark_cache_size><uncompressed_cache_size>16777216</uncompressed_cache_size>
        <background_schedule_pool_size>8</background_schedule_pool_size>
        <background_buffer_flush_schedule_pool_size>4</background_buffer_flush_schedule_pool_size>
        <background_message_broker_schedule_pool_size>4</background_message_broker_schedule_pool_size>
        <background_distributed_schedule_pool_size>4</background_distributed_schedule_pool_size>
        <background_pool_size>16</background_pool_size></clickhouse>""")
    (work / "users.xml").write_text(f"""<clickhouse><profiles><default><max_memory_usage>268435456</max_memory_usage>
        <log_queries>0</log_queries></default></profiles><users><synthetic>
        <password_sha256_hex>{sha256(password.encode()).hexdigest()}</password_sha256_hex>
        <networks><ip>::/0</ip></networks><profile>default</profile><quota>default</quota></synthetic></users>
        <quotas><default><interval><duration>3600</duration><queries>0</queries><errors>0</errors>
        <result_rows>0</result_rows><read_rows>0</read_rows><execution_time>0</execution_time>
        </interval></default></quotas></clickhouse>""")
    return ["--user", "0:0", "-v", f"{work}:/fixture:ro", "--tmpfs", "/var/lib/clickhouse:rw,size=536870912",
            "--entrypoint", "/usr/bin/clickhouse-server"], ["--config-file=/fixture/config.xml"]


def mysql(work, password, ident):
    (work / "root_password").write_text(uuid4().hex)
    (work / "init").mkdir()
    seed = "INSERT INTO people VALUES (1,'alpha'),(2,'002'),(3,NULL);" if ident == "mariadb" else ""
    (work / "init" / "fixture.sql").write_text(
        "CREATE DATABASE synthetic CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;\n"
        "USE synthetic;\nCREATE TABLE people(id BIGINT NOT NULL PRIMARY KEY,name TEXT) ENGINE=InnoDB;\n"
        + seed + "\nCREATE USER 'synthetic'@'%' IDENTIFIED BY '" + password + "' REQUIRE SSL;\n"
        "GRANT SELECT,INSERT,SHOW VIEW ON synthetic.* TO 'synthetic'@'%';\n")
    (work / "server.cnf").write_text("""[mysqld]
ssl-ca=/etc/dfm/tls/ca.pem
ssl-cert=/etc/dfm/tls/server.pem
ssl-key=/etc/dfm/tls/server.key
require_secure_transport=ON
skip-name-resolve=ON
character-set-server=utf8mb4
collation-server=utf8mb4_bin
max_connections=30
innodb_buffer_pool_size=64M
performance_schema=OFF
""")
    # The container's mysql UID must read mounted files, outside the container
    # they remain beneath the unique mode-0700 parent.
    for path in work.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)
    return ["-e", ident.upper() + "_ROOT_PASSWORD_FILE=/run/secrets/root_password",
            "-v", f"{work}/root_password:/run/secrets/root_password:ro",
            "-v", f"{work}/tls:/etc/dfm/tls:ro", "-v", f"{work}/server.cnf:/etc/mysql/conf.d/dfm.cnf:ro",
            "-v", f"{work}/init:/docker-entrypoint-initdb.d:ro", "--tmpfs", "/var/lib/mysql:rw,size=805306368"], []


@contextmanager
def database(h, ident):
    uid = uuid4().hex[:12]
    image = docker("image", "inspect", "--format", "{{.Id}}", IMAGES[ident])
    with TemporaryDirectory(dir=h.dir) as tmp:
        work = Path(tmp)
        ca, _, _ = write_tls(work / "tls")
        h.ca.write_bytes(h.ca.read_bytes() + ca.read_bytes())
        password = uuid4().hex
        ch = ident == "clickhouse"
        args, command = clickhouse(work, password) if ch else mysql(work, password, ident)
        expose = "8443" if ch else "3306"
        container = docker("run", "-d", "--label", "dfm.v054=" + uid, "--name", "dfm054-" + ident + "-" + uid,
            "--memory", "1280m", "--cpus", "2", "--pids-limit", "512", "--log-driver", "none",
            "-p", "127.0.0.1::" + expose, *args, image, *command)
        try:
            port = int(docker("port", container, expose + "/tcp").split(":")[-1])
            assert port not in (5432, 3306)
            config = dict(host="127.0.0.1", port=port, database="default" if ch else "synthetic")
            h.register(ident, config, dict(username="synthetic", password=password), "password")
            for _ in range(100):
                if docker("inspect", "--format", "{{.State.Running}}", container) != "true":
                    raise RuntimeError("SQL_STAND_STOPPED")
                try:
                    with h.client(ident) as db:
                        db.check()
                        version = db.client.server_version if ch else db.server_version
                    break
                except Exception:
                    sleep(0.5)
            else:
                raise RuntimeError("SQL_STAND_TIMEOUT")
            yield dict(version=version, image=image, run_id=uid, port=port)
        finally:
            assert docker("inspect", "--format", '{{index .Config.Labels "dfm.v054"}}', container) == uid
            docker("rm", "-f", "-v", container)


async def flow(h, ident, result):
    ch = ident == "clickhouse"
    with h.client(ident) as db:
        if ch:
            db.client.command("CREATE TABLE people(id Int64,name Nullable(String)) ENGINE=MergeTree ORDER BY id")
            obj = ch_object(h.ids[ident], db.metadata("people"))
        else:
            obj = relational_object(h.ids[ident], db.metadata({"name": "people"}))
    table = h.bind(ident, obj)
    label = NUMBERS[ident]
    if ident == "mariadb":
        prefix = h.uid + "/out/"
        graph = simple(table, h.file("sftp", prefix, "avro"))
    else:
        fmt = "csv" if ch else "jsonl"
        graph = simple(h.file("sftp", h.uid + "/people." + fmt, fmt), table)
    begin = monotonic()
    run = await h.flow(label, graph)
    result.update(execution_id=run["id"], duration=round(monotonic() - begin, 3))
    if ident == "mariadb":
        import fastavro
        key = prefix + str(h.run_ids[-1]) + "/target/part-00000.avro"
        path = h.dir / "verify.avro"
        with h.client("sftp") as storage:
            storage.download(key, path, max_bytes=65536, expected=storage.stat(key), cancel=lambda: None)
        with path.open("rb") as src:
            actual = sorted((v["id"], v["name"]) for v in fastavro.reader(src))
        result["verification"] = "SFTP download and independent fastavro OCF reader"
    else:
        query = "SELECT id,name FROM people ORDER BY id"
        with h.client(ident) as db:
            if ch:
                actual = list(db.client.query(query).result_rows)
            else:
                with db.client.cursor() as cursor:
                    cursor.execute(query)
                    actual = list(cursor.fetchall())
        result["verification"] = "Native SELECT ORDER BY id outside ETL reader"
    assert actual == EXPECTED
    result.update(rows=len(actual), exact=True, status="PASS")


async def main(pg_uid, selected):
    logging.disable(logging.CRITICAL)  # No raw driver diagnostics during readiness.
    os.umask(0o077)
    h = Harness(Stand(pg_uid))
    info = remote_info(json.loads((HERE / "remote-sftp.json").read_text())["id"])
    report = HERE / "sql-storage-results.json"
    results = json.loads(report.read_text()) if report.exists() else {}
    try:
        await h.start()
        h.register("sftp", info["config"], info["auth"], "password")
        h.seed()
        with h.client("sftp") as storage:
            storage.mkdir(h.uid)
            for name in ("people.csv", "people.jsonl"):
                storage.put(h.uid + "/" + name, h.root / name, cancel=lambda: None)
        for ident in selected:
            print("start", ident, flush=True)
            with database(h, ident) as resource:
                await flow(h, ident, resource)
            resource.update(sql_container_removed=True, sql=ident, pg=pg_uid, sftp=info["id"], folder=h.uid)
            results[str(NUMBERS[ident])] = resource
            report.write_text(json.dumps(results, indent=2) + "\n")
            print("verified", ident, flush=True)
    finally:
        if h.controller:
            await h.controller.shutdown()
        h.engine.dispose()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("ASSERTIONS_REQUIRED")
    try:
        asyncio.run(main(sys.argv[1], sys.argv[2:] or NUMBERS))
    except Exception as exc:
        print(type(exc).__name__, getattr(exc, "code", ""), [(Path(f.filename).name, f.lineno)
              for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
