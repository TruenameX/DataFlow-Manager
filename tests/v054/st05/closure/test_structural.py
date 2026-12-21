"""Small missing structural cases. No application startup, fixtures or real files."""
import ctypes, hashlib, io, json, os, resource, sys, types, zipfile
from pathlib import Path
from types import SimpleNamespace
from io import BytesIO

def main():
    if not __debug__ or not sys.flags.no_site or not sys.flags.isolated or sys.platform!='darwin':
        raise SystemExit(77)
    resource.setrlimit(resource.RLIMIT_CPU,(10,10))
    import signal
    signal.alarm(20)
    m=json.loads((Path(__file__).parents[1]/'CANDIDATE_MANIFEST.json').read_bytes())
    sources={}
    for name in ('sdk','formats','format_orc','format_avro','format_xlsx','worker'):
        file='src/dataflow_manager/connectors/'+name+'.py'
        data=Path(file).read_bytes()
        assert hashlib.sha256(data).hexdigest()==m['sha256'][file]
        sources[name]=data
    site=Path.cwd()/'.venv/lib/python3.12/site-packages'
    assert site.resolve()==site
    paths=[str(site/p) for p in ['defusedxml','pyarrow','numpy','numpy.libs','dateutil','six.py']]
    paths+=['/Library/Frameworks/Python.framework/Versions/3.12/lib','/usr/lib','/System/Library','/dev/urandom','/dev/null']
    policy='(version 1)(deny default)(allow sysctl-read)(allow file-read* (literal '+json.dumps(str(site))+') '+''.join('(subpath '+json.dumps(p)+')' for p in paths)+')'
    lib=ctypes.CDLL('/usr/lib/libsandbox.dylib')
    if lib.sandbox_init(policy.encode(),0,None)!=0 or lib.sandbox_check(os.getpid(),b'network-outbound',0)!=1:
        raise SystemExit(77)
    sys.path.append(str(site))
    pkg=sys.modules['structural']=types.ModuleType('structural')
    pkg.__path__=[]
    for name,source in sources.items():
        key='structural.'+name
        mod=sys.modules[key]=types.ModuleType(key)
        setattr(pkg,name,mod)
        mod.__package__='structural'
        exec(compile(source,name+'.py','exec'),vars(mod))
    out={}
    def rejects(label,fn,expected='resource_limit'):
        try:
            fn()
        except pkg.sdk.ConnectorError as e:
            assert e.code==expected
            out[label]=e.code
        else:
            raise AssertionError(label)
    # Inject a failure before any request can be read. No OS limits are changed.
    class Unavailable(Exception):
        pass
    def unavailable(which, value):
        if which == failed:
            raise Unavailable
    pkg.worker.sys = SimpleNamespace()  # no input channel
    pkg.worker.resource = SimpleNamespace(setrlimit=unavailable, RLIMIT_CORE=1, RLIMIT_NOFILE=2, RLIMIT_CPU=3)
    pkg.worker.os = SimpleNamespace(umask=lambda _:None)
    pkg.worker.logging = SimpleNamespace(disable=lambda _:None, CRITICAL=50)
    for failed in (1,2,3):
        try:
            pkg.worker.main()
        except Unavailable:
            out['38 limit '+str(failed)]='aborted before stdin'
        else:
            raise AssertionError('continued without limit')
    orc=pkg.format_orc
    rejects('08 zero compression block',lambda:orc.preflight(BytesIO(b'ORCx\x08\x01\x18\x00\x04')))
    stripe=bytes([8,3,16,0,24,1,32,0,40,1])
    tail=bytes([18,12,26,10])+stripe
    obj=SimpleNamespace(reader=SimpleNamespace(serialized_file_tail=lambda:tail),nstripes=1,nrows=1)
    orc.check_stripes(BytesIO(b'ORCx'),obj,4,0)
    rejects('09 stripe beyond payload',lambda:orc.check_stripes(BytesIO(b'ORCx'),obj,3,0))
    obj.nrows=2
    rejects('09 row mismatch',lambda:orc.check_stripes(BytesIO(b'ORCx'),obj,4,0))
    def cells(n):
        stream=BytesIO()
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_STORED) as z:
            z.writestr('xl/workbook.xml',b'<sheet>'+b'<c/>'*n+b'</sheet>')
        pkg.format_xlsx._check_package(stream)
    cells(100000)
    rejects('14 cells 100001',lambda:cells(100001))
    rejects('15 unterminated quoted record',lambda:pkg.formats._csv_grammar(BytesIO(b'"'+b'x'*262144),',',1))
    import pyarrow
    schema=b'{"type":"record","fields":[{"name":"i","type":"int"}]}'
    sync=b'a'*16
    header=b'Obj\x01\x02\x16avro.schema'+bytes([2*len(schema)])+schema+b'\x00'+sync
    def inspect(block):
        return pkg.format_avro.inspect(BytesIO(header+block),verify=True)
    inspect(b'\x02\x02\x00'+sync)
    rejects('11 sync mismatch',lambda:inspect(b'\x02\x02\x00'+b'b'*16),'conversion_error')
    rejects('11 zero block count',lambda:inspect(b'\x00'))
    print(json.dumps(dict(candidate=m['candidate'],status='PASS',controls=3,checks=out,arrow=pyarrow.__version__),indent=2))

if __name__=='__main__':main()
