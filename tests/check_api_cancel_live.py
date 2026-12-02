"""Process-level production check route against a controlled stalled TLS peer.

The service DB is fake. The peer is a TCP fixture, not PostgreSQL. No secrets
are placed in arguments or logs, and no server resources are removed.
"""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from check_api_target_live import ROOT, SOURCE_ID, TARGET


def run():
    registry_path = TARGET / "resources.json"
    registry = json.loads(registry_path.read_text())
    registry["check_cancel_live"] = {"state": "starting", "service_db": "fake", "target": "synthetic TCP stall"}
    target = socket.socket()
    target.bind(("127.0.0.1", 0))
    target.listen(10)
    target.settimeout(5)
    target_port = target.getsockname()[1]
    policy = TARGET / "check_cancel_policy.toml"
    policy.write_text(f'version=1\n[[targets]]\nhost="127.0.0.1"\nports=[{target_port}]\ncidrs=["127.0.0.1/32"]\n')
    registry["check_cancel_live"].update(target_port=target_port, policy=str(policy))
    registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(20)
    api_port = listener.getsockname()[1]
    env = dict(os.environ)
    env["DFM_FAKE_POLICY"] = str(policy)
    api = None
    clients, peers = [], []
    try:
        api = subprocess.Popen([sys.executable, "-B", str(ROOT / "tests/check_api_target_live.py"), "--server",
                                str(listener.fileno()), str(target_port)], pass_fds=(listener.fileno(),), env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        registry["check_cancel_live"].update(api_pid=api.pid, api_port=api_port, state="running")
        registry_path.write_text(json.dumps(registry, indent=2) + "\n")
        listener.close()
        listener = None

        def request(method, path):
            conn = http.client.HTTPConnection("127.0.0.1", api_port, timeout=6)
            try:
                conn.request(method, path)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        deadline = time.monotonic() + 8
        while True:
            try:
                if request("GET", "/health") == (200, {"status": "ok"}): break
            except (OSError, http.client.HTTPException):
                pass
            if time.monotonic() >= deadline or api.poll() is not None:
                raise RuntimeError("API failed to start")
            time.sleep(0.05)

        def open_check():
            client = socket.create_connection(("127.0.0.1", api_port), timeout=3)
            client.sendall(f"POST /api/v1/sources/{SOURCE_ID}/check HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n".encode())
            clients.append(client)
            peer, _ = target.accept()
            peer.settimeout(5)
            request_bytes = b""
            while len(request_bytes) < 8:
                fragment = peer.recv(8 - len(request_bytes))
                assert fragment
                request_bytes += fragment
            assert request_bytes == b"\x00\x00\x00\x08\x04\xd2\x16\x2f"  # PostgreSQL SSLRequest
            peers.append(peer)

        for _ in range(4): open_check()
        def children_of(pid):
            value = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, text=True)
            if value.returncode == 1: return []
            assert value.returncode == 0
            return [int(item) for item in value.stdout.split()]

        infrastructure = children_of(api.pid)
        workers = [child for pid in infrastructure for child in children_of(pid)]
        assert len(infrastructure) == 8 and len(workers) == 4
        status, result = request("POST", f"/api/v1/sources/{SOURCE_ID}/check")
        assert status == 503 and result["error"]["code"] == "operation_unavailable"
        target.settimeout(0.2)
        try:
            extra, _ = target.accept()
        except TimeoutError:
            pass
        else:
            extra.close()
            raise AssertionError("saturated check opened a fifth target socket")
        target.settimeout(5)
        cancellation_started = time.monotonic()
        for client in clients: client.close()
        clients.clear()
        for peer in peers:
            assert peer.recv(1) == b""
            peer.close()
        peers.clear()
        assert time.monotonic() - cancellation_started < 5

        settle = time.monotonic() + 2
        while any(pid in children_of(parent) for pid in workers for parent in infrastructure) and time.monotonic() < settle:
            time.sleep(0.02)
        assert not any(pid in children_of(parent) for pid in workers for parent in infrastructure), "a cancelled worker was not reaped"

        open_check()
        children = children_of(api.pid)
        assert set(children) == set(infrastructure)
        shutdown_started = time.monotonic()
        api.terminate()
        assert peers[0].recv(1) == b""
        api.wait(timeout=5)
        assert time.monotonic() - shutdown_started < 5
        settle = time.monotonic() + 2
        while time.monotonic() < settle:
            live = []
            for pid in children:
                try: os.kill(pid, 0)
                except ProcessLookupError: pass
                else: live.append(pid)
            if not live: break
            time.sleep(0.02)
        for pid in children:
            try: os.kill(pid, 0)
            except ProcessLookupError: pass
            else: raise AssertionError("worker remained after shutdown")
        assert time.monotonic() - shutdown_started < 5
        registry["check_cancel_live"].update(state="passed", api_stopped=True,
                                              saturation=4, extra_connect=False,
                                              disconnect_peers_eof=True, shutdown_peer_eof=True)
        print("PASS real HTTP: saturation=4, fifth=503, disconnect EOF/reap, shutdown EOF/reap; fake service DB, synthetic TLS stall")
    except BaseException as error:
        registry["check_cancel_live"].update(state="failed", failure_type=type(error).__name__)
        trace = error.__traceback__
        while trace is not None and trace.tb_next is not None:
            trace = trace.tb_next
        print("FAIL cancellation fixture:", type(error).__name__, "line", trace.tb_lineno if trace else "unknown")
        raise SystemExit(1) from None
    finally:
        for client in clients: client.close()
        for peer in peers: peer.close()
        target.close()
        if listener is not None: listener.close()
        try:
            if api is not None and api.poll() is None:
                api.terminate()
                try: api.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    api.kill()  # Exact own Popen process only.
                    api.wait(timeout=5)
            registry["check_cancel_live"]["api_stopped"] = api is None or api.poll() is not None
        except Exception:
            registry["check_cancel_live"].update(state="cleanup failed", api_stopped=False)
        finally:
            registry_path.write_text(json.dumps(registry, indent=2) + "\n")
    if registry["check_cancel_live"]["state"] == "cleanup failed": raise SystemExit(1)


if __name__ == "__main__":
    run()
