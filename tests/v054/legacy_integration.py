"""New UUID PG18 stand at revision 0010. No existing server is reused."""
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "integration"
REVISION = "0010_storage"


def run():
    os.umask(0o077)
    uid = uuid4()
    registry = BASE / ("pg18_resources_" + uid.hex + ".json")
    ledger = HERE / ("task005_ledger_" + uid.hex + ".jsonl")
    if registry.exists() or ledger.exists():
        raise RuntimeError("registry collision")
    spec = spec_from_file_location("legacy_v054", BASE / "isolated_pg18.py")
    pg = module_from_spec(spec)
    spec.loader.exec_module(pg)
    pg.uuid4 = lambda: uid

    class LocalRunner:
        """Override only this module's ledger destination. Preserve all existing gates."""
        @staticmethod
        def run(args, **kwargs):
            if args == [sys.executable, "-m", "pytest", "-q", "tests/integration"]:
                env = kwargs["env"]
                if (env["DFM_TEST_STAND_REGISTRY"] != str(registry)
                        or env["DFM_DB_HOST"] != "127.0.0.1" or int(env["DFM_DB_PORT"]) == 5432
                        or env["DFM_TEST_RUN_ID"] != str(uid)):
                    raise RuntimeError("invalid integration destination")
                env.update(DFM_TEST_LEDGER_PROFILE="v054", DFM_TEST_LEDGER_PATH=str(ledger))
            return subprocess.run(args, **kwargs)

    pg.subprocess = LocalRunner
    result = dict(run_id=uid.hex, revision=REVISION, status="INCOMPLETE", protected_resources_touched=False)
    try:
        assert pg.main(revision=REVISION) == registry
        state = json.loads(registry.read_bytes())
        assert state["status"] == "tests_finished" and state["pytest_returncode"] == 0
        assert state["pytest_summary"] == ["22 passed"] and ledger.is_file()
        assert state["posttest_log_audit"]["status"] == "passed"
        result["status"] = "PASS"
    finally:
        if registry.is_file():
            state = json.loads(registry.read_bytes())
            for k in ("host_port", "image", "digest", "network", "volume", "container", "posttest_log_audit",
                      "pytest_returncode", "pytest_summary"):
                if k in state:
                    result[k] = state[k]
            if "container_id" in state:
                cid = state["container_id"]
                info = json.loads(pg.docker("inspect", cid))[0]
                if (state["run_id"] != uid.hex or len(cid) != 64 or info["Id"] != cid
                        or info["Name"] != "/dfm_pg18_" + uid.hex or info["Image"] != state["image_id"]
                        or info["Config"]["Labels"].get("dfm.test.run") != uid.hex):
                    raise RuntimeError("stand label mismatch")
                pg.docker("stop", cid)
                result["stopped"] = pg.docker("inspect", "--format", "{{.State.Running}}", cid) == "false"
                assert result["stopped"]
        (HERE / "integration-results.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    try:
        run()
    except Exception as error:
        import traceback
        print(type(error).__name__, [(Path(f.filename).name, f.lineno)
                                    for f in traceback.extract_tb(error.__traceback__)])
        sys.exit(1)
