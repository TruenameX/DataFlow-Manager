"""One-use adapter for the unmodified legacy harness in the ST05 disposable copy."""
import json
import os
import subprocess
import sys
import traceback
from hashlib import sha256
from pathlib import Path
from uuid import UUID

RUN = UUID(hex="fdf869dda43e421a97cba0f76d2abfba" if sys.argv[1:] == ["retry"] else "1b57f9fed6324db79de4de641096e8c6")
NAME = f"dfm_pg18_{RUN.hex}"
NET, VOL = NAME + "_net", NAME + "_vol"
WORK = Path("/private/tmp/dfm-st05-fa11ceb01bc8")
HERE = Path(__file__).resolve().parent
BASE = WORK / "tests/integration"
LABEL = "dfm.test.run"
SESSION = "dfm.st05=fa11ceb01bc8"
ids = {}


def docker(*args):
    res = subprocess.run(["docker", *args], capture_output=True, timeout=60)
    if res.returncode:
        raise RuntimeError("Docker operation failed")
    return res.stdout.decode().strip()


def inspect(kind):
    value, = json.loads(docker(kind, "inspect", ids[kind]))
    assert (value["Config"] if kind == "container" else value)["Labels"]["dfm.st05"] == SESSION.split("=")[1]
    if kind == "container":
        assert value["Id"] == ids[kind] and value["Name"] == "/" + NAME
        assert value["Config"]["Labels"][LABEL] == RUN.hex
    else:
        assert value["Labels"][LABEL] == RUN.hex
        if kind == "network":
            assert value["Name"] == NET and value["Id"] == ids[kind]
        else:
            assert value["Name"] == ids[kind] == VOL and value["Options"]["type"] == "tmpfs"
    return value


class Adapter:
    @staticmethod
    def run(args, **kwargs):
        args = tuple(args)
        if args[:3] == ("docker", "network", "create"):
            assert args[-1] == NET
            ids["network"] = docker(*args[1:-1], "--label", SESSION, NET)
            assert not inspect("network").get("Containers")
            return subprocess.CompletedProcess(args, 0, ids["network"].encode(), b"")
        if args[:3] == ("docker", "volume", "create"):
            assert args[-1] == VOL
            ids["volume"] = docker(*args[1:-1], "--label", SESSION, "--opt", "type=tmpfs", "--opt", "device=tmpfs",
                                   "--opt", "o=size=256m", VOL)
            inspect("volume")
            return subprocess.CompletedProcess(args, 0, VOL.encode(), b"")
        if args[:2] == ("docker", "run"):
            private = BASE / (".pg18_" + RUN.hex)
            source = private / "admin_password"
            assert source.is_file() and not source.is_symlink() and source.resolve() == source
            assert args.count("-v") == 2 and args[2:5] == ("-d", "--name", NAME)
            i = args.index(str(source) + ":/run/dfm_admin_password:ro")
            assert args[i - 1] == "-v"
            ids["container"] = docker("create", "--pull=never", "--label", SESSION, "--memory=768m", "--memory-swap=768m",
                                      "--cpus=1", "--pids-limit=128", "--log-driver=json-file",
                                      "--log-opt=max-size=1m", "--log-opt=max-file=1",
                                      *args[3:i-1], *args[i+1:])
            cid = ids["container"]
            info = inspect("container")
            hc = info["HostConfig"]
            assert not hc["Privileged"] and hc["NetworkMode"] == NET
            assert hc["PortBindings"] == {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": ""}]}
            mount, = info["Mounts"]
            assert mount["Type"] == "volume" and mount["Name"] == VOL
            docker("cp", str(source), cid + ":/run/dfm_admin_password")
            docker("start", cid)
            return subprocess.CompletedProcess(args, 0, cid.encode(), b"")
        return subprocess.run(args, **kwargs)


def cleanup():
    if "container" in ids:
        if inspect("container")["State"]["Running"]:
            docker("stop", ids["container"])
        assert not inspect("container")["State"]["Running"]
        docker("rm", ids["container"])
    if "volume" in ids:
        inspect("volume")
        docker("volume", "rm", VOL)
    if "network" in ids:
        assert not inspect("network").get("Containers")
        docker("network", "rm", ids["network"])


def main():
    if not __debug__ or Path.cwd().resolve() != WORK or HERE.is_relative_to(WORK):
        raise RuntimeError("Only from the disposable copy with checks enabled")
    manifest = json.loads((HERE / "CANDIDATE_MANIFEST.json").read_bytes())
    assert json.loads((WORK / ".owner").read_bytes()) == [os.getuid(), WORK.stat().st_dev, WORK.stat().st_ino, manifest["initial"]["candidate"][:12]]
    for name, digest in manifest["sha256"].items():
        if name.startswith("tests/integration/task005_ledger_") and name.endswith(".jsonl"):
            continue  # historical output excluded from the disposable copy
        if name.startswith(("tests/integration/", "tests/v054/legacy_integration.py", "src/", "migrations/", "alembic.ini")):
            assert sha256((WORK / name).read_bytes()).hexdigest() == digest
    sys.path[:0] = [str(WORK / "src"), str(WORK / "tests/v054")]
    import legacy_integration as legacy
    assert legacy.BASE == BASE
    legacy.uuid4 = lambda: RUN
    legacy.subprocess = Adapter
    try:
        legacy.run()
    finally:
        cleanup()
        print(json.dumps({"removed": ids}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(type(exc).__name__, [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
