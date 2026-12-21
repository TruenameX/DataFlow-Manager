"""Offline-only. Synthetic scripts, real subprocess leases, in-memory Docker model."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

HERE = Path(__file__).resolve().parent
def load(path):
    return SimpleNamespace(**runpy.run_path(str(path)))

tree = load(HERE/'tree.py')
recovery = load(HERE/'recovery.py')
preview = load(HERE.parent/'preview.py')


class Tree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/private/tmp')
        self.addCleanup(tmp.cleanup)
        base = self.base = Path(tmp.name)
        site = base/'site'
        site.mkdir()
        (site/'hook.pth').write_text('import canary')
        (site/'canary.py').write_text('raise RuntimeError')
        (base/'sitecustomize.py').write_text('raise RuntimeError')
        runtime = self.runtime = base/'runtime'
        for module in tree.MODULES:
            path = runtime/'src'/Path(*module.split('.')).with_suffix('.py')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text("""import sys, subprocess, time
assert sys.flags.isolated and sys.flags.no_site and 'site' not in sys.modules
assert '' not in sys.path and sys.pycache_prefix=='/dev/null'
if sys.argv[1:] == ['recursive']:
    subprocess.run([sys.executable,'-B','-m','dataflow_manager.security.check_worker'],check=True)
if sys.argv[1:] == ['hold']:
    time.sleep(20)
""")
        (runtime/'src/uvicorn.py').write_text("""def run(*a,**kw):
    assert kw['app_dir'] is None
    if kw['fd']==10:
        import time
        time.sleep(20)
