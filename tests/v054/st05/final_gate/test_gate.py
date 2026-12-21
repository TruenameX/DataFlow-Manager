"""Run injected pure checks inside the existing ST05-C deny-default sandbox."""
import hashlib
from pathlib import Path
import sys

def extra():
    # Called with the sandbox's synthetic inputs. No process or service is started.
    network, name = 'synthetic-network', 'synthetic-name'
    net = dict(Id=network,Labels={'dfm.preview':'test'},Driver='bridge',Internal=True,Containers={})
    network_check = ns['network_profile']
    network_check(net,network,'test')
    for key,value in [('Id','other'),('Driver','host'),('Internal',False),('Containers',{'other':{}}),
                      ('Labels',{'dfm.preview':'foreign'})]:
        deny('network '+key,lambda:network_check({**net,key:value},network,'test'))
    cfg = dict(NetworkMode=network,Privileged=False,Binds=[],Tmpfs={'/var/lib/postgresql':'rw,size=384m'},
               Memory=512*1024**2,NanoCpus=2000000000,PidsLimit=512,
               PortBindings={'5432/tcp':[{'HostIp':'127.0.0.1','HostPort':''}]})
    instance = dict(HostConfig=cfg,Mounts=[],NetworkSettings={'Networks':{name:{'NetworkID':network}}},
                    State={'Running':True})
    profile_check = ns['container_profile']
    profile_check(instance,network,name,True)
    profile_check({**instance,'State':{'Running':False}},network,name,False)
    for k,v in [('NetworkMode','host'),('Privileged',True),('Binds',['fixture']),
                ('Devices',['fixture']),('Tmpfs',{}),('Memory',0),('NanoCpus',0),('PidsLimit',-1),
                ('PortBindings',{}),('PublishAllPorts',True),('CapAdd',['fixture']),('VolumesFrom',['fixture'])]:
        deny('container '+k,lambda:profile_check({**instance,'HostConfig':{**cfg,k:v}},network,name,True))
    deny('mount',lambda:profile_check({**instance,'Mounts':[dict(Type='bind')]},network,name,True))
    deny('wrong attachment',lambda:profile_check(instance,'other',name,True))
    deny('stale state',lambda:profile_check(instance,network,name,False))
    deny('adapted tls bytes',lambda:ns['adapted']('tls','synthetic'))
    class Server:
        def __init__(self,stuck):
            self.stuck=stuck
            self.calls=[]
        def poll(self):
            return None
        def terminate(self):
            self.calls.append('terminate')
        def kill(self):
            self.calls.append('kill')
        def wait(self,timeout):
            self.calls.append(timeout)
            if self.stuck and timeout==20:
                raise subprocess.TimeoutExpired('fixture',timeout)
    server=Server(False)
    ns['stop_api'](server)
    assert server.calls==['terminate',20]
    server=Server(True)
    deny('forced stop is not success',lambda:ns['stop_api'](server))
    assert server.calls==['terminate',20,'kill',5]
    path=root/'fixture.py'
    path.write_bytes(b'checked')
    expected=hashlib.sha256(b'checked').hexdigest()
    ns['ROOT']=root
    ns['stage'](base/'runtime','fixture.py',expected)
    path.write_bytes(b'changed')
    assert (base/'runtime/fixture.py').read_bytes()==b'checked'
    deny('staging hash',lambda:ns['stage'](base/'other','fixture.py',expected))

if __name__=='__main__':
    if not __debug__ or not sys.flags.isolated or not sys.flags.no_site:
        raise SystemExit(77)
    import inspect,textwrap,json
    here=Path(__file__).resolve().parent
    original=here.parent/'closure/test_isolation.py'
    expected=json.loads((original.parent/'SHA256.json').read_bytes())['tests/v054/st05/closure/test_isolation.py']
    data=original.read_bytes()
    assert hashlib.sha256(data).hexdigest()==expected
    source=data.decode()
    marker='    assert not events and not canary.exists()'
    assert source.count(marker)==1
    snippet=textwrap.dedent(inspect.getsource(extra).split('\n',1)[1])
    source=source.replace(marker,textwrap.indent(snippet,'    ')+'\n'+marker)
    source=source.replace('positive=2','positive=7')
    exec(compile(source,'gate-sandbox','exec'),dict(__name__='__main__',__file__=__file__))
