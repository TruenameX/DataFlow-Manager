"""Integration of the real provisioning callback, fixture and lifecycle without Docker."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import runpy
import sys
from types import ModuleType,SimpleNamespace
import unittest
from unittest.mock import MagicMock,patch

d=Path(__file__).resolve().parents[1]
preview=runpy.run_path(str(d/'preview.py'))
recovery=SimpleNamespace(**runpy.run_path(str(d/'completion/recovery.py')))
model=runpy.run_path(str(d/'completion/test_completion.py'))


class Provision(unittest.TestCase):
    def exercise(self, refuse=False):
        case=model['Recovery']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        old=os.umask(0o077)
        self.addCleanup(os.umask,old)
        base=case.root.resolve()
        pg=ModuleType('synthetic')
        template,pin=preview['PINS']['postgres']
        body=preview['checked'](preview['ROOT']/template,pin)
        code=preview['adapted']('postgres',body.decode())
        driver=MagicMock()
        conn=driver.connect.return_value.__enter__.return_value
        conn.info.server_version=180006
        with patch.dict(sys.modules,psycopg=driver):
            exec(compile(code,template,'exec'),vars(pg))
        def certificates(folder):
            folder.mkdir()
            for item in ('ca.pem','server.pem','server.key'):
                (folder/item).write_text('synthetic placeholder')
        pg.write_tls=certificates
        case.info['HostConfig']['PortBindings']={}
        case.info['NetworkSettings']['Ports']={'5432/tcp':[]}
        events=[]
        class Docker:
            def __call__(self,*args,data=None):
                if args[:2]==('network','create'):
                    assert '--internal' in args
                    return case.n
                if args[:2]==('network','inspect'):
                    return json.dumps([case.net])
                if args[0]=='create':
                    assert '-p' not in args and '--pull=never' in args
                    assert 'listen_addresses=127.0.0.1' in args[-1]
                    self.uid=args[args.index('--label')+3].split('=')[1]
                    case.info['Config']['Labels']['dfm.v054']=self.uid
                    return case.c
                if args[0]=='inspect':
                    return self.uid if '--format' in args else json.dumps([case.info])
                if args[0]=='cp':
                    assert isinstance(data,bytes) and data
                    events.append('copy')
                elif args[0]=='start':
                    case.info['State']['Running']=True
                    case.net['Containers']={case.c:{}}
                    case.info['NetworkSettings']['Networks'][case.name]['NetworkID']=case.n
                elif args[0]=='exec':
                    assert 'pg_isready' in args[-1]
                    events.append('ready')
                else:
                    raise AssertionError
            def pg_stream(self,cid,sock):
                assert cid==case.c and sock=='pair'
                events.append('stream')
        @contextmanager
        def listen(spawn,register):
            assert callable(spawn)
            if refuse:
                case.info['NetworkSettings']['Ports']={'5432/tcp':[{}]}
            spawn('pair')
            def check(port):
                assert port==55123
            try:
                yield SimpleNamespace(port=55123,check=check)
            finally:
                events.append('close')
        with patch.dict(preview['database'].__wrapped__.__globals__,PLAN={'session':case.session},
                        JOURNAL=base,recovery=recovery,docker=Docker()):
            with preview['database'](base,case.image,pg,SimpleNamespace(listen=listen)) as stand:
                self.assertEqual(stand.env()['DFM_DB_PORT'],'55123')
                self.assertEqual(conn.execute.call_count,2)
                self.assertEqual(driver.connect.call_count,1)
        self.assertEqual(events,['copy','ready','stream','close'])
        self.assertTrue((base/'relay_closed').exists())

    def test_create_to_listener(self):
        self.exercise()

    def test_unexpected_binding(self):
        with self.assertRaisesRegex(RuntimeError,'Preview isolation'):
            self.exercise(True)


if __name__=='__main__':
    unittest.main(verbosity=2)