""")
        (site/'hook.pth').rename(base/'hook.pth')
        expected = tree.fingerprint(site)
        (base/'hook.pth').rename(site/'hook.pth')
        self.wrapper = tree.prepare(base,runtime,site,expected,time.monotonic()+30,(HERE/'tree.py').read_bytes())
        self.assertFalse((runtime/'deps/hook.pth').exists())

    def spawn(self,*args):
        p = subprocess.Popen([self.wrapper,*args], cwd=self.base, env={'PYTHONPATH':str(self.base)},
                             stdin=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        def finish():
            if p.poll() is None:
                p.kill()
            p.communicate(timeout=3)
        self.addCleanup(finish)
        return p

    def ready(self):
        for _ in range(100):
            if (self.base/'members').exists():
                return
            time.sleep(.02)
        self.fail('no admission')

    def test_isolated_all_roles(self):
        for module in tree.MODULES:
            p = self.spawn('-B','-m',module,'recursive')
            err = p.communicate(timeout=4)[1]
            self.assertEqual(p.returncode,0,err)
        for args in (tree.ANCHOR,['api','9']):
            p = self.spawn(*args)
            err = p.communicate(timeout=4)[1]
            self.assertEqual(p.returncode,0,err)
        self.assertEqual(len((self.base/'members').read_text().splitlines()),10)

    def test_tamper(self):
        (self.runtime/'src/extra.py').touch()
        self.assertNotEqual(self.spawn('api','5').wait(3),0)

    def test_foreign_module(self):
        self.assertNotEqual(self.spawn('-B','-m','live').wait(3),0)

    def test_late_spawn(self):
        tree.drain(self.base)
        self.assertNotEqual(self.spawn('api','5').wait(3),0)

    def exercise(self,mode):
        worker = self.spawn('-B','-m','dataflow_manager.execution.worker','hold')
        self.ready()
        proc = self.spawn(*tree.ANCHOR)
        if mode=='crash':
            proc.kill()
        if mode=='normal':
            proc.stdin.close()
            proc.stdin = None
        def supervise():
            tree.supervise(self.base,proc,time.monotonic()+(-1 if mode=='timeout' else 5),
                           lambda: mode=='cancel')
        if mode=='normal':
            supervise()
        else:
            with self.assertRaises((InterruptedError,RuntimeError)):
                supervise()
        self.assertEqual(worker.wait(3),125)
        self.assertIsNotNone(proc.poll())

    def test_timeout(self): self.exercise('timeout')
    def test_cancel(self): self.exercise('cancel')
    def test_normal(self): self.exercise('normal')
    def test_launcher_death(self): self.exercise('crash')

    def test_registration_failure(self):
        launcher = self.spawn(*tree.ANCHOR)
        self.ready()
        def fail():
            raise OSError('synthetic journal failure')
        with self.assertRaises(OSError):
            tree.supervise(self.base, launcher, time.monotonic()+3, lambda: False, fail)
        self.assertIsNotNone(launcher.poll())
        self.assertFalse((self.base/'open').exists())

    def test_modified_in_place(self):
        path = self.runtime/'src/uvicorn.py'
        original = path.stat()
        path.write_bytes(path.read_bytes().replace(b'==10',b'==11'))
        os.utime(path,ns=(original.st_atime_ns,original.st_mtime_ns))
        self.assertNotEqual(self.spawn('api','9').wait(3),0)

        self.assertFalse((self.base/'members').exists())

    def test_api_death(self):
        api = self.spawn('api','10')
        self.ready()
        self.assertIn(' api',(self.base/'members').read_text())
        api.kill()
        self.assertNotEqual(api.wait(3),0)
        tree.drain(self.base)


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.session = 'a'*32
        self.uid = 'd'*12
        self.n, self.c = 'b'*64,'c'*64
        self.image = 'sha256:'+'1'*64
        self.name = 'dfm-preview-'+self.session
        self.calls = []
        self.pending = {}
        self.info = dict(Id=self.c,Image=self.image,Config=dict(Labels={'dfm.preview':self.session,'dfm.v054':self.uid}),
            State=dict(Running=False),Mounts=[],NetworkSettings=dict(Networks={self.name:dict(NetworkID='')}),
            HostConfig=dict(NetworkMode=self.n,Privileged=False,Binds=[],Tmpfs={'/var/lib/postgresql':'rw,size=384m'},
                Memory=512*1024**2,NanoCpus=2000000000,PidsLimit=512,
                PortBindings={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort='')]}))
        self.net = dict(Id=self.n,Name=self.name,Labels={'dfm.preview':self.session},
                        Driver='bridge',Internal=True,Containers={})
        recovery.record(self.root,'intent',dict(session=self.session,owner='ST05-F',uid=os.getuid(),
                                               observer=os.getpid(),image=self.image))

    def create(self,kind,ack=False):
        recovery.record(self.root,kind+'.pending',self.session if kind=='network' else self.uid)
        self.pending[kind] = self.n if kind=='network' else self.c
        if ack:
            recovery.record(self.root,kind+'.id',self.pending[kind])

    def cli(self,kind,verb,*args):
        if verb=='ls':
            if 'id='+dict(network=self.n,container=self.c)[kind] not in args:
                self.assertIn('label=dfm.preview='+self.session,args)
            return self.pending.get(kind,'')
        self.assertEqual(args[-1],self.pending[kind])
        if verb=='inspect':
            return json.dumps([self.net if kind=='network' else self.info])
        self.assertEqual(verb,'rm')
        self.calls.append(self.pending.pop(kind))
        self.net['Containers']={}

    def recover(self):
        recovery.recover(self.root,self.cli,preview,attempts=1)

    def test_lost_network(self):
        self.create('network')
        self.recover()
        self.assertEqual(self.calls,[self.n])

    def test_lost_container(self):
        self.create('network',True)
        self.create('container')
        self.recover()
        self.assertEqual(self.calls,[self.c,self.n])

    def running(self):
        self.create('network',True)
        self.create('container',True)
        self.net['Containers']={self.c:{}}
        self.info['State']['Running']=True
        self.info['NetworkSettings']=dict(Networks={self.name:dict(NetworkID=self.n)},
            Ports={'5432/tcp':[dict(HostIp='127.0.0.1',HostPort='55123')]})
    def test_running(self):
        self.running()
        self.recover()
        self.assertFalse(self.pending)

    def test_missing_port_cleanup_only(self):
        self.running()
        self.info['NetworkSettings']['Ports']={'5432/tcp':None}
        with self.assertRaises(RuntimeError):
            preview.endpoint(self.info,55123)
        self.recover()
        self.assertFalse(self.pending)

    def test_missing_port_without_confirmation(self):
        self.running()
        self.info['NetworkSettings']['Ports']={}
        (self.root/'container.id').unlink()
        self.denied()

    def test_wildcard_denied(self):
        self.running()
        self.info['NetworkSettings']['Ports']['5432/tcp'][0]['HostIp']='0.0.0.0'
        self.denied()

    def denied(self):
        with self.assertRaises(RuntimeError):
            self.recover()
        self.assertFalse(self.calls)
        self.assertFalse((self.root/'removed').exists())

    def test_duplicate(self):
        self.create('network')
        self.pending['network']+='\n'+'9'*64
        self.denied()

    def test_absent(self):
        self.create('network')
        self.pending.clear()
        self.denied()

    def test_foreign_network(self):
        self.create('network')
        self.net['Containers']={'foreign':{}}
        self.denied()

    def test_foreign_image(self):
        self.create('network',True)
        self.create('container')
        self.info['Image']='unknown'
        self.denied()

    def test_foreign_id(self):
        self.create('network',True)
        self.pending['network']='9'*64
        self.denied()

    def test_no_success_after_uncertain_delete(self):
        self.create('network')
        def stale(kind,verb,*args):
            if verb=='rm':
                return ''
            return self.cli(kind,verb,*args)
        with self.assertRaises(RuntimeError):
            recovery.recover(self.root,stale,preview,attempts=1)
        self.assertFalse((self.root/'removed').exists())

    def test_endpoint_replaced(self):
        from unittest.mock import patch
        cli = recovery.Docker(self.root,[1,2],self.root)
        with patch.dict(recovery.Docker.__call__.__globals__, endpoint=lambda _: [1,3]):
            with patch.object(subprocess,'run') as run:
                with self.assertRaises(RuntimeError):
                    cli('network','ls')
                run.assert_not_called()

    def test_wrong_endpoint(self):
        with self.assertRaises(RuntimeError):
            recovery.endpoint(self.root)


if __name__=='__main__':
    unittest.main(verbosity=2)
