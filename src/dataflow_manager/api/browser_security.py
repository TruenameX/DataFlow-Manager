"""Local browser boundary, independent of CORS and of API business rules."""

from urllib.parse import urlsplit
from starlette.responses import JSONResponse

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")


def _authority(value):
    try:
        parsed = urlsplit("http://" + value)
        if (parsed.hostname not in _LOOPBACK or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment or not value
                or any(c.isspace() for c in value) or value.endswith(":")):
            return None
        port = parsed.port or 80
        # Reject ambiguous/non-canonical authority spellings.
        host = "[::1]" if parsed.hostname == "::1" else parsed.hostname
        if value not in (host, f"{host}:{port}"):
            return None
        return parsed.hostname, port
    except (ValueError, TypeError):
        return None


class LocalBrowserSecurity:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        pairs = scope.get("headers", [])
        hosts = [v.decode("latin1") for k, v in pairs if k == b"host"]
        origins = [v.decode("latin1") for k, v in pairs if k == b"origin"]
        sites = [v.decode("latin1") for k, v in pairs if k == b"sec-fetch-site"]
        authority = _authority(hosts[0]) if len(hosts) == 1 else None
        allowed = authority is not None and len(origins) <= 1 and len(sites) <= 1
        if sites and sites[0] not in ("same-origin", "none"):
            allowed = False
        if origins:
            try:
                origin = urlsplit(origins[0])
                allowed = (allowed and origin.scheme == scope.get("scheme", "http")
                           and not origin.path and not origin.query and not origin.fragment
                           and _authority(origin.netloc) == authority)
            except ValueError:
                allowed = False
        async def secured(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"content-security-policy", CSP.encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-frame-options", b"DENY"),
                    (b"cache-control", b"no-store"),
                ]
            await send(message)
        if not allowed:
            response = JSONResponse({"error": {"code": "browser_access_denied", "message": "Доступ браузера отклонён"}}, status_code=403)
            await response(scope, receive, secured)
            return
        await self.app(scope, receive, secured)
