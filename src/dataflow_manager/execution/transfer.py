"""Framed staging protocol. Consumers must finish verification before publication."""
from hashlib import sha256
import struct
from .domain import ExecutionError, digest


def checked(ok):
    if not ok:
        raise ExecutionError('conversion_error')


def encode(row,schema,limit):
    checked(len(row)==len(schema))
    data=bytearray((len(schema)+7)//8)
    for i,(value,(name,nullable)) in enumerate(zip(row,schema)):
        if value is None:
            checked(nullable is True)
            data[i//8]|=1<<(i%8)
        elif name in ('integer','bigint'):
            width=4 if name=='integer' else 8
            bound=1<<(width*8-1)
            checked(type(value) is int and -bound<=value<bound)
            data.extend(value.to_bytes(width,'big',signed=True))
        elif name=='boolean':
            checked(type(value) is bool)
            data.append(int(value))
        else:
            checked(name=='text' and type(value) is str and len(value)<=limit and '\0' not in value)
            raw=value.encode('utf8')
            data.extend(struct.pack('>I',len(raw)))
            data.extend(raw)
        checked(len(data)<=limit)
    return bytes(data)


def decode(data,schema):
    offset=(len(schema)+7)//8
    checked(offset<=len(data))
    def take(size):
        nonlocal offset
        checked(0<=size<=len(data)-offset)
        offset+=size
        return data[offset-size:offset]
    row=[]
    for i,(name,nullable) in enumerate(schema):
        if data[i//8] & (1<<(i%8)):
            checked(nullable is True)
            row.append(None)
        elif name in ('integer','bigint'):
            row.append(int.from_bytes(take(4 if name=='integer' else 8),'big',signed=True))
        elif name=='boolean':
            raw=take(1)[0]
            checked(raw in (0,1))
            row.append(bool(raw))
        else:
            checked(name=='text')
            raw=take(int.from_bytes(take(4),'big'))
            checked(b'\x00' not in raw)
            row.append(raw.decode('utf8'))
    checked(offset==len(data))
    return tuple(row)


def blocks(rows,schema,limits):
    buf=bytearray()
    count=0
    for row in rows:
        record=encode(row,schema,limits.row_bytes)
        n=len(record)+4
        checked(n<=limits.batch_bytes)
        if count and (count>=limits.batch_rows or len(buf)+n>limits.batch_bytes):
            yield bytes(buf),count
            buf.clear()
            count=0
        buf.extend(struct.pack('>I',len(record)))
        buf.extend(record)
        count+=1
    if count:
        yield bytes(buf),count


def verify(stream,manifest,operation,fingerprint,schema,limits,stage):
    """Only writes to an unpublished, run-scoped staging sink."""
    checked(type(manifest) is dict and set(manifest)=={'operation','fingerprint','schema','rows','bytes','blocks'})
    checked(type(manifest['blocks']) is list and all(type(manifest[k]) is int and 0<=manifest[k]<2**63 for k in ('rows','bytes')))
    checked(manifest['operation']==operation and manifest['fingerprint']==fingerprint
            and manifest['schema']==digest(schema) and len(manifest['blocks'])<=4096)
    total=rows=0
    for i,desc in enumerate(manifest['blocks']):
        checked(type(desc) is dict and set(desc)=={'number','size','rows','sha256'}
                and type(desc['number']) is int and type(desc['rows']) is int and 0<desc['rows']<=limits.batch_rows)
        size=desc['size']
        checked(desc['number']==i and type(size) is int and 0<size<=limits.batch_bytes)
        total+=size
        checked(total<=limits.disk_mb*1024**2)
        data=stream.read(size)
        checked(len(data)==size and sha256(data).hexdigest()==desc['sha256'])
        pos=count=0
        while pos<size:
            checked(pos+4<=size and count<limits.batch_rows)
            n=int.from_bytes(data[pos:pos+4],'big')
            pos+=4
            checked(0<n<=limits.row_bytes and pos+n<=size)
            stage(decode(data[pos:pos+n],schema))
            pos+=n
            count+=1
        checked(count==desc['rows'])
        rows+=count
    checked(not stream.read(1) and rows==manifest['rows'] and total==manifest['bytes'])
    return rows
