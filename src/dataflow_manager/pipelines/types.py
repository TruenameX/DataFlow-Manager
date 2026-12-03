"""Conservative PostgreSQL structural type compatibility, not a CAST oracle."""
from dataclasses import dataclass
from datetime import date,datetime,time
from decimal import Decimal,InvalidOperation
import math
import re

ALIASES={'int2':'smallint','int':'integer','int4':'integer','int8':'bigint','float4':'real','float8':'double precision','bool':'boolean','decimal':'numeric','varchar':'character varying','char':'character','bpchar':'character','timestamptz':'timestamp with time zone','timestamp':'timestamp without time zone','timetz':'time with time zone','time':'time without time zone'}
INT_BITS={'smallint':16,'integer':32,'bigint':64}
NUMERIC={'smallint','integer','bigint','numeric','real','double precision'}
TEXT={'text','character varying','character'}
TEMPORAL={'date','timestamp without time zone','timestamp with time zone','time without time zone','time with time zone','interval'}


@dataclass(frozen=True)
class TypeSpec:
    original:str
    base:str
    length:int|None=None
    precision:int|None=None
    scale:int|None=None
    known:bool=False


def parse_type(value):
    if type(value) is not str:return TypeSpec('unknown','unknown')
    text=' '.join(value.strip().lower().split())
    match=re.fullmatch(r'([a-z ]+?)(?:\s*\(\s*(\d{1,4})(?:\s*,\s*(-?\d{1,4}))?\s*\))?(\s+(?:with|without) time zone)?',text)
    if not match:return TypeSpec(value,value)
    base=match[1];suffix=match[4] or ''
    if suffix:base=base+suffix
    base=ALIASES.get(base,base)
    p=int(match[2]) if match[2] else None;s=int(match[3]) if match[3] else (0 if p is not None else None)
    if base in TEXT:
        valid=(match[3] is None and (p is None or base!='text' and 1<=p<=10485760))
        return TypeSpec(value,base,length=1 if base=='character' and p is None else p,known=valid)
    if base=='numeric':return TypeSpec(value,base,precision=p,scale=s,known=(p is None or 1<=p<=1000 and -1000<=s<=1000))
    if base in TEMPORAL:return TypeSpec(value,base,precision=p,known=(p is None or base not in ('date','interval') and 0<=p<=6) and match[3] is None)
    return TypeSpec(value,base,known=p is None and base in NUMERIC|{'boolean','uuid','json','jsonb','bytea'})


def compatibility(source,target,*,source_nullable=False,target_nullable=True):
    a=parse_type(source);b=parse_type(target);risks=[]
    builtins=NUMERIC|TEXT|TEMPORAL|{'boolean','uuid','json','jsonb','bytea'}
    if (a.base in builtins and not a.known) or (b.base in builtins and not b.known):return {'compatibility':'impossible','checks':['TYPE_INVALID']}
    if source_nullable and not target_nullable:risks.append('NULL_CHECK')
    if a.base==b.base:
        if not a.known:risks.append('CUSTOM_TYPE_IDENTITY')
        elif a.base in TEXT:
            if b.length is not None and (a.length is None or a.length>b.length):risks.append('STRING_LENGTH')
        elif a.base=='numeric' and b.precision is not None:
            if a.precision is None or a.scale is None or b.scale is None or (a.precision-a.scale>b.precision-b.scale) or a.scale>b.scale:risks.append('NUMERIC_PRECISION_SCALE')
        elif a.base in TEMPORAL and b.precision is not None and (a.precision is None or a.precision>b.precision):risks.append('TEMPORAL_PRECISION')
    elif a.base in INT_BITS and b.base in INT_BITS:
        if INT_BITS[a.base]>INT_BITS[b.base]:risks.append('INTEGER_OVERFLOW')
    elif a.base in INT_BITS and b.base=='numeric':
        if b.precision is not None:
            digits={'smallint':5,'integer':10,'bigint':19}[a.base]
            if b.scale is None or b.precision-b.scale<digits:risks.append('NUMERIC_PRECISION_SCALE')
    elif a.base in NUMERIC and b.base in NUMERIC:
        if not (a.base=='real' and b.base=='double precision') and not (a.base in INT_BITS and b.base=='double precision' and INT_BITS[a.base]<=32) and not (a.base=='smallint' and b.base=='real'):risks.append('NUMERIC_PRECISION_OVERFLOW')
    elif a.base in TEXT and b.base in TEXT:
        if a.base=='character' and b.base!='character':risks.append('TRAILING_SPACE_SEMANTICS')
        if b.length is not None and (a.length is None or a.length>b.length):risks.append('STRING_LENGTH')
    elif b.base in TEXT and a.base in NUMERIC|{'boolean','uuid'}:
        if b.length is not None:risks.append('STRING_LENGTH')
    elif a.base=='date' and b.base=='timestamp without time zone':pass
    elif a.base in TEMPORAL and b.base in TEMPORAL:risks.append('TEMPORAL_TIMEZONE_OR_PRECISION')
    elif a.base in TEXT and b.base in NUMERIC|TEMPORAL|{'boolean','uuid','json','jsonb'}:risks.append('VALUE_PARSE_CHECK')
    elif a.base=='json' and b.base=='jsonb':risks.append('JSON_REPRESENTATION')
    elif a.base=='jsonb' and b.base=='json':pass
    else:return {'compatibility':'impossible','checks':['TYPE_INCOMPATIBLE']}
    return {'compatibility':'risk' if risks else 'guaranteed','checks':risks}


