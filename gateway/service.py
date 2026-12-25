"""Private DFM gateway control plane. CPython 3.12 stdlib, no general submission API."""
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import sqlite3
import ssl
import time
import zipfile

OPERATIONS = ['Source','Select','Mapping','Filter','Cast','Join','Aggregate']
KEY = re.compile('[a-f0-9]{32}')
SHA = re.compile('[a-f0-9]{64}')


class Registry:
    """Single writer. Never infer successful termination from a missing process."""
    def __init__(self, directory, *, owner=None, initialize=False):
        root = Path(directory)
        if root.resolve()!=root or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:
            raise PermissionError
        path = root/'jobs.sqlite'
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink!=1 or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077)):
            raise PermissionError
        self.owner=owner
        if owner is not None:
            if not SHA.fullmatch(owner) or (initialize and path.exists()):
                raise ValueError('registry_identity')
            if not initialize and (not path.exists() or path.stat().st_size==0):
                raise ValueError('registry_missing')
        if not path.exists():
            os.close(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600))
        self.db = sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,check_same_thread=False,timeout=2,isolation_level='IMMEDIATE')
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA temp_store=MEMORY')
        self.db.execute('PRAGMA synchronous=FULL')
        if self.db.execute('PRAGMA journal_mode=DELETE').fetchone()[0]!='delete':
            self.db.close()
            raise ValueError('registry_journal')
        if owner is not None:
            try:
                if initialize:
                    with self.db:
                        self.db.execute('CREATE TABLE origin(id INTEGER PRIMARY KEY CHECK(id=1),owner TEXT NOT NULL)')
                        self.db.execute('INSERT INTO origin VALUES(1,?)',(owner,))
                else:
                    tables={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    required=set('origin jobs stopped deliveries telemetry launches fenced plans seals streams cleaned budget'.split())
                    if (not required<=tables or self.db.execute('PRAGMA integrity_check').fetchone()[0]!='ok'
                        or self.db.execute('SELECT count(*) FROM origin WHERE id=1 AND owner=?',(owner,)).fetchone()[0]!=1):
                        raise ValueError('registry_identity')
            except BaseException:
                self.db.close()
                raise
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.execute('''CREATE TABLE IF NOT EXISTS jobs(
            operation TEXT PRIMARY KEY, digest TEXT NOT NULL, state TEXT NOT NULL,
            job_id TEXT UNIQUE NOT NULL, application_id TEXT UNIQUE, deadline INTEGER NOT NULL,
            revision INTEGER NOT NULL, updated INTEGER NOT NULL, ttl INTEGER NOT NULL)''')
        self.db.execute('CREATE TABLE IF NOT EXISTS stopped(op TEXT PRIMARY KEY)')
        self.db.execute('CREATE TABLE IF NOT EXISTS deliveries(op TEXT PRIMARY KEY, digest TEXT, claimed INTEGER)')
        self.db.execute('CREATE TABLE IF NOT EXISTS telemetry(op TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS launches(op TEXT PRIMARY KEY, digest TEXT, registered INTEGER)')
        self.db.execute('CREATE TABLE IF NOT EXISTS fenced(op TEXT PRIMARY KEY, digest TEXT NOT NULL)')
        self.directory=root
        self.timers = {}

    def peer(self):
        """Independent supervisor connection in the same live Gateway generation."""
        other=Registry(self.directory,owner=self.owner)
        other.timers=self.timers
        return other

    def claim_launch(self,key,digest):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row=self.read(key)
            if row['state']!='ACCEPTED' or row['digest']!=digest or self.expired(key):
                raise ValueError('not_admitted')
            # One physical slot group. A lost Driver is not a released allocation.
            if self.db.execute('''SELECT 1 FROM launches l LEFT JOIN fenced f
                    ON f.op=l.op AND f.digest=l.digest WHERE f.op IS NULL LIMIT 1''').fetchone():
                raise ValueError('recovery_required')
            inserted=self.db.execute('INSERT OR IGNORE INTO launches VALUES(?,?,?)',(key,digest,int(time.time())))
            if not inserted.rowcount:
                raise ValueError('recovery_required')


    def report(self,key,values):
        allowed={'input_rows','output_rows','input_bytes','output_bytes','stages','tasks','executors','spill',
                 'shuffle_read','shuffle_write','elapsed_ms','memory_spill'}
        clean={}
        for name,value in values.items():
            if name in allowed and type(value) is int and 0<=value<2**63:
                clean[name]=value
            elif name in ('spark_job_id','task_id','stage_id','executor_id') and re.fullmatch('[0-9]{1,19}',str(value)):
                clean[name]=str(value)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row=self.read(key)
            if row['state'] not in ('RUNNING','SUCCEEDED') or values['application_id']!=row['application_id']:
                raise ValueError
            previous=self.db.execute('SELECT payload FROM telemetry WHERE op=?',(key,)).fetchone()
            if previous and json.loads(previous[0])==clean:
                return
            self.db.execute('INSERT OR REPLACE INTO telemetry VALUES(?,?)',(key,json.dumps(clean)))
            self.db.execute('UPDATE jobs SET revision=revision+1,updated=? WHERE operation=?',(int(time.time()),key))


    def close_missing(self,key,digest):
        # Serialize with register. A delayed register must never revive this ID.
        if not KEY.fullmatch(key) or not SHA.fullmatch(digest):
            raise ValueError
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            now=int(time.time())
            created=self.db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?, 'CANCELLED',?,NULL,?,1,?,0)",
                                    (key,digest,'dfm-'+key,now,now))
            if created.rowcount:
                self.db.execute('INSERT INTO fenced VALUES(?,?)',(key,digest))
            if self.read(key)['digest']!=digest:
                raise ValueError
        return self.status(key)

    def register(self, key, fingerprint, ttl):
        if not KEY.fullmatch(key) or not SHA.fullmatch(fingerprint) or type(ttl)!=int or not 1<=ttl<=3600:
            raise ValueError
        now = int(time.time())
        with self.db:
            row = self.db.execute('INSERT OR IGNORE INTO jobs VALUES(?,?,?,?,NULL,?,0,?,?)',
                (key,fingerprint,'REGISTERED','dfm-'+key,now+ttl,now,ttl))
            if row.rowcount:
                self.timers[key] = time.monotonic()+ttl
            result = self.read(key)
            if result['digest']!=fingerprint or result['ttl']!=ttl:
                raise ValueError
            return result

    def read(self,key):
        row = self.db.execute('SELECT * FROM jobs WHERE operation=?',(key,)).fetchone()
        if row is None:
            raise KeyError
        return dict(row,delivery_cancelled=bool(self.db.execute('SELECT 1 FROM stopped WHERE op=?',(key,)).fetchone()))

    def advance(self,key,revision,state,application=None):
        edges = {'REGISTERED':{'ACCEPTED','CANCELLED'},
                 'ACCEPTED':{'RUNNING','UNKNOWN','CANCEL_REQUESTED'},
                 'RUNNING':{'FAILED','SUCCEEDED','UNKNOWN','CANCEL_REQUESTED'},
                 'UNKNOWN':{'CANCEL_REQUESTED','FAILED'},
                 'CANCEL_REQUESTED':{'CANCELLED','UNKNOWN','FAILED'}}
        with self.db:
            row = self.read(key)
            if type(revision) is not int or state not in edges.get(row['state'],set()) or revision!=row['revision']:
                raise ValueError
            if state in ('ACCEPTED','RUNNING','SUCCEEDED') and self.expired(key):
                raise TimeoutError
            if state=='RUNNING':
                if not re.fullmatch('app-[0-9-]{1,80}',application or ''):
                    raise ValueError
            elif application is not None:
                raise ValueError
            changed = self.db.execute('''UPDATE jobs SET state=?,application_id=coalesce(?,application_id),
                revision=revision+1,updated=? WHERE operation=? AND revision=?''',
                (state,application,int(time.time()),key,revision))
            if not changed.rowcount:
                raise ValueError
        return self.read(key)

    def expired(self,key):
        return time.time()>=self.read(key)['deadline'] or time.monotonic()>=self.timers.get(key,0)

    def status(self,key):
        row=self.read(key)
        if row['state'] in ('ACCEPTED','RUNNING') and key not in self.timers and time.time()<row['deadline']:
            return self.advance(key,row['revision'],'UNKNOWN')
        if row['state'] in ('REGISTERED','ACCEPTED','RUNNING') and self.expired(key):
            row=self.cancel(key)
        return row

    def cancel(self,key):
        row = self.read(key)
        if row['state']=='SUCCEEDED':
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                if self.db.execute('SELECT 1 FROM deliveries WHERE op=?',(key,)).fetchone():
                    raise ValueError
                self.db.execute('INSERT OR IGNORE INTO stopped VALUES(?)',(key,))
            return dict(row,delivery_cancelled=True)
        if row['state'] in ('ACCEPTED','RUNNING','UNKNOWN','REGISTERED'):
            state = 'CANCELLED' if row['state']=='REGISTERED' else 'CANCEL_REQUESTED'
            return self.advance(key,row['revision'],state)
        return row


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,status,data):
        body = json.dumps(data,separators=(',',':')).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def transfer(self,match):
        # The installed control plane never has a compute implementation.
        jobs=getattr(self.server,'contract_transport',None)
        if jobs is None:
            return self.reply(403,{})
        key,verb=match.groups()
        lengths=self.headers.get_all('Content-Length',[])
        if len(lengths)!=1 or not re.fullmatch('[0-9]{1,8}',lengths[0]):
            return self.reply(400,{})
        maximum=8388608 if verb=='put' else 1048576
        size=int(lengths[0])
        if size>maximum:
            return self.reply(413,{})
        try:
            raw=self.rfile.read(size)
            if len(raw)!=size:
                raise ValueError
            if verb=='put':
                slot=self.headers['X-Slot']
                if not re.fullmatch('in-[0-9]{1,2}',slot):
                    raise ValueError
                jobs.store.put(key,slot,int(self.headers['X-Number']),raw)
                value=True
            else:
                body=json.loads(raw)
                if verb=='register':
                    value=jobs.register(key,body['plan'],body['digest'])
                elif verb=='reserve':
                    if body['slot']=='out':
                        raise ValueError
                    jobs.reserve(key,body['slot'],body['manifest'])
                    value=True
                elif verb=='submit':
                    value=jobs.submit(key,body['digest'],body['intent'])
                elif verb=='result':
                    value=jobs.result(key,body['digest'])
                elif verb=='claim':
                    jobs.claim_delivery(key,body['digest'],body['seal'])
                    value=True
                elif verb=='block':
                    data=jobs.block(key,body['digest'],body['number'])
                    self.send_response(200)
                    self.send_header('Content-Length',str(len(data)))
                    self.send_header('X-Operation',key)
                    self.end_headers()
                    return self.wfile.write(data)
                else:
                    raise ValueError
            return self.reply(200,dict(identity=self.server.identity,value=value))
        except (ValueError,TypeError,KeyError,IndexError,OverflowError,TimeoutError,sqlite3.Error,RecursionError):
            return self.reply(409,{})

    def dispatch(self):
        self.close_connection = True
        server = self.server
        pin = hashlib.sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(server.client_pin,pin):
            return self.reply(403,{})
        if self.headers.get_all('Transfer-Encoding'):
            return self.reply(400,{})
        transfer=re.fullmatch('/v1/jobs/([a-f0-9]{32})/(register|reserve|put|submit|result|claim|block)',self.path)
        if transfer and self.command=='POST':
            return self.transfer(transfer)
        if self.headers.get_all('Content-Length',[]) not in ([],['0']):
            return self.reply(400,{})
        if self.path=='/v1/capabilities' and self.command=='GET':
            return self.reply(200,dict(identity=server.identity,operations=OPERATIONS,submission=False,engineering=getattr(server,"engineering",None)))
        match = re.fullmatch('/v1/jobs/([a-f0-9]{32})(/cancel|/close-missing/[a-f0-9]{64})?',self.path)
        if not match or (self.command=='POST')!=bool(match[2]):
            return self.reply(403,{})
        try:
            op = server.registry.cancel if match[2] else server.registry.status
            if match[2] and match[2].startswith('/close-missing/'):
                row=server.registry.close_missing(match[1],match[2].split('/')[-1])
            else:
                row = op(match[1])
            public = {k:row[k] for k in ('operation','state','job_id','application_id','revision','updated','digest')}
            stats=server.registry.db.execute('SELECT payload FROM telemetry WHERE op=?',(match[1],)).fetchone()
            if stats:
                metrics=json.loads(stats[0])
                if 'job_id' in metrics:
                    metrics['spark_job_id']=metrics.pop('job_id')
                public.update(metrics)
            public['cleanup']='CONFIRMED' if server.registry.db.execute(
                'SELECT 1 FROM fenced WHERE op=? AND digest=?',(match[1],row['digest'])).fetchone() else 'PENDING'
            public['delivery_cancelled']=bool(server.registry.db.execute('SELECT 1 FROM stopped WHERE op=?',(match[1],)).fetchone())
            return self.reply(200,dict(identity=server.identity,**public))
        except KeyError:
            return self.reply(404,{})
        except (ValueError,sqlite3.Error):
            return self.reply(409,{})

    do_GET = do_POST = dispatch


