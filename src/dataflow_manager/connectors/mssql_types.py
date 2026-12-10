"""SQL Server native type mapping; ROWVERSION is binary, never temporal."""
import re
from .datasets import DataType as T, TypeKind as K


def map_mssql_type(native, nullable=True, *, precision=None, scale=None, length=None, **_):
    text=str(native);match=re.fullmatch(r'\s*([a-zA-Z0-9_]+)(?:\(([^)]*)\))?\s*',text)
    if not match:return T(K.UNSUPPORTED,text,nullable=nullable)
    name=match[1].lower();parts=[p.strip().lower() for p in (match[2] or '').split(',') if p.strip()]
    def integer(value,default):
        try:return int(value)
        except (ValueError,TypeError):return default
    if name in {'tinyint','smallint','int','bigint'}:
        return T(K.UINT if name=='tinyint' else K.INT,text,nullable=nullable,bits={'tinyint':8,'smallint':16,'int':32,'bigint':64}[name])
    if name=='bit':return T(K.BOOLEAN,text,nullable=nullable)
    if name in {'decimal','numeric','money','smallmoney'}:
        p={'money':19,'smallmoney':10}.get(name,integer(precision,integer(parts[0] if parts else None,18)))
        s=4 if name in {'money','smallmoney'} else integer(scale,integer(parts[1] if len(parts)>1 else None,0))
        if not 1<=p<=38 or not 0<=s<=p:return T(K.UNSUPPORTED,text,nullable=nullable)
        return T(K.DECIMAL,text,nullable=nullable,precision=p,scale=s)
    if name in {'float','real'}:
        p=integer(precision,integer(parts[0] if parts else None,53))
        return T(K.FLOAT,text,nullable=nullable,bits=32 if name=='real' or p<=24 else 64)
    if name in {'varchar','nvarchar','char','nchar','text','ntext','xml','binary','varbinary','image','timestamp','rowversion'}:
        n=8 if name in {'timestamp','rowversion'} else integer(length,integer(parts[0] if parts and parts[0]!='max' else None,None))
        if n is not None and n<=0:n=None
        return T(K.BINARY if name in {'binary','varbinary','image','timestamp','rowversion'} else K.STRING,text,nullable=nullable,length=n)
    if name=='date':return T(K.DATE,text,nullable=nullable)
    if name in {'time','datetime','smalldatetime','datetime2','datetimeoffset'}:
        p=3 if name=='datetime' else 0 if name=='smalldatetime' else integer(scale,integer(parts[0] if parts else None,7))
        if not 0<=p<=7:return T(K.UNSUPPORTED,text,nullable=nullable)
        return T(K.TIME if name=='time' else K.TIMESTAMPTZ if name=='datetimeoffset' else K.TIMESTAMP,text,
            nullable=nullable,precision=p,unit='s' if p==0 else 'ms' if p<=3 else 'us' if p<=6 else 'ns',
            timezone='offset' if name=='datetimeoffset' else None)
    if name=='uniqueidentifier':return T(K.UUID,text,nullable=nullable)
    return T(K.UNSUPPORTED,text,nullable=nullable)
