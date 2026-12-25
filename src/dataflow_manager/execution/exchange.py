"""Private worker bridge. Export requires prior controller authorization."""
import hashlib
from uuid import UUID
from .domain import ExecutionError,digest
from .backends import distributed_plan
from .planner import physical_plan,table,_alias
from .transfer import blocks,verify,checked


def describe(rows,schema,limits,key,fp):
    parts=[]
    size=count=0
    for data,n in blocks(rows,schema,limits):
        size+=len(data)
        count+=n
        checked(len(parts)<4096 and size<=limits.disk_mb*1048576)
        parts.append(dict(number=len(parts),rows=n,size=len(data),sha256=hashlib.sha256(data).hexdigest()))
    return dict(blocks=parts,bytes=size,rows=count,operation=key,fingerprint=fp,schema=digest(schema))


class Reader:
    def __init__(self,get,count,check):
        self.get,self.count,self.check=get,count,check
        self.i=0

    def read(self,n):
        self.check()
        if self.i==self.count:
            return b''
        data=self.get(self.i)
        self.i+=1
        checked(len(data)==n)
        return data


class Exchange:
    def __init__(self,jobs,identity,authorize,record,wait):
        self.jobs,self.identity,self.authorize,self.record,self.wait=jobs,identity,authorize,record,wait
        self.receipt=None

    def preflight(self,spec,run_id):
        frozen=dict(id=spec['pipeline_version_id'],definition=spec['definition'],logical_plan=spec['logical_plan'])
        plan=spec['physical_plan']
        expected=distributed_plan(frozen,self.identity,plan['limits'])
        if expected!=spec['distributed'] or plan!=physical_plan(frozen['definition'],frozen['logical_plan'],
                                                               strategy='local',limits=plan['limits']):
            raise ExecutionError('source_changed')
        self.key=UUID(run_id).hex
        self.fp=expected['fingerprint']
        self.authorize(self.key,self.fp)

    def transform(self,db,control,spec,limits):
        from .runtime import _batch_cursor,_insert,ident,local_type
        plan=spec['physical_plan']
        steps=spec['distributed']['plan']['steps']
        key,fp=self.key,self.fp
        self.authorize(key,fp)
        control.check()
        self.record(key,fp,"INTENT")
        if self.jobs.register(key,spec['distributed']['plan'],fp)['state']!='REGISTERED':
            raise ExecutionError('recovery_required')
        inputs=[]
        try:
            for i,step in enumerate(steps):
                if step['op']!='Source':
                    continue
                name=table(plan['stages'][i]['id'])
                def rows():
                    cursor=db.cursor().execute('SELECT * FROM '+ident(name)+' ORDER BY rowid')
                    try:
                        for batch,_ in _batch_cursor(cursor,limits,control):
                            yield from batch
                    finally:
                        cursor.close()
                slot='in-'+str(i)
                manifest=describe(rows(),step['schema'],limits,key,fp)
                self.jobs.reserve(key,slot,manifest)
                inputs.append(manifest)
                for n,(data,_) in enumerate(blocks(rows(),step['schema'],limits)):
                    control.check()
                    self.jobs.store.put(key,slot,n,data)
            scratch={'bytes':min(limits.disk_mb,2048)*1024**2//2}
            self.jobs.reserve(key,'scratch',scratch)
            intent=digest([fp,inputs,scratch])
            self.authorize(key,fp)
            control.check()
            self.record(key,intent,'SUBMIT_INTENT')
            try:
                status=self.jobs.submit(key,fp,intent)
            except (TimeoutError,ConnectionError):
                status=self.jobs.status(key)
            if status['digest']!=fp or status['state'] not in ('ACCEPTED','RUNNING','SUCCEEDED'):
                raise ExecutionError('recovery_required')
            self.wait(key,control)
            result=self.jobs.result(key,fp)
            attrs=plan['schemas'][plan['targets'][0]['mapping_node']]
            name=table(plan['targets'][0]['mapping_node'])
            db.execute('CREATE TABLE '+ident(name)+' ('+','.join(
                ident(_alias(a['id']))+' '+local_type(a['data_type']) for a in attrs)+')')
            from .values import bounded
            buf=[]
            buffered=0
            def stage(row):
                nonlocal buffered
                control.check()
                size=bounded(row,limits)
                if buf and (len(buf)>=min(128,limits.batch_rows) or buffered+size>limits.batch_bytes):
                    _insert(db,name,attrs,buf)
                    buf.clear()
                    buffered=0
                buf.append(row)
                buffered+=size
            reader=Reader(lambda n:self.jobs.block(key,fp,n),len(result['blocks']),control.check)
            verify(reader,result,key,fp,steps[-1]['schema'],limits,stage)
            _insert(db,name,attrs,buf)
            self.receipt=digest(result)
            self.record(key,self.receipt,'VERIFIED')
        except Exception:
            try:
                self.jobs.cancel(key)
            except Exception:
                raise ExecutionError('recovery_required') from None
            raise

    def claim(self):
        checked(self.receipt is not None)
        self.authorize(self.key,self.fp)
        self.jobs.claim_delivery(self.key,self.fp,self.receipt)
        self.record(self.key,self.receipt,'DELIVERY_CLAIMED')
        self.receipt=None
