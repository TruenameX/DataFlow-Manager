"""Private host listener. Each client gets a binary docker exec stream, never a published port."""
from contextlib import contextmanager
import select
import socket
import socketserver
import subprocess
import threading

HOST = '127.0.0.1'


def require(ok):
    if not ok:
        raise RuntimeError('invalid FG04 relay')


def bridge(client, peer, closing):
    # The launcher owns both sockets. Losing it also closes the CLI's input.
    # Bounded nonblocking duplex queues avoid deadlock on small Darwin
    # socketpair buffers during simultaneous PostgreSQL reads and writes.
    other = {client:peer,peer:client}
    pending = {s:bytearray() for s in other}
    eof = set()
    for sock in other:
        sock.setblocking(False)
    while not closing.is_set():
        reads = [s for s in other if s not in eof and len(pending[other[s]])<65536]
        writes = [s for s in other if pending[s]]
        if eof and not writes:
            return
        ready, writable, _ = select.select(reads,writes,[],.2)
        for dest in writable:
            try:
                n = dest.send(pending[dest])
            except BlockingIOError:
                continue
            if not n:
                return
            del pending[dest][:n]
        for src in ready:
            buf = pending[other[src]]
            try:
                data = src.recv(65536-len(buf))
            except BlockingIOError:
                continue
            if not data:
                eof.add(src)
            buf.extend(data)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        relay = self.server
        peer, child = socket.socketpair()
        with peer, child:
            proc = relay.spawn(child)
            child.close()
            try:
                relay.register(proc.pid)
                try:
                    bridge(self.request,peer,relay.closing)
                except (ConnectionError,TimeoutError):
                    pass
            finally:
                peer.close()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2)


class Listener(socketserver.ThreadingTCPServer):
    daemon_threads = False
    block_on_close = True

    def __init__(self, spawn, register):
        self.spawn = spawn
        self.register = register
        self.closing = threading.Event()
        self.failed = threading.Event()
        self.slots = threading.BoundedSemaphore(12)
        super().__init__((HOST,0),Handler)
        self.port = self.server_address[1]

    def server_activate(self):
        super().server_activate()
        # Darwin may reject SO_ACCEPTCONN. Prove the exact listener with a
        # local handshake before enabling any forwarding to the container.
        address=self.socket.getsockname()
        require(address[0]==HOST and 1024<=address[1]<=65535 and address[1]!=5432)
        self.socket.settimeout(2)
        with socket.create_connection(address,timeout=2) as probe:
            accepted,peer=self.socket.accept()
            with accepted:
                require(peer==probe.getsockname() and accepted.getsockname()==address)
        self.socket.settimeout(None)
        self.verified_fd=self.socket.fileno()

    def verify_request(self,request,address):
        return address[0]==HOST and not self.closing.is_set() and self.slots.acquire(False)

    def process_request_thread(self,*args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()

    def handle_error(self,*args):
        self.failed.set()

    def check(self,port):
        require(type(port) is int and 1024<=port<=65535 and port!=5432)
        require(not self.closing.is_set() and not self.failed.is_set())
        require(self.thread.is_alive() and self.socket.getsockname()==(HOST,port))
        require(self.socket.fileno()==self.verified_fd and self.verified_fd>=0)


@contextmanager
def listen(spawn, register):
    with Listener(spawn,register) as server:
        server.thread = threading.Thread(target=server.serve_forever,args=(.1,),daemon=True)
        server.thread.start()
        try:
            server.check(server.port)
            yield server
        finally:
            server.closing.set()
            server.shutdown()
            server.thread.join()
    require(not server.failed.is_set())
