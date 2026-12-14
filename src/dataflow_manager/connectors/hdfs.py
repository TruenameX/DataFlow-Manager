"""WebHDFS via a pinned, authenticated HTTPS gateway without client redirects."""
from pydantic import Field, SecretStr
from .remote_storage import RemoteStorage, RemoteAuth, RemoteConfig, BLOCK
from .sdk import ConnectorError


class HDFSConfig(RemoteConfig):
    pass


class HDFSAuth(RemoteAuth):
    password: SecretStr = Field(min_length=1, max_length=4096)


class HDFSStorage(RemoteStorage):
    backend = "hdfs"
    Config, Auth = HDFSConfig, HDFSAuth

    def _open(self, dest, ca_file, auth):
        from base64 import b64encode
        from .network import pinned_pool
        self.pool = pinned_pool(dest, ca_file)
        self.url = f"https://{dest.host}:{dest.port}/webhdfs/v1"
        credentials = auth.username.get_secret_value() + ":" + auth.password.get_secret_value()
        self._headers = {"Authorization": "Basic " + b64encode(credentials.encode()).decode(),
                         "Accept-Encoding": "identity"}

    def _request(self, method, path, op, *, body=None, body_length=None, **params):
        import json
        from urllib.parse import quote, urlencode
        import urllib3
        url = self.url + quote(path, safe="/=") + "?" + urlencode(dict(op=op, **params))
        headers = self._headers.copy()
        if body_length is not None:
            headers.update({"Content-Length": str(body_length), "Content-Type": "application/octet-stream"})
        deadline = self.config.timeout
        response = self.pool.request(method, url, headers=headers, body=body, preload_content=False,
                                     timeout=urllib3.Timeout(connect=deadline, read=deadline),
                                     decode_content=False, retries=False, redirect=False)
        try:
            if response.status == 409:
                raise ConnectorError("object_exists")
            if response.status in (401, 403):
                raise ConnectorError("authentication_error")
            if response.status not in (200, 201) or response.headers.get("Content-Encoding", "identity") != "identity":
                raise ConnectorError("connection_error")
            if op == "OPEN":
                return response
            data = response.read(1048577)
            if len(data) > 1048576:
                raise ConnectorError("resource_limit")
            return json.loads(data) if data else {}
        finally:
            if op != "OPEN" or response.status != 200 or response.headers.get("Content-Encoding", "identity") != "identity":
                response.close()
                response.release_conn()

    @staticmethod
    def _entry(item):
        if item["type"] not in ("FILE", "DIRECTORY"):
            raise ConnectorError("network_policy_denied")
        return dict(directory=item["type"] == "DIRECTORY", size=item["length"],
                    mtime=item["modificationTime"], permissions=item["permission"],
                    owner=item["owner"], group=item["group"], replication=item["replication"],
                    block_size=item["blockSize"], file_id=str(item["fileId"]))

    def _info(self, path):
        return self._entry(self._request("GET", path, "GETFILESTATUS")["FileStatus"])

    def _list(self, path):
        for item in self._request("GET", path, "LISTSTATUS")["FileStatuses"]["FileStatus"]:
            yield item["pathSuffix"], self._entry(item)

    def _mkdir(self, path):
        if self._request("PUT", path, "MKDIRS", permission="700").get("boolean") is not True:
            raise ConnectorError("write_forbidden")

    def _reader(self, path, offset, size):
        from contextlib import contextmanager
        @contextmanager
        def read():
            response = self._request("GET", path, "OPEN", offset=offset, length=size)
            try:
                yield response
            finally:
                response.close()
                response.release_conn()
        return read()

    def _create(self, name, path, size, cancel):
        def chunks():
            with path.open("rb") as source:
                remaining = size
                while remaining:
                    cancel()
                    data = source.read(min(remaining, BLOCK))
                    if not data:
                        raise ConnectorError("schema_drift")
                    remaining -= len(data)
                    yield data
                if source.read(1):
                    raise ConnectorError("schema_drift")

        self.cleanup_status = "unknown"
        self._request("PUT", name, "CREATE", overwrite="false", permission="600",
                      body_length=size, body=chunks())
        self.cleanup_status = "pending"

    def _rename(self, temp, target):
        result = self._request("PUT", temp, "RENAME", destination=target, renameoptions="NONE")
        if result and result.get("boolean") is not True:
            raise ConnectorError("unknown_write_result")

    def _remove(self, path):
        if self._request("DELETE", path, "DELETE", recursive="false").get("boolean") is not True:
            raise ConnectorError("cleanup_failed")

    def close(self):
        if hasattr(self, "pool"):
            self.pool.clear()
        self._headers = {}
