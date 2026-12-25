"""Run an immutable build payload on a private, bounded, offline tmpfs."""
import hashlib,io,json,os,re,subprocess,sys,tarfile,time,uuid
from pathlib import Path
here=Path(__file__).resolve().parent
image='docker.io/library/spark@sha256:a521c1db19f0a0ff083ffd4be83c8448d56f3c2c4040eb947153e96cb243fd3c'
env=dict(PATH='/usr/local/bin:/usr/bin:/bin',DOCKER_HOST='unix://'+str(Path.home()/'.docker/run/docker.sock'),DOCKER_CONFIG=str(here/'empty'))
def cmd(*args,**kw):
    return subprocess.run(['docker',*args],env=env,capture_output=True,timeout=kw.pop('timeout',15),**kw)
def ids(key):
    r=cmd('container','ls','-aq','--no-trunc','--filter','label=dfm.build='+key)
    assert r.returncode==0
    return r.stdout.decode().split()
def stop(key):
    assert re.fullmatch('[a-f0-9]{32}',key)
    intent=json.loads((here/(key+'.json')).read_text())
    for i in ids(key):
        r=cmd('inspect','--format','{{.Name}} {{.Image}}',i)
        if r.returncode and not ids(key):break
        assert r.stdout.decode().strip()=='/dfm-build-'+key+' '+intent['image_id']
        cmd('stop','-t','4',i)
        if i in ids(key):cmd('rm',i)
    assert not ids(key)
if __name__=='__main__':
    if len(sys.argv)>1:
        stop(sys.argv[1])
        sys.exit()
    r=cmd('image','inspect','--format','{{.Id}} {{.Architecture}} {{.Os}} {{if index .Config "Volumes"}}1{{else}}0{{end}}',image)
    assert r.returncode==0 and r.stdout.split()[1:]==[b'amd64',b'linux',b'0']
    key=uuid.uuid4().hex
    paths=['Application.java','Transform.java','build.sh']
    intent=dict(image_id=r.stdout.split()[0].decode(),operation=key,image=image,deadline=time.time()+180,files={})
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w') as archive:
        for name in paths:
            p=Path('gateway')/name
            assert p.is_file() and not p.is_symlink()
            intent['files'][name]=hashlib.sha256(p.read_bytes()).hexdigest()
            archive.add(p,arcname=name)
    script="""set -eu
    cd /tmp
    export HOME=/tmp SPARK_HOME=/opt/spark LC_ALL=C
    df -h /tmp / >&2
    cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/cpu.max >&2
    tar xf -
    export JDK_BUILD="$(javac -version | cut -d' ' -f2)"
    echo "$JDK_BUILD" >&2
    export SPARK_JARS_SHA256="$(cd /opt/spark/jars; sha256sum -- *.jar | sha256sum | cut -d' ' -f1)"
    echo "$SPARK_JARS_SHA256" >&2
    test "$SPARK_JARS_SHA256" = b00f43655f7b31b6e7a103d3476a805747ef30fa33402a07be254e0220a4ba18
    test "$JDK_BUILD" = 17.0.21.1
    sh build.sh >&2
    cat dfm-build/a/dfm.jar"""
    record=here/(key+'.json')
    record.write_text(json.dumps(intent,indent=2))
    print(key,flush=True)
    try:
        r=cmd('run','--rm','--pull=never','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges',
              '--user=185:185','--cpus=2','--memory=1024m','--memory-swap=1024m','--pids-limit=128',
              '--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=128m,mode=1777','--name=dfm-build-'+key,
              '--label=dfm.build='+key,'--entrypoint=/usr/bin/timeout','-i',image,'150','sh','-c',script,input=buf.getvalue(),timeout=170)
        print(r.stderr.decode()[-1500:])
        assert r.returncode==0 and time.time()<intent['deadline'] and r.stdout.startswith(b'PK')
        sha=hashlib.sha256(r.stdout).hexdigest()
        assert sha.encode() in r.stderr
        (here/'dfm.jar').write_bytes(r.stdout)
        intent.update(jar=sha,build=r.stderr.decode(),reproducible=True)
    finally:
        stop(key)
        intent.update(cleanup=True)
        record.write_text(json.dumps(intent,indent=2))