class Server(HTTPServer):
    def get_request(self):
        raw,addr = super().get_request()
        raw.settimeout(4)
        try:
            return self.context.wrap_socket(raw,server_side=True),addr
        except BaseException:
            raw.close()
            raise

    def handle_error(self,*args):
        pass


def service(address,identity,registry,cert,key,ca,client_pin,artifact):
    ip = ipaddress.IPv4Address(address[0])
    if not (ip.is_loopback or any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))):
        raise ValueError
    if not SHA.fullmatch(client_pin) or address[1] not in (8443,0):
        raise ValueError
    if set(identity)!={'cluster','protocol','spark','gateway','artifact','revision','endpoint'} or (
            identity['protocol']!=1 or identity['spark']!='4.3.0' or identity['gateway']!='0.5.7-dev.0'):
        raise ValueError
    if (type(identity['protocol']) is not int or type(identity['revision']) is not int or
            not 0<identity['revision']<2**31 or not re.fullmatch('[a-z][a-z0-9_-]{0,47}',identity['cluster'])
            or identity['endpoint']!=f'https://{ip}:8443'):
        raise ValueError
    for name in (key,cert,ca,artifact):
        path=Path(name)
        st=path.lstat()
        if (path.resolve()!=path or not stat.S_ISREG(st.st_mode) or st.st_nlink!=1
                or st.st_uid not in (0,os.getuid()) or st.st_mode & (0o077 if name==key else 0o022)):
            raise PermissionError
    with Path(artifact).open('rb') as f:
        if os.fstat(f.fileno()).st_size>8*1024**2 or hashlib.file_digest(f,'sha256').hexdigest()!=identity['artifact']:
            raise ValueError
        with zipfile.ZipFile(f) as jar:
            names=jar.namelist()
            if len(names)!=len(set(names)) or not {'dfm/Application.class','dfm/Transform.class'}<=set(names):
                raise ValueError
            if any(name not in ('META-INF/','META-INF/MANIFEST.MF') and not re.fullmatch(r'dfm/(Application|Transform)(\$[a-zA-Z0-9_]+)?\.class',name) for name in names):
                raise ValueError
            info=jar.getinfo('META-INF/MANIFEST.MF')
            if info.file_size>2048:
                raise ValueError
            fields=jar.read(info).decode('ascii').splitlines()
            for field in ('Main-Class: dfm.Application','Implementation-Version: 0.5.7-dev.0','DFM-Protocol: 1','Spark-Version: 4.3.0'):
                if [line for line in fields if line.lower().startswith(field.split(':')[0].lower()+':')]!=[field]:
                    raise ValueError
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(cert,key,password=b'')
    ctx.load_verify_locations(cafile=str(ca))
    server = Server(address,Handler)
    server.context,server.registry,server.client_pin,server.identity = ctx,registry,client_pin,identity
    return server


if __name__=='__main__':
    import sys
    import tomllib
    os.umask(0o077)
    config = tomllib.loads(Path(sys.argv[1]).read_text())
    with service((config.pop('bind'),8443),registry=Registry(config.pop('directory')),**config) as server:
        server.serve_forever()
