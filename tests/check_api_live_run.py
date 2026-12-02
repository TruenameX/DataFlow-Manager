"""Draft HTTP checks for a separately provisioned PG18/PG14 stand.

This module cannot provision credentials or run a live test yet.  The direct
entry point fails closed until an independently reviewed stand selector and
complete audit gate exist.  The reusable HTTP assertions are retained for
that future integration; they are not a substitute for a real E2E run.
"""

import sys
from typing import Callable


class LiveCheckFailed(RuntimeError):
    """A fixed diagnostic without responses, SQL, DSNs or credentials."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise LiveCheckFailed(message)


def exercise_http_success(
    request: Callable,
    *,
    source_name: str,
    target_port: int,
    source_password: str,
    read_target_log: Callable,
    log_offset: int,
    record_source: Callable,
) -> None:
    """Check the previously implemented create/check/read/health scenario.

    The caller is responsible for a verified isolated stand, live HTTP client,
    secret delivery, target-log observer and a durable ledger.  This function
    performs no setup, credential changes or database administration.
    """
    record_source({"name": source_name, "status": "intended"})
    code, snapshot = request("POST", "/api/v1/sources", {
        "name": source_name, "host": "127.0.0.1", "port": target_port,
        "database": "postgres", "username": "spike003", "password": source_password,
    })
    _require(code == 201 and isinstance(snapshot, dict), "CREATE_FAILED")
    identifier = snapshot.get("id")
    _require(isinstance(identifier, str) and bool(identifier), "MISSING_SOURCE_ID")
    record_source({"id": identifier, "name": source_name, "status": "committed"})
    code, result = request("POST", "/api/v1/sources/" + identifier + "/check")
    _require(code == 200 and result == {"status": "success"}, "CHECK_FAILED")
    _require(request("GET", "/api/v1/sources/" + identifier) == (200, snapshot),
             "SOURCE_CHANGED")
    _require(request("GET", "/health") == (200, {"status": "ok"}), "HEALTH_FAILED")
    _require(b"statement:" not in read_target_log(log_offset), "TARGET_SQL_OBSERVED")


def main() -> int:
    # User-approved one-time provisioning must be separate from this E2E.
    # No command-line flag or old audit snapshot can authorise an unsafe run.
    print("LIVE BLOCKED: PREPROVISIONED_STAND_AND_AUDIT_REQUIRED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
