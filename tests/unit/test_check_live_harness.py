"""The draft harness must not provision or hide failed HTTP assertions."""

import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest


spec = importlib.util.spec_from_file_location("check_live_harness", Path(__file__).parents[1] / "check_api_live_run.py")
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


def exercise(*, changed=False, sql=b""):
    snapshot = {"id": "synthetic-id", "updated_at": "before"}
    ledger = []

    def request(method, path, body=None):
        if method == "POST" and path == "/api/v1/sources":
            assert body["password"] == "synthetic-credential"
            return 201, snapshot
        if method == "POST" and path.endswith("/check"):
            return 200, {"status": "success"}
        if path == "/health":
            return 200, {"status": "ok"}
        return 200, {**snapshot, "updated_at": "after"} if changed else snapshot

    harness.exercise_http_success(request, source_name="synthetic", target_port=5432,
                                  source_password="synthetic-credential", read_target_log=lambda _: sql,
                                  log_offset=0, record_source=ledger.append)
    return ledger


def test_http_success_records_intent_and_committed_source():
    assert exercise() == [{"name": "synthetic", "status": "intended"},
                          {"id": "synthetic-id", "name": "synthetic", "status": "committed"}]


@pytest.mark.parametrize("arguments", [{"changed": True}, {"sql": b"statement: SELECT 1"}])
def test_http_validation_rejects_changed_source_or_target_sql(arguments):
    with pytest.raises(harness.LiveCheckFailed) as error:
        exercise(**arguments)
    assert "synthetic-credential" not in str(error.value)


def test_direct_entry_fails_closed_without_secret_or_database_access():
    result = subprocess.run([sys.executable, "-B", harness.__file__],
                            capture_output=True, text=True, timeout=5, check=False)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.strip() == "LIVE BLOCKED: PREPROVISIONED_STAND_AND_AUDIT_REQUIRED"