def common_type(values):
    if not values:return None
    unique=list(dict.fromkeys(values))
    if len(unique)==1:return unique[0]
    specs=[parse_type(v) for v in unique];bases={t.base for t in specs}
    if bases<=set(INT_BITS):return max(bases,key=lambda t:INT_BITS[t])
    if bases<=NUMERIC:
        if 'double precision' in bases or 'real' in bases:return 'double precision'
        return 'numeric'
    if bases<=TEXT:return 'text'
    if bases<={'date','timestamp without time zone'}:return 'timestamp without time zone'
    return None


def literal_type(data_type,value):
    t=parse_type(data_type)
    if not t.known:return False
    if value is None:return True
    if t.base=='boolean':return type(value) is bool
    if t.base in INT_BITS:
        return type(value) is int and -(2**(INT_BITS[t.base]-1))<=value<2**(INT_BITS[t.base]-1)
    if t.base in NUMERIC:
        if type(value) not in (int,float,str) or type(value) is bool:return False
        try:
            if len(str(value))>256:return False
            number=Decimal(str(value))
            if not number.is_finite() or abs(number.adjusted())>1000:return False
            if t.base in ('real','double precision'):return math.isfinite(float(number))
            if t.precision is not None:
                tup=number.as_tuple();scale=max(-tup.exponent,0);integers=max(len(tup.digits)+tup.exponent,0)
                if scale>(t.scale or 0) or integers>t.precision-(t.scale or 0):return False
            return True
        except (InvalidOperation,ValueError,OverflowError):return False
    if t.base in TEXT:return type(value) is str and (t.length is None or len(value)<=t.length)
    if t.base in TEMPORAL:
        if type(value) is not str:return False
        try:
            if t.base=='date':date.fromisoformat(value)
            elif t.base.startswith('timestamp'):
                parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
                if ('with time zone' in t.base)!=(parsed.tzinfo is not None):return False
            elif t.base.startswith('time'):
                parsed=time.fromisoformat(value.replace('Z','+00:00'))
                if ('with time zone' in t.base)!=(parsed.tzinfo is not None):return False
            elif not re.fullmatch(r'[-+]?\d{1,9} (?:days?|hours?|minutes?|seconds?)',value):return False
            return True
        except ValueError:return False
    if t.base=='uuid':
        from uuid import UUID
        try:return type(value) is str and str(UUID(value))==value
        except ValueError:return False
    if t.base in ('json','jsonb'):
        import json
        try:json.loads(value);return type(value) is str
        except (ValueError,TypeError):return False
    if t.base=='bytea':return type(value) is str and bool(re.fullmatch(r'\\x[0-9a-fA-F]*',value))
    return False
