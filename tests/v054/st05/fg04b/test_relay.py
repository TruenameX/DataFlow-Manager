"""Loopback tests, synthetic echo only, never Docker or PostgreSQL."""
import json
from pathlib import Path
import runpy
import socket
import subprocess
import unittest

here=Path(__file__).resolve().parent
listen=runpy.run_path(str(here/'relay.py'))['listen']
preview=runpy.run_path(str(here.parent/'preview.py'))
model=runpy.run_path(str(here.parent/'completion/test_completion.py'))


class Relay(unittest.TestCase):
    def setUp(self):
        self.children=[]
        self.pids=[]

    def spawn(self,stream):
        proc=subprocess.Popen(['/bin/cat'],stdin=stream,stdout=stream,stderr=subprocess.DEVNULL,env={})
        self.children.append(proc)
        return proc

    def test_binary_and_stop(self):
        data=bytes(range(256))*300
        with listen(self.spawn,self.pids.append) as relay:
            self.assertEqual(relay.socket.getsockname(),('127.0.0.1',relay.port))
            with self.assertRaises(RuntimeError):relay.check(5432)
            with self.assertRaises(RuntimeError):relay.check(relay.port+1)
            self.assertFalse(relay.verify_request(None,('192.0.2.1',9999)))
            client=socket.create_connection(relay.server_address,timeout=4)
            self.addCleanup(client.close)
            client.sendall(data)
            out=b''
            while len(out)<len(data):
                block=client.recv(65536)
                self.assertTrue(block)
                out+=block
            self.assertEqual(out,data)
        self.assertEqual(client.recv(1),b'')
        self.assertEqual(self.pids,[p.pid for p in self.children])
        self.assertTrue(all(p.poll() is not None for p in self.children))
        self.assertFalse(relay.thread.is_alive())

    def test_peer_eof_releases_lease(self):
        import fcntl
        import tempfile
        tree=runpy.run_path(str(here.parent/'completion/tree.py'))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'open').touch()
            with (root/'lease').open('xb') as fd:
                fcntl.flock(fd,fcntl.LOCK_SH)
                peer,child=socket.socketpair()
                with peer,child,subprocess.Popen(['/bin/cat'],stdin=child,stdout=child,
                        pass_fds=(fd.fileno(),),env={}) as proc:
                    child.close()
                    fd.close()
                    peer.sendall(b'check')
                    peer.settimeout(3)
                    self.assertEqual(peer.recv(5),b'check')
                    peer.close()
                    tree['drain'](root,timeout=3)
                    self.assertEqual(proc.wait(timeout=3),0)

    def test_spawn_rejected(self):
        def deny(stream):
            raise RuntimeError
        with self.assertRaises(RuntimeError):
            with listen(deny,self.pids.append) as relay:
                with socket.create_connection(relay.server_address,timeout=3) as client:
                    self.assertEqual(client.recv(1),b'')
                self.assertTrue(relay.failed.is_set())
        self.assertFalse(self.pids)

    def test_no_publication(self):
        info={'HostConfig':dict(PortBindings=None),'NetworkSettings':dict(Ports={'5432/tcp':[]})}
        preview['unpublished_ports'](info)
        info['NetworkSettings']['Ports']['5432/tcp']=[dict(HostIp='127.0.0.1',HostPort='55678')]
        with self.assertRaises(RuntimeError):preview['unpublished_ports'](info)
        info['HostConfig']['PortBindings']={'5432/tcp':[dict(HostIp='0.0.0.0',HostPort='')]}
        info['NetworkSettings']['Ports']={}
        with self.assertRaises(RuntimeError):preview['unpublished_ports'](info)

    def test_recovery(self):
        case=model['Recovery']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.running()
        path=case.root/'intent'
        path.write_text(json.dumps({**json.loads(path.read_text()),'transport':'exec-loopback'}))
        case.denied()
        case.info['HostConfig']['PortBindings']={}
        case.info['NetworkSettings']['Ports']={'5432/tcp':None}
        case.recover()
        self.assertFalse(case.pending)


if __name__=='__main__':
    unittest.main(verbosity=2)
