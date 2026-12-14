"""Flow 4. Only the previously tested local Developer image is eligible."""
import asyncio
from contextlib import contextmanager
from ipaddress import ip_network
import json
import logging
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import sleep, monotonic
import traceback
from uuid import uuid4
from zipfile import ZipFile
from defusedxml.ElementTree import fromstring

from live import Harness, Stand, HERE, simple
from postgres import docker
from dataflow_manager.connectors.configuration import SQLServerConfig, PasswordAuth
from dataflow_manager.connectors.mssql import SQLServerConnector
from dataflow_manager.connectors.metadata import relational_object
from dataflow_manager.security.network_policy import NetworkPolicy, NetworkTarget

sys.path.append(str(HERE.parent / "v052"))
from mssql_stand import tls

IMAGE = "mcr.microsoft.com/mssql/server@sha256:aa8b3d8c1fcfbc2613c30c9f47df4cdb83cca7d1af3793809be23d9268dc8aff"
EXPECTED = [(1, "Москва"), (2, "002"), (3, None), (4, "=1+2")]


@contextmanager
def database(h):
    uid = uuid4().hex[:12]
    ref = json.loads((HERE.parent / "v052/mssql-reference.json").read_text())
    assert ref["image"] == IMAGE
    assert docker("image", "inspect", "--format", "{{.Id}}", IMAGE) == ref["image_id"]
    with TemporaryDirectory(dir=h.dir) as tmp:
        work = Path(tmp)
        ca, _, _ = tls(work / "tls")
        h.ca.write_bytes(h.ca.read_bytes() + ca.read_bytes())
        sa = "Aa9!" + uuid4().hex
        password = "Aa9!" + uuid4().hex
        (work / "container.env").write_text("ACCEPT_EULA=Y\nMSSQL_PID=Developer\nMSSQL_SA_PASSWORD=" +
                                           sa + "\nMSSQL_MEMORY_LIMIT_MB=2048\n")
        (work / "mssql.conf").write_text("[network]\ntlscert=/fixture/server.pem\ntlskey=/fixture/server.key\n"
            "tlsprotocols=1.2\nforceencryption=1\n[telemetry]\ncustomerfeedback=false\n")
        container = docker("run", "-d", "--pull", "never", "--name", "dfm054-sqlserver-" + uid,
            "--label", "dfm.v054=" + uid, "--user", "0:0", "--memory", "3g", "--cpus", "2",
            "--pids-limit", "512", "--log-driver", "none", "-p", "127.0.0.1::1433",
            "--env-file", str(work / "container.env"), "-v", f"{work}/tls:/fixture:ro",
            "-v", f"{work}/mssql.conf:/var/opt/mssql/mssql.conf:ro", IMAGE)
        try:
            port = int(docker("port", container, "1433/tcp").split(":")[-1])
            assert port not in (1433, 5432)
            policy = NetworkPolicy((NetworkTarget("127.0.0.1", frozenset([port]), (ip_network("127.0.0.1/32"),)),))
            config = dict(host="127.0.0.1", port=port, schema_name="etl")

            def admin(db):
                return SQLServerConnector(SQLServerConfig(**config, database=db),
                    PasswordAuth(username="sa", password=sa), policy=policy, ca_file=str(ca))

            for _ in range(120):
                if docker("inspect", "--format", "{{.State.Running}}", container) != "true":
                    raise RuntimeError("MSSQL_STOPPED")
                try:
                    db = admin("master")
                    break
                except Exception:
                    sleep(0.5)
            else:
                raise RuntimeError("MSSQL_TIMEOUT")
            with db:
                version = db.server_version
                assert version == ref["server_version"]
                db.connection.autocommit = True
                with db.connection.cursor() as cur:
                    cur.execute("CREATE DATABASE synthetic")
                    cur.execute("CREATE LOGIN fixture WITH PASSWORD='" + password + "'")
            with admin("synthetic") as owner:
                with owner.connection.cursor() as cur:
                    cur.execute("CREATE SCHEMA etl")
                    cur.execute("CREATE USER fixture FOR LOGIN fixture")
                    cur.execute("GRANT SELECT, VIEW DEFINITION ON SCHEMA::etl TO fixture")
                    cur.execute("CREATE TABLE etl.people(id BIGINT NOT NULL PRIMARY KEY, name NVARCHAR(100) NULL)")
                    cur.executemany("INSERT INTO etl.people VALUES(%s,%s)", EXPECTED)
                owner.connection.commit()
            h.register("mssql", dict(config, database="synthetic"),
                       dict(username="fixture", password=password), "password")
            yield dict(version=version, image=IMAGE, sql_run_id=uid, port=port)
        finally:
            assert docker("inspect", "--format", '{{index .Config.Labels "dfm.v054"}}', container) == uid
            docker("rm", "-f", "-v", container)


def verify(path):
    # Independent of openpyxl, decoding raw SpreadsheetML and checking that
    # the apparent formula remains a text cell.
    with ZipFile(path) as book:
        root = fromstring(book.read("xl/worksheets/sheet1.xml"))
    assert not root.findall(".//{*}f")
    values = []
    for row in root.findall(".//{*}row"):
        d = {}
        for cell in row.findall("{*}c"):
            text = cell.find("{*}is/{*}t")
            d[cell.get("r")[0]] = text.text if text is not None else int(cell.findtext("{*}v"))
        values.append((d["A"], d.get("B")))
    assert values[0] == ("id", "name") and sorted(values[1:]) == EXPECTED


async def main(pg):
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    h = Harness(Stand(pg))
    try:
        await h.start()
        h.register("local_fs", dict(root="demo"), {}, "none")
        with database(h) as info:
            with h.client("mssql") as db:
                db.check()
                obj = relational_object(h.ids["mssql"], db.metadata(dict(name="people", schema="etl")))
            left = h.bind("mssql", obj)
            right = h.file("local_fs", "xlsx-out/", "xlsx")
            begin = monotonic()
            result = await h.flow(4, simple(left, right))
            path, = (h.root / "xlsx-out").glob("**/*.xlsx")
            verify(path)
            info.update(execution_id=result["id"], duration=round(monotonic() - begin, 3),
                        rows=len(EXPECTED), exact=True, verification="Independent XML and ZIP, no formula nodes")
        info.update(pg=pg, status="PASS", sql_container_removed=True)
        (HERE / "mssql-storage-results.json").write_text(json.dumps({"4": info}, indent=2) + "\n")
        print("Verified SQL Server XLSX")
    finally:
        if h.controller:
            await h.controller.shutdown()
        h.engine.dispose()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("ASSERTIONS_REQUIRED")
    try:
        asyncio.run(main(sys.argv[1]))
    except Exception as exc:
        print(type(exc).__name__, getattr(exc, "code", ""), [(Path(f.filename).name, f.lineno)
              for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
