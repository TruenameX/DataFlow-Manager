"""Orchestrate a source check after the service-database UoW is closed."""
import asyncio
from dataclasses import dataclass, field
import json

from starlette.concurrency import run_in_threadpool

from dataflow_manager.security.check_errors import CheckCategory
from dataflow_manager.security.check_supervisor import (
    SupervisorDeadline, SupervisorError, SupervisorUnavailable,
)
from dataflow_manager.services.sources import ServiceError, SourceService


@dataclass(frozen=True, slots=True)
class _SavedSource:
    host: str
    port: int
    database: str
    username: str
    token: str = field(repr=False)


def _saved(repo, identifier):
    source = repo.get(identifier)
    if source is None:
        return None
    return _SavedSource(source.host, source.port, source.database_name,
                        source.username, source.password_encrypted)


def _policy_snapshot(policy, host):
    return [{"host": entry.host, "ports": sorted(entry.ports),
             "cidrs": [str(network) for network in entry.cidrs]}
            for entry in policy.entries if entry.host == host]


def _validate_snapshot(source):
    # Fernet token for a maximal 4096-byte UTF-8 password is at most 5560
    # characters (Fernet header, PKCS7 ciphertext, HMAC and base64 encoding).
    # Check lengths before scanning or encoding corrupted persisted strings.
    if (type(source.token) is not str or not 1 <= len(source.token) <= 5560
            or not source.token.isascii()
            or type(source.host) is not str or not 1 <= len(source.host) <= 253
            or not source.host.isascii()
            or type(source.port) is not int or not 1 <= source.port <= 65535
            or type(source.database) is not str or not 1 <= len(source.database) <= 63
            or type(source.username) is not str or not 1 <= len(source.username) <= 63):
        raise ServiceError("internal_error")
    try:
        if len(source.database.encode("utf-8", "strict")) > 63 or len(source.username.encode("utf-8", "strict")) > 63:
            raise ValueError
    except (UnicodeError, ValueError):
        raise ServiceError("internal_error") from None


def _result(raw):
    try:
        value = json.loads(raw)
    except (ValueError, TypeError, UnicodeError):
        raise ServiceError("internal_error") from None
    if value == {"status": "success"}:
        return value
    if (type(value) is dict and set(value) == {"status", "error_category"}
            and value["status"] == "failed"
            and value["error_category"] in {item.value for item in CheckCategory}):
        return value
    if value == {"operation_error": "operation_unavailable"}:
        raise ServiceError("operation_unavailable")
    raise ServiceError("internal_error")


class ConnectionCheckService:
    def __init__(self, session_factory, fernet_key, policy, ca_file, supervisor):
        self._factory = session_factory
        self._fernet_key = fernet_key
        self._policy = policy
        self._ca = ca_file
        self._supervisor = supervisor

    async def check(self, identifier):
        # SourceService._run owns the UoW; only a value snapshot survives it.
        saved = await run_in_threadpool(
            SourceService(self._factory, None)._run, lambda repo: _saved(repo, identifier))
        if saved is None:
            raise ServiceError("source_not_found")
        _validate_snapshot(saved)
        if self._fernet_key is None or self._policy is None or self._ca is None or self._supervisor is None:
            raise ServiceError("operation_unavailable")
        if (type(self._fernet_key) is not str or len(self._fernet_key) != 44
                or not self._fernet_key.isascii() or type(self._ca) is not str or not 1 <= len(self._ca) <= 4096):
            raise ServiceError("operation_unavailable")
        try:
            admission = self._supervisor.admit()
            async with admission:
                payload = {"host": saved.host, "port": saved.port, "database": saved.database,
                           "username": saved.username, "token": saved.token,
                           "fernet_key": self._fernet_key, "ca_file": self._ca,
                           "policy": _policy_snapshot(self._policy, saved.host)}
                data = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii")
                del payload
                if asyncio.get_running_loop().time() >= admission.deadline:
                    raise SupervisorDeadline()
                raw = await admission.run(data)
                del data
                return _result(raw)
        except SupervisorUnavailable:
            raise ServiceError("operation_unavailable") from None
        except SupervisorDeadline:
            return {"status": "failed", "error_category": "timeout"}
        except SupervisorError:
            raise ServiceError("internal_error") from None
