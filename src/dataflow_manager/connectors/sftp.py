"""Pinned OpenSSH internal-sftp profile. No agent, SSH config or shell."""
from pydantic import Field, SecretStr, model_validator
from .remote_storage import RemoteStorage, RemoteAuth, RemoteConfig, BLOCK
from .sdk import ConnectorError


class SFTPConfig(RemoteConfig):
    host_key: str = Field(pattern=r"^SHA256:[A-Za-z0-9+/]{43}$")


class SFTPAuth(RemoteAuth):
    password: SecretStr | None = Field(default=None, min_length=1, max_length=4096)
    private_key: SecretStr | None = Field(default=None, min_length=1, max_length=32768)
    passphrase: SecretStr | None = Field(default=None, min_length=1, max_length=4096)

    @model_validator(mode="after")
    def validate_auth(self):
        if (self.password is None) == (self.private_key is None) or self.passphrase and not self.private_key:
            raise ValueError("invalid authentication")
        return self


class SFTPStorage(RemoteStorage):
    backend = "sftp"
    Config, Auth = SFTPConfig, SFTPAuth

    def _open(self, dest, ca_file, auth):
        import base64
        import hashlib
        import hmac
        import io
        import logging
        import socket
        import paramiko

        deadline = self.config.timeout
        self.sock = socket.create_connection((dest.hostaddr, dest.port), timeout=deadline)
        self.transport = tr = paramiko.Transport(self.sock)
        # Do not allow an untrusted SSH banner into application diagnostics.
        logging.getLogger("dataflow_manager.silent_sftp").disabled = True
        tr.set_log_channel("dataflow_manager.silent_sftp")
        tr.banner_timeout = tr.auth_timeout = tr.channel_timeout = deadline
        tr.start_client(timeout=deadline)
        key = tr.get_remote_server_key()
        digest = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
        if not hmac.compare_digest("SHA256:" + digest, self.config.host_key):
            raise ConnectorError("authentication_error")
        user = auth.username.get_secret_value()
        try:
            if auth.password:
                tr.auth_password(user, auth.password.get_secret_value(), fallback=False)
            else:
                phrase = auth.passphrase.get_secret_value() if auth.passphrase else None
                private = paramiko.Ed25519Key.from_private_key(
                    io.StringIO(auth.private_key.get_secret_value()), password=phrase)
                tr.auth_publickey(user, private)
            if not tr.is_authenticated():
                raise ConnectorError("authentication_error")
        except Exception:
            raise ConnectorError("authentication_error") from None
        channel = tr.open_session(timeout=deadline)
        channel.settimeout(deadline)
        channel.invoke_subsystem("sftp")
        self.client = paramiko.SFTPClient(channel)
        if self.client.normalize("/") != "/" or self.client.normalize(self.config.root) != self.config.root:
            raise ConnectorError("network_policy_denied")

    @staticmethod
    def _entry(attr):
        import stat
        if not (stat.S_ISREG(attr.st_mode) or stat.S_ISDIR(attr.st_mode)):
            raise ConnectorError("network_policy_denied")
        return dict(directory=stat.S_ISDIR(attr.st_mode), size=attr.st_size,
                    permissions=stat.S_IMODE(attr.st_mode), owner=attr.st_uid,
                    group=attr.st_gid, mtime=attr.st_mtime)

    def _info(self, path):
        return self._entry(self.client.lstat(path))

    def _list(self, path):
        for attr in self.client.listdir_iter(path, read_aheads=1):
            yield attr.filename, self._entry(attr)

    def _mkdir(self, path):
        self.client.mkdir(path, mode=0o700)

    def _reader(self, path, offset, size):
        src = self.client.open(path, "rb")
        if offset:
            src.seek(offset)
        return src

    def _create(self, name, path, size, cancel):
        self.cleanup_status = "unknown"
        with path.open("rb") as source, self.client.open(name, "wx") as sink:
            self.cleanup_status = "pending"
            left = size
            while left:
                cancel()
                block = source.read(min(BLOCK, left))
                if not block:
                    raise ConnectorError("schema_drift")
                sink.write(block)
                left -= len(block)
            if source.read(1):
                raise ConnectorError("schema_drift")

    def _rename(self, temp, target):
        try:
            # OpenSSH regular-file SSH_FXP_RENAME uses link/unlink on this
            # profile. The POSIX extension replaces the target and is forbidden.
            self.client.rename(temp, target)
        except OSError:
            self.client.lstat(temp)
            self.client.lstat(target)
            raise ConnectorError("object_exists") from None

    def _remove(self, path):
        self.client.remove(path)

    def close(self):
        for attr in ("client", "transport", "sock"):
            resource = getattr(self, attr, None)
            if resource is not None:
                resource.close()
                setattr(self, attr, None)
