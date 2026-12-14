"""Synthetic stand only. Hadoop daemons share the private loopback namespace."""
import base64
import hmac
import http.client
import http.server
import json
import re
import ssl
from urllib.parse import parse_qs, quote, urlencode, urlsplit

with open("/fixture/password", "rb") as secret:
    credential = b"Basic " + base64.b64encode(b"files:" + secret.read())


class Gateway(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, data=b""):
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_call(self):
        if not hmac.compare_digest(self.headers.get("Authorization","").encode(), credential):
            return self.send(401)
        parsed = urlsplit(self.path)
        values = parse_qs(parsed.query, strict_parsing=True)
        op = values["op"][0]
        methods = {"GET": ("LISTSTATUS", "GETFILESTATUS", "OPEN"),
                   "DELETE": ("DELETE",), "PUT": ("RENAME","CREATE","MKDIRS")}
        if op not in methods[self.command] or not re.fullmatch(r"/webhdfs/v1/data(/[^?]+)?", parsed.path):
            return self.send(403)
        params = {"user.name": "files", "op": op}
        if op == "OPEN":
            params.update(offset=int(values["offset"][0]), length=int(values["length"][0]))
        if op == "CREATE":
            params.update(overwrite="false", permission="600")
        if op == "RENAME":
            dest = values["destination"][0]
            if not dest.startswith("/data/") or ".." in dest.split("/"):
                return self.send(403)
            params.update(renameoptions="NONE", destination=dest)
        if op == "MKDIRS":
            params.update(permission="700")
        if op == "DELETE" and "/.dfm-tmp-" not in parsed.path:
            return self.send(403)
        upstream = http.client.HTTPConnection("127.0.0.1", 9870, timeout=15)
        upstream.request(self.command, parsed.path + "?" + urlencode(params))
        response = upstream.getresponse()
        if response.status == 307 and op in ("CREATE", "OPEN"):
            target = urlsplit(response.getheader("Location"))
            response.close()
            if (target.scheme != "http" or target.hostname not in ("localhost", "127.0.0.1")
                    or target.port != 9864 or target.path != parsed.path
                    or parse_qs(target.query).get("namenoderpcaddress") != ["127.0.0.1:9000"]):
                return self.send(502)
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or size > 268435456:
                return self.send(413)
            upstream = http.client.HTTPConnection("127.0.0.1", 9864, timeout=15)
            upstream.putrequest(self.command, target.path + "?" + target.query)
            upstream.putheader("Content-Length", str(size))
            upstream.endheaders()
            while size:
                chunk = self.rfile.read(min(size, 65536))
                if not chunk:
                    upstream.close()
                    return
                upstream.send(chunk)
                size -= len(chunk)
            response = upstream.getresponse()
        if response.status not in (200,201):
            error = json.loads(response.read(65536))["RemoteException"]["exception"]
            print(op, response.status, error[:60], flush=True)
            return self.send(409 if error == "FileAlreadyExistsException" else response.status)
        self.send_response(response.status)
        self.end_headers()
        while True:
            block = response.read(65536)
            if not block:
                break
            self.wfile.write(block)

    def do_GET(self):
        try:
            self.handle_call()
        except Exception as exc:
            print(type(exc).__name__, flush=True)
            self.send(502)

    do_PUT = do_DELETE = do_GET


server = http.server.HTTPServer(("0.0.0.0", 9843), Gateway)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("/fixture/cert.pem", "/fixture/server.key")
server.socket = ctx.wrap_socket(server.socket, server_side=True)
server.serve_forever()
