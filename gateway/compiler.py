"""Re-validate a projected plan independently before encoding positional JVM instructions."""
from io import BytesIO
import struct

OPS=('Source','Select','Mapping','Filter','Cast','Join','Aggregate')
TYPES=('integer','bigint','boolean','text')
PRED=('and','is_null','is_not_null','=','!=','<','<=','>','>=')


def validate(value):
    if not value:
        raise ValueError('unsupported_plan')


def instructions(steps):
    validate(type(steps) is list and 2<=len(steps)<=63)
    buf=BytesIO()
    def number(n):
        validate(type(n) is int and -1<=n<=128)
        buf.write(struct.pack('>i',n))
    def indices(seq,columns,star=False):
        validate(type(seq) is list and len(seq)<=128)
        number(len(seq))
        for i in seq:
            validate(type(i) is int and (-1 if star else 0)<=i<len(columns))
            number(i)
    def predicate(expr,columns,depth):
        validate(type(expr) is list and depth<=16 and 2<=len(expr)<=3)
        op=expr[0]
        number(PRED.index(op))
        if op=='and':
            validate(len(expr)==3)
            for part in expr[1:]:
                predicate(part,columns,depth+1)
        else:
            i=expr[1]
            validate(type(i) is int and 0<=i<len(columns))
            number(i)
            if op in ('is_null','is_not_null'):
                validate(len(expr)==2)
            else:
                validate(len(expr)==3 and type(expr[2]) is int and columns[i][0] in TYPES[:2])
                bound=2**(31 if columns[i][0]=='integer' else 63)
                validate(-bound<=expr[2]<bound)
                buf.write(struct.pack('>q',expr[2]))
    inputs=0
    used=set()
    number(len(steps))
    for k,node in enumerate(steps):
        validate(set(node)=={'op','parents','args','schema'})
        op,parents,args,schema=(node[n] for n in ('op','parents','args','schema'))
        number(OPS.index(op))
        validate((op=='Mapping')==(k==len(steps)-1))
        validate(type(parents) is list and len(parents)==(0 if op=='Source' else 2 if op=='Join' else 1))
        validate(len(set(parents))==len(parents))
        for i in parents:
            validate(type(i) is int and 0<=i<k)
            number(i)
            used.add(i)
        validate(type(schema) is list and 1<=len(schema)<=128 and type(args) is list)
        number(len(schema))
        for col in schema:
            validate(type(col) is list and len(col)==2 and type(col[1]) is bool)
            number(TYPES.index(col[0]))
            number(int(col[1]))
        left=steps[parents[0]]['schema'] if parents else []
        if op=='Source':
            inputs+=1
            validate(not args)
        elif op in ('Select','Mapping'):
            indices(args,left)
            validate(len(schema)==len(args))
            for col,i in zip(schema,args):
                validate(col[0]==left[i][0] and (col[1] or not left[i][1]))
        elif op=='Filter':
            validate(schema==left)
            predicate(args,left,0)
        elif op=='Cast':
            indices(args,left)
            validate(len(set(args))==len(args) and all(left[i][0]=='integer' for i in args))
            validate(schema==[['bigint',a[1]] if i in args else a for i,a in enumerate(left)])
        elif op=='Join':
            right=steps[parents[1]]['schema']
            validate(len(args)==2 and schema==left+right)
            for i,cols in zip(args,(left,right)):
                validate(type(i) is int and 0<=i<len(cols))
                number(i)
            validate(left[args[0]][0]==right[args[1]][0] in TYPES[:2])
        else:
            validate(len(args)==2 and args[0] and args[1])
            indices(args[0],left)
            indices(args[1],left,True)
            validate(all(left[i][0] in TYPES[:2] for i in args[0]))
            validate(schema==[left[i] for i in args[0]]+[['bigint',False]]*len(args[1]))
    validate(inputs in (1,2) and used==set(range(len(steps)-1)) and buf.tell()<=65536)
    return buf.getvalue()


def input_index(steps,blocks,*,stage_bytes,batch_bytes,batch_rows,row_bytes):
    """Only block descriptors, no file names. Caller owns the private mount."""
    import re
    instructions(steps)
    sources={i:step for i,step in enumerate(steps) if step['op']=='Source'}
    validate(type(blocks) is dict and all(type(k) is int for k in blocks) and set(blocks)==set(sources))
    validate(all(type(x) is int for x in (stage_bytes,batch_bytes,batch_rows,row_bytes)))
    validate(0<stage_bytes<=512*1024**2 and 0<batch_bytes<=8388608 and 0<batch_rows<=10000 and 0<row_bytes<=262144)
    remaining=stage_bytes
    out=BytesIO()
    out.write(struct.pack('>IIIII',stage_bytes,batch_bytes,batch_rows,row_bytes,len(sources)))
    for i,step in sources.items():
        out.write(struct.pack('>II',i,len(step['schema'])))
        for kind,nullable in step['schema']:
            out.write(struct.pack('>BB',TYPES.index(kind),nullable))
        validate(type(blocks[i]) is list and len(blocks[i])<=4096)
        out.write(struct.pack('>I',len(blocks[i])))
        for n,b in enumerate(blocks[i]):
            validate(set(b)=={'number','size','rows','sha256'} and type(b['number']) is int and b['number']==n)
            validate(type(b['size']) is int and 0<b['size']<=min(remaining,batch_bytes))
            validate(type(b['rows']) is int and 0<b['rows']<=batch_rows)
            remaining-=b['size']
            validate(re.fullmatch('[a-f0-9]{64}',b['sha256']))
            out.write(struct.pack('>II',b['size'],b['rows'])+bytes.fromhex(b['sha256']))
    return out.getvalue()
