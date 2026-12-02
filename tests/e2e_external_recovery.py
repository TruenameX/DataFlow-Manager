"""Owned anchor-loss recovery using the production HTTP/PG18/PG14 E2E.

The existing E2E harness performs all identity, credential, and cleanup gates.
This test adds a controlled failure of one *identified direct child* anchor,
requires rejection, stops the old application, verifies the observed children
are gone, and starts an unmodified production Uvicorn on the same listener.
No process is signalled by a name search or a previously saved PID.
"""
import importlib.util
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("dfm_e2e_owned_recovery", ROOT / "tests/e2e_pg18_pg14.py")
e2e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e2e)
original_popen = subprocess.Popen
original_request = e2e.request
proxy = None
injected = False


class OwnedApp:
    def __init__(self, args, kwargs):
        self.args = list(args)
        self.kwargs = dict(kwargs)
        self.owned = []
        self.process = original_popen(args, **kwargs)

    @property
    def pid(self):
        return self.process.pid

    def poll(self):
        return self.process.poll()

    def wait(self, *args, **kwargs):
        return self.process.wait(*args, **kwargs)

    def terminate(self):
        return self.process.terminate()

    def kill(self):
        return self.process.kill()

    def restart(self, port):
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(20)
        args = list(self.args)
        args[args.index("--fd") + 1] = str(listener.fileno())
        kwargs = dict(self.kwargs)
        kwargs["pass_fds"] = (listener.fileno(),)
        try:
            self.process = original_popen(args, **kwargs)
        finally:
            listener.close()


def instrumented_popen(args, **kwargs):
    global proxy
    if (isinstance(args, (tuple, list)) and len(args) >= 4 and args[0] == sys.executable
            and list(args[1:4]) == ["-m", "uvicorn", "dataflow_manager.main:app"]):
        e2e.require(proxy is None, "DUPLICATE_API")
        proxy = OwnedApp(args, kwargs)
        return proxy
    return original_popen(args, **kwargs)


def process_absent(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def instrumented_request(port, method, path, body=None):
    global injected
    if not injected and method == "POST" and path.endswith("/check"):
        injected = True
        e2e.require(proxy is not None and proxy.poll() is None, "API_NOT_OWNED")
        parents = e2e.children(proxy.pid)
        e2e.require(len(parents) == 8, "PARENT_INVENTORY")
        pairs = [(pid, e2e.children(pid)) for pid in parents]
        launchers = [(pid, kids[0]) for pid, kids in pairs if len(kids) == 1]
        e2e.require(len(launchers) == 4, "WORKER_INVENTORY")
        launcher, worker = launchers[0]
        anchor = os.getpgid(launcher)
        e2e.require(anchor in parents and anchor != launcher and os.getpgid(anchor) == anchor,
                    "ANCHOR_IDENTITY")
        owned = parents + [child for _, child in launchers]
        proxy.owned.extend(owned)
        # The anchor is a verified direct child and live group leader of our
        # identified launcher; only this exact PID is signalled.
        os.kill(anchor, signal.SIGKILL)
        started = time.monotonic()
        while not process_absent(anchor):
            e2e.require(time.monotonic() - started < 3, "ANCHOR_NOT_REAPED")
            time.sleep(0.01)
        code, result = original_request(port, method, path, body)
        e2e.require(code == 503 and result["error"]["code"] == "operation_unavailable", "NOT_READY")
        not_ready = time.monotonic()
        # An external operator may not signal the unanchored process group.
        # Ask the owned application to stop; it instructs its launcher to reap.
        proxy.terminate()
        proxy.wait(timeout=15)
        end = time.monotonic() + 3
        while any(not process_absent(pid) for pid in owned):
            e2e.require(time.monotonic() < end, "OWNED_PROCESS_REMAINED")
            time.sleep(0.02)
        stopped = time.monotonic()
        proxy.restart(port)
        end = time.monotonic() + 10
        while True:
            e2e.require(proxy.poll() is None, "RESTART_EXIT")
            try:
                if original_request(port, "GET", "/health") == (200, {"status": "ok"}):
                    break
            except (OSError, TimeoutError):
                pass
            e2e.require(time.monotonic() < end, "RESTART_TIMEOUT")
            time.sleep(0.05)
        new_parents = e2e.children(proxy.pid)
        new_workers = [child for parent in new_parents for child in e2e.children(parent)]
        e2e.require(len(new_parents) == 8 and len(new_workers) == 4, "RESTART_INVENTORY")
        proxy.owned.extend(new_parents + new_workers)
        # The unchanged E2E harness now performs its actual successful check
        # against saved PG18 configuration and real TLS/SCRAM PG14.
        print(f"RECOVERY anchor={anchor} launcher={launcher} worker={worker} "
              f"not_ready={not_ready-started:.3f}s cleanup={stopped-started:.3f}s "
              f"all_owned_gone=yes restart_pid={proxy.pid}")
    return original_request(port, method, path, body)


if __name__ == "__main__":
    failed = False
    try:
        e2e.require(len(sys.argv) == 2, "RUN_ID_REQUIRED")
        subprocess.Popen = instrumented_popen
        e2e.request = instrumented_request
        e2e.run(sys.argv[1])
        e2e.require(injected, "RECOVERY_NOT_EXERCISED")
    except Exception as error:
        print("RECOVERY_FAILED " + type(error).__name__, file=sys.stderr)
        failed = True
    finally:
        subprocess.Popen = original_popen
        if proxy is not None:
            try:
                if proxy.poll() is None:
                    parents = e2e.children(proxy.pid)
                    proxy.owned.extend(parents + [child for parent in parents for child in e2e.children(parent)])
                    proxy.terminate()
                    proxy.wait(timeout=15)
                deadline = time.monotonic() + 3
                while any(not process_absent(pid) for pid in set(proxy.owned)):
                    e2e.require(time.monotonic() < deadline, "FINAL_OWNED_PROCESS_REMAINS")
                    time.sleep(0.02)
            except Exception:
                print("RECOVERY_CLEANUP_UNCONFIRMED", file=sys.stderr)
                failed = True
    if failed:
        sys.exit(1)
