"""Private single-tenant spool. SQLite owns chunks, seals and atomic quota accounting."""
import hashlib
import json
import re
import sqlite3
import time

def require(condition):
    if not condition:
        raise ValueError('invalid_transfer')


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class Spool:
    """One budget across operations, both directions, reservations and retries."""
    def __init__(self,registry,capacity,*,scratch=None):
        require(type(capacity) is int and 0<capacity<=2048*1024**2)
        self.registry=registry
        self.db=registry.db
        self.scratch=scratch
        # The durable DB keeps seals and publication rights, never the transient data blocks.
        if scratch is not None:
            import os
            require(scratch.resolve()==scratch and scratch.is_dir() and
                    scratch.stat().st_uid==os.getuid() and not scratch.stat().st_mode & 0o077)
            path=scratch/'blocks.sqlite'
            require(not path.is_symlink() and (not path.exists() or
                    (path.is_file() and path.stat().st_nlink==1 and path.stat().st_uid==os.getuid())))
            self.db.execute('ATTACH DATABASE ? AS staging',(str(path),))
            self.db.execute('PRAGMA staging.secure_delete=ON')
        self.blocks='staging.chunks' if scratch is not None else 'main.chunks'
        self.db.execute('CREATE TABLE IF NOT EXISTS '+self.blocks+'(op TEXT,slot TEXT,n INTEGER,data BLOB NOT NULL, PRIMARY KEY(op,slot,n))')
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS budget(id INTEGER PRIMARY KEY CHECK(id=1),capacity INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS streams(op TEXT,slot TEXT,manifest BLOB NOT NULL,
            reserved INTEGER NOT NULL, PRIMARY KEY(op,slot));
          CREATE TABLE IF NOT EXISTS cleaned(op TEXT PRIMARY KEY);
        ''')
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO budget VALUES(1,?)',(capacity,))
            require(self.db.execute('SELECT capacity FROM budget').fetchone()[0]==capacity)
        self.capacity=capacity

    def used(self):
        return self.db.execute('SELECT coalesce(sum(reserved),0) FROM streams').fetchone()[0]

    def _active(self,key,slot):
        require(re.fullmatch('in-(0|[1-9][0-9]?)|out|scratch',slot))
        job=self.registry.read(key)
        require(not self.registry.expired(key))
        require(job['state'] in (('RUNNING',) if slot=='out' else ('REGISTERED',)))
        require(not self.db.execute('SELECT 1 FROM cleaned WHERE op=?',(key,)).fetchone())
        return job

    def reserve(self,key,slot,manifest,limits):
        """Reserve all bytes before accepting any block. scratch includes spill and retries."""
        require(type(manifest) is dict)
        size=manifest.get('bytes')
        require(type(size) is int and 0<=size<=self.capacity)
        if slot=='scratch':
            require(set(manifest)=={'bytes'} and size>0)
        else:
            require(set(manifest)=={'operation','fingerprint','schema','rows','bytes','blocks'})
            require(manifest['operation']==key and re.fullmatch('[a-f0-9]{64}',manifest['schema']))
            require(type(manifest['blocks']) is list and len(manifest['blocks'])<=4096)
            total=rows=0
            for i,b in enumerate(manifest['blocks']):
                require(type(b) is dict and set(b)=={'number','size','rows','sha256'})
                require(all(type(b[k]) is int for k in ('number','size','rows')))
                require(b['number']==i and 0<b['size']<=limits['batch_bytes'] and 0<b['rows']<=limits['batch_rows'])
                require(re.fullmatch('[a-f0-9]{64}',b['sha256']))
                total+=b['size']
                rows+=b['rows']
            require(total==size and type(manifest['rows']) is int and rows==manifest['rows'])
        body=canonical(manifest)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            job=self._active(key,slot)
            if slot!='scratch':
                require(job['digest']==manifest['fingerprint'])
            found=self.db.execute('SELECT manifest FROM streams WHERE op=? AND slot=?',(key,slot)).fetchone()
            if found:
                require(found[0]==body)
                return
            own=self.db.execute('SELECT coalesce(sum(reserved),0) FROM streams WHERE op=?',(key,)).fetchone()[0]
            if self.used()+size>self.capacity or own+size>limits['disk_mb']*1048576:
                raise OverflowError('quota')
            self.db.execute('INSERT INTO streams VALUES(?,?,?,?)',(key,slot,body,size))

    def manifest(self,key,slot):
        row=self.db.execute('SELECT manifest FROM streams WHERE op=? AND slot=?',(key,slot)).fetchone()
        require(row is not None)
        return json.loads(row[0])

    def put(self,key,slot,n,data):
        require(type(n) is int and n>=0 and type(data) is bytes and slot!='scratch')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self._active(key,slot)
            blocks=self.manifest(key,slot)['blocks']
            require(n<len(blocks) and len(data)==blocks[n]['size'])
            require(hashlib.sha256(data).hexdigest()==blocks[n]['sha256'])
            count=self.db.execute('SELECT count(*) FROM '+self.blocks+' WHERE op=? AND slot=?',(key,slot)).fetchone()[0]
            if n<count:
                require(self.get(key,slot,n)==data)
                return
            require(n==count)
            self.db.execute('INSERT INTO '+self.blocks+' VALUES(?,?,?,?)',(key,slot,n,data))

    def get(self,key,slot,n):
        row=self.db.execute('SELECT data FROM '+self.blocks+' WHERE op=? AND slot=? AND n=?',(key,slot,n)).fetchone()
        require(row is not None)
        return row[0]

    def complete(self,key,slot):
        manifest=self.manifest(key,slot)
        for i,b in enumerate(manifest['blocks']):
            data=self.get(key,slot,i)
            require(len(data)==b['size'] and hashlib.sha256(data).hexdigest()==b['sha256'])
        return manifest

    def clean(self,key):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            require(self.registry.read(key)['state'] in ('CANCELLED','SUCCEEDED','FAILED'))
            self.db.execute('DELETE FROM '+self.blocks+' WHERE op=?',(key,))
            self.db.execute('DELETE FROM streams WHERE op=?',(key,))
            self.db.execute('INSERT OR IGNORE INTO cleaned VALUES(?)',(key,))
            require(not self.db.execute('SELECT 1 FROM '+self.blocks+' WHERE op=?',(key,)).fetchone())


class Jobs:
    """Protocol engine. No process launcher or externally selectable executor."""
    def __init__(self,spool,compile_plan,identity):
        self.store=spool
        self.registry=spool.registry
        self.compile_plan=compile_plan
        self.identity=identity
        self.db=spool.db
        self.cached=None
        self.db.execute('CREATE TABLE IF NOT EXISTS seals(op TEXT PRIMARY KEY, digest TEXT NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS plans(op TEXT PRIMARY KEY, body BLOB NOT NULL, intent TEXT)')

    def peer(self):
        registry=self.registry.peer()
        try:
            return Jobs(Spool(registry,self.store.capacity,scratch=self.store.scratch),self.compile_plan,self.identity)
        except BaseException:
            registry.db.close()
            raise

    def register(self,key,plan,expected):
        require(type(plan) is dict and set(plan)=={'protocol','engine','steps','limits','binding_digest'})
        require(type(plan['protocol']) is int and plan['protocol']==1 and canonical(plan['engine'])==canonical(self.identity))
        require(re.fullmatch('[a-f0-9]{64}',plan['binding_digest']))
        limits=plan['limits']
        bounds={'batch_rows':10000,'batch_bytes':8388608,'row_bytes':262144,'threads':2,
                'deadline_seconds':3600,'disk_mb':10240,'memory_mb':1024,'rss_mb':2048}
        require(set(limits)==set(bounds) and all(type(limits[k]) is int and 0<limits[k]<=v for k,v in bounds.items()))
        require(limits['threads']==2 and limits['row_bytes']<=limits['batch_bytes']
                and limits['memory_mb']<limits['rss_mb'])
        require(fingerprint(plan)==expected)
        self.compile_plan(plan['steps'])
        row=self.registry.register(key,expected,limits['deadline_seconds'])
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO plans VALUES(?,?,NULL)',(key,canonical(plan)))
            require(self.db.execute('SELECT body FROM plans WHERE op=?',(key,)).fetchone()[0]==canonical(plan))
        return row

    def plan(self,key):
        row=self.db.execute('SELECT body FROM plans WHERE op=?',(key,)).fetchone()
        require(row is not None)
        plan=json.loads(row[0])
        require(fingerprint(plan)==self.registry.read(key)['digest'])
        return plan

    def reserve(self,key,slot,manifest):
        plan=self.plan(key)
        if slot!='scratch':
            if slot=='out':
                step=plan['steps'][-1]
            else:
                require(re.fullmatch('in-(0|[1-9][0-9]?)',slot))
                i=int(slot[3:])
                require(i<len(plan['steps']) and plan['steps'][i]['op']=='Source')
                step=plan['steps'][i]
            require(manifest['schema']==fingerprint(step['schema']))
        self.store.reserve(key,slot,manifest,plan['limits'])

    def submit(self,key,expected,intent):
        """Durable acceptance only. Never invoke a second application on retry."""
        row=self.registry.read(key)
        require(row['digest']==expected)
        plan=self.plan(key)
        prior=self.db.execute('SELECT intent FROM plans WHERE op=?',(key,)).fetchone()[0]
        if prior is not None:
            require(prior==intent)
        if row['state']!='REGISTERED':
            require(prior is not None)
            return row
        inputs=[self.store.complete(key,'in-'+str(i)) for i,s in enumerate(plan['steps']) if s['op']=='Source']
        scratch=self.store.manifest(key,'scratch')
        require(intent==fingerprint([expected,inputs,scratch]))
        with self.db:
            self.db.execute('UPDATE plans SET intent=? WHERE op=? AND intent IS NULL',(intent,key))
            require(self.db.execute('SELECT intent FROM plans WHERE op=?',(key,)).fetchone()[0]==intent)
        return self.registry.advance(key,row['revision'],'ACCEPTED')

    def status(self,key):
        return self.registry.status(key)

    def finish(self,key,revision):
        manifest=self.store.complete(key,'out')
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO seals VALUES(?,?)',(key,fingerprint(manifest)))
            self.check_seal(key,fingerprint(manifest))
        return self.registry.advance(key,revision,'SUCCEEDED')

    def check_seal(self,key,seal):
        require(not self.db.execute('SELECT 1 FROM stopped WHERE op=?',(key,)).fetchone())
        stored=self.db.execute('SELECT digest FROM seals WHERE op=?',(key,)).fetchone()
        require(stored and stored[0]==seal)

    def result(self,key,expected):
        row=self.status(key)
        require(row['digest']==expected and row['state']=='SUCCEEDED' and not self.registry.expired(key))
        require(not self.db.execute('SELECT 1 FROM deliveries WHERE op=?',(key,)).fetchone())
        manifest=self.store.manifest(key,'out')
        seal=fingerprint(manifest)
        self.check_seal(key,seal)
        self.cached=(key,seal,tuple((b['size'],b['sha256']) for b in manifest['blocks']))
        return manifest

    def block(self,key,expected,n):
        if not self.cached or self.cached[0]!=key:
            self.result(key,expected)
        _,seal,parts=self.cached
        row=self.status(key)
        require(row['digest']==expected and row['state']=='SUCCEEDED' and not self.registry.expired(key))
        require(not self.db.execute('SELECT 1 FROM deliveries WHERE op=?',(key,)).fetchone())
        self.check_seal(key,seal)
        require(type(n) is int and 0<=n<len(parts))
        data=self.store.get(key,'out',n)
        require((len(data),hashlib.sha256(data).hexdigest())==parts[n])
        return data

    def claim_delivery(self,key,expected,manifest_digest):
        """One irrevocable delivery claim. An interrupted writer needs reconciliation."""
        manifest=self.result(key,expected)
        require(fingerprint(manifest)==manifest_digest)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self.check_seal(key,manifest_digest)
            require(not self.registry.expired(key))
            require(not self.db.execute('SELECT 1 FROM cleaned WHERE op=?',(key,)).fetchone())
            changed=self.db.execute('INSERT OR IGNORE INTO deliveries VALUES(?,?,?)',
                                    (key,manifest_digest,int(time.time())))
            require(changed.rowcount==1)

    def cancel(self,key):
        return self.registry.cancel(key)


def receipts(raw,expected_partitions,quota,*,successful=None):
    """Read the fixed Application.java completion records, including empty partitions."""
    import struct
    require(type(raw) is bytes and 4<=len(raw)<=4+4096*(56+24))
    require(1<=expected_partitions<=4096 and struct.unpack_from('>i',raw)[0]==expected_partitions)
    pos=4
    attempts=set()
    result=[]
    for part in range(expected_partitions):
        attempt=None
        count=rows=0
        while True:
            require(pos+24<=len(raw))
            p,n,a,size,num=struct.unpack_from('>iiqii',raw,pos)
            pos+=24
            require(p==part and a>=0 and (attempt is None or a==attempt))
            attempt=a
            if n==-1:
                require(size==count and num==rows and a not in attempts)
                attempts.add(a)
                break
            require(n==count and 0<size<=8388608 and 0<num<=10000 and pos+32<=len(raw))
            quota-=size
            require(quota>=0 and len(result)<4096)
            result.append((f'{part}-{n}-{a}',dict(number=len(result),size=size,rows=num,sha256=raw[pos:pos+32].hex())))
            count+=1
            rows+=num
            pos+=32
    require(pos==len(raw))
    require(successful is None or attempts==successful)
    return result
