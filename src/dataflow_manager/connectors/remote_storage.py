"""Bounded remote file operations for administrator-approved, isolated roots."""
import json
import os
from functools import wraps
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from dataflow_manager.api.schemas import _host
from dataflow_manager.execution.domain import ExecutionError
from .network import pinned_destination
from .sdk import ConnectorError
from .storage import parts

BLOCK = 65536
MAX_FILE = 256 * 1024**2
MAX_ENTRIES = 512
TEMP = ".dfm-tmp-"


def validate(path, *, optional=False):
    if path == "" and optional:
        return
    parts(path)
    if any(c in path for c in "%?#") or any(127 <= ord(c) <= 159 for c in path):
        raise ConnectorError("invalid_configuration")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class RemoteConfig(Strict):
    host: str
    port: int = Field(ge=1, le=65535)
    root: str = "/data"
    timeout: int = Field(default=15, ge=1, le=60)

    @field_validator("host")
    @classmethod
    def host_name(cls, value):
        return _host(value)

    @field_validator("root")
    @classmethod
    def check_root(cls, value):
        if not value.startswith("/"):
            raise ValueError("invalid root")
        try:
            validate(value[1:])
        except ConnectorError:
            raise ValueError("invalid root") from None
        return value


class RemoteAuth(Strict):
    username: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def valid_user(cls, value):
        if not all(c.isascii() and (c.isalnum() or c in "_-@.") for c in value.get_secret_value()):
            raise ValueError("invalid username")
        return value


def guarded(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ConnectorError, ExecutionError):
            raise
        except TimeoutError:
            raise ConnectorError("timeout") from None
        except ImportError:
            raise ConnectorError("driver_unavailable") from None
        except Exception:
            raise ConnectorError("connection_error") from None
    return run


class RemoteStorage:
    @guarded
    def __init__(self, config, auth, *, policy=None, ca_file=None):
        self.config = cfg = self.Config.model_validate(config)
        auth = self.Auth.model_validate(auth)
        profile = dict(backend=self.backend, host=cfg.host, port=cfg.port, root=cfg.root,
                       username=auth.username.get_secret_value())
        if self.backend == "sftp":
            profile["host_key"] = cfg.host_key
        approvals = json.loads(os.environ.get("DATAFLOW_REMOTE_PROFILES", "[]"))
        if not isinstance(approvals, list) or profile not in approvals or policy is None:
            raise ConnectorError("network_policy_denied")
        destination = pinned_destination(policy, cfg.host, cfg.port)
        self.cleanup_status = "not_required"
        try:
            self._open(destination, ca_file, auth)
            self.check()
        except Exception:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _absolute(self, key):
        validate(key, optional=True)
        return self.config.root + ("/" + key if key else "")

    def check(self):
        if not self.stat("")["directory"]:
            raise ConnectorError("invalid_configuration")

    @guarded
    def stat(self, path):
        full = self._absolute(path)
        for i in range(2, len(full.split("/"))):
            parent = "/".join(full.split("/")[:i])
            if not self._info(parent)["directory"]:
                raise ConnectorError("network_policy_denied")
        return dict(self._info(full), path=path)

    @guarded
    def list(self, path=""):
        if not self.stat(path)["directory"]:
            raise ConnectorError("invalid_configuration")
        result = []
        for i, (name, info) in enumerate(self._list(self._absolute(path))):
            if i >= MAX_ENTRIES:
                raise ConnectorError("resource_limit")
            if name.startswith(TEMP):
                continue
            if "/" in name:
                raise ConnectorError("network_policy_denied")
            key = (path + "/" if path else "") + name
            validate(key)
            result.append(dict(info, path=key))
        return result

    def _destination(self, key):
        validate(key)
        if not self.stat(key.rpartition("/")[0])["directory"]:
            raise ConnectorError("invalid_configuration")
        return self._absolute(key)

    @guarded
    def mkdir(self, key):
        self._mkdir(self._destination(key))
        if not self.stat(key)["directory"]:
            raise ConnectorError("unknown_write_result")

    @guarded
    def download(self, key, path: Path, *, max_bytes, expected, cancel):
        info = self.stat(key)
        if info["directory"] or expected != info:
            raise ConnectorError("schema_drift")
        if not 0 <= info["size"] <= min(MAX_FILE, max_bytes):
            raise ConnectorError("resource_limit")
        cancel()
        with self._reader(self._absolute(key), 0, info["size"]) as src, Path(path).open("xb") as out:
            left = info["size"]
            while left:
                cancel()
                buf = src.read(min(BLOCK, left))
                if not buf or len(buf) > left:
                    raise ConnectorError("schema_drift")
                out.write(buf)
                left -= len(buf)
            if src.read(1):
                raise ConnectorError("schema_drift")
        if self.stat(key) != info:
            raise ConnectorError("schema_drift")

    @guarded
    def read_range(self, key, offset, size, *, expected):
        info = self.stat(key)
        if info["directory"] or expected != info:
            raise ConnectorError("schema_drift")
        if not (0 <= offset and 0 < size <= 1024**2 and offset + size <= info["size"]):
            raise ConnectorError("resource_limit")
        with self._reader(self._absolute(key), offset, size) as src:
            data = src.read(size)
        if len(data) != size or self.stat(key) != info:
            raise ConnectorError("schema_drift")
        return data

    @guarded
    def put(self, key, path: Path, *, cancel):
        target = self._destination(key)
        temp = target.rpartition("/")[0] + "/" + TEMP + uuid4().hex
        size = Path(path).stat().st_size
        if size > MAX_FILE:
            raise ConnectorError("resource_limit")
        self.cleanup_status = "not_required"
        cancel()
        try:
            try:
                self._create(temp, Path(path), size, cancel)
            except Exception:
                if self.cleanup_status == "unknown":
                    raise ConnectorError("unknown_write_result") from None
                raise
            created = self._info(temp)
            if created["size"] != size:
                raise ConnectorError("connection_error")
            cancel()
            try:
                self._rename(temp, target)
                self.cleanup_status = "not_required"
                result = self.stat(key)
                if (result["size"] != size or result["directory"]
                        or result.get("file_id") != created.get("file_id")):
                    raise ConnectorError("unknown_write_result")
                return result
            except Exception as exc:
                if isinstance(exc, ConnectorError) and exc.code == "object_exists":
                    raise
                self.cleanup_status = "unknown"
                raise ConnectorError("unknown_write_result") from None
        finally:
            if self.cleanup_status == "pending":
                try:
                    self._remove(temp)
                    self.cleanup_status = "confirmed"
                except Exception:
                    self.cleanup_status = "unknown"
                    raise ConnectorError("cleanup_failed") from None
