"""Vertica native type mapping; integer spellings are all signed 64-bit aliases."""
import re
from .datasets import DataType as T,TypeKind as K


def map_vertica_type(native,nullable=True,*,precision=None,scale=None,length=None,**_):
    text=str(native);value=' '.join(text.lower().split())
    def number(x,default=None):
        try:return int(x)
        except (ValueError,TypeError):return default
    args=re.search(r'\((\d+)(?:\s*,\s*(-?\d+))?\)',value)
    name=re.sub(r'\([^)]*\)','',value).strip()
    if name in {'tinyint','smallint','integer','int','int8','bigint'}:return T(K.INT,text,nullable=nullable,bits=64)
    if name in {'boolean','bool'}:return T(K.BOOLEAN,text,nullable=nullable)
    if name in {'numeric','decimal','number'}:
        p=number(precision,number(args[1] if args else None,38));s=number(scale,number(args[2] if args and args[2] else None,0))
        if p is None or s is None or not 1<=p<=1024 or not 0<=s<=p:return T(K.UNSUPPORTED,text,nullable=nullable)
        return T(K.DECIMAL,text,nullable=nullable,precision=p,scale=s)
    if name in {'float','float8','double','double precision','real','float4'}:return T(K.FLOAT,text,nullable=nullable,bits=64)
    if name in {'varchar','char','character','character varying','long varchar','binary','varbinary','long varbinary'}:
        n=number(length,number(args[1] if args else None))
        if n is not None and n<=0:n=None
        return T(K.BINARY if 'binary' in name else K.STRING,text,nullable=nullable,length=n)
    if name=='date':return T(K.DATE,text,nullable=nullable)
    if name in {'timestamp','timestamp without time zone','timestamptz','timestamp with time zone','time','time without time zone'}:
        p=number(precision,number(args[1] if args else None,6))
        if p is None or not 0<=p<=6:return T(K.UNSUPPORTED,text,nullable=nullable)
        return T(K.TIME if name.startswith('time') and not name.startswith('timestamp') else K.TIMESTAMPTZ if name in {'timestamptz','timestamp with time zone'} else K.TIMESTAMP,
            text,nullable=nullable,precision=p,unit='s' if p==0 else 'ms' if p<=3 else 'us',timezone='UTC' if name in {'timestamptz','timestamp with time zone'} else None)
    if name=='uuid':return T(K.UUID,text,nullable=nullable)
    # INTERVAL, TIMETZ, GEOMETRY/GEOGRAPHY, ARRAY/ROW/MAP need an independently
    # verified read/write profile; a familiar spelling is not equivalence.
    return T(K.UNSUPPORTED,text,nullable=nullable)
