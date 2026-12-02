"""macOS dyld syscall-library observations for the pinned synthetic fixture.

This is process-scoped instrumentation, not kernel packet capture. It does not
observe XPC calls, helper processes, static calls, or other deployed builds.
"""
import os
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path


def trace_connect(hostaddr, port):
    """Capture resolver/connect events in one instrumented child check."""
    source = Path(__file__).with_name('spike_dns_interpose.c').resolve()
    with tempfile.TemporaryDirectory(prefix='spike_interpose_', dir=Path(__file__).parent) as temp:
        library = Path(temp) / 'probe.dylib'
        subprocess.run(['/usr/bin/clang', '-dynamiclib', '-o', str(library), str(source)],
                       check=True, capture_output=True)
        reader, writer = os.pipe()
        program = '''import os, socket, psycopg
fd=int(os.environ["DFM_SPIKE_TRACE_FD"])
socket.getaddrinfo("localhost", 80)
os.write(fd,b"begin\\n")
if os.environ["DFM_SPIKE_ADDR"]:
 try:
  psycopg.connect(host="check.test",hostaddr=os.environ["DFM_SPIKE_ADDR"],port=int(os.environ["DFM_SPIKE_PORT"]),user="synthetic",dbname="synthetic",sslmode="disable",connect_timeout=2)
 except psycopg.OperationalError: pass
os.write(fd,b"end\\n")
'''
        env = dict(os.environ, DYLD_INSERT_LIBRARIES=str(library),
                   DFM_SPIKE_TRACE_FD=str(writer), DFM_SPIKE_PORT=str(port),
                   DFM_SPIKE_ADDR=hostaddr or '')
        try:
            subprocess.run([sys.executable, '-B', '-c', program], env=env, pass_fds=(writer,),
                           check=True, capture_output=True, timeout=8)
        finally:
            os.close(writer)
        with os.fdopen(reader) as stream:
            observed = stream.read().splitlines()
        begin = observed.index('begin')
        end = observed.index('end', begin + 1)
        stage = observed[begin + 1:end]
        assert 'getaddrinfo localhost' in observed[:begin]
        return stage


def run():
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0)); listener.listen(); listener.settimeout(5)
    port = listener.getsockname()[1]
    hits = []

    def peer():
        with listener.accept()[0]:
            hits.append(True)
        listener.close()

    thread = threading.Thread(target=peer)
    thread.start()
    stage = trace_connect('127.0.0.1', port)
    thread.join(5)
    assert not thread.is_alive() and hits == [True]
    # Fail on every additional observed resolver call or connection attempt.
    # The connect to the fixture is itself the positive control for connect.
    assert stage == ['getaddrinfo 127.0.0.1', f'connect 127.0.0.1 {port}'], stage
    print('positive_control_getaddrinfo=observed')
    print('positive_control_connect=observed')
    print('connect_stage_events=', stage)
    print('limitations: dyld interposition, no kernel capture/XPC/other build proof')


if __name__ == '__main__':
    run()
