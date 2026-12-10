"""Loss-aware native types shared by the distinct MySQL and MariaDB adapters."""
import re
from .datasets import DataType as T, TypeKind as K


def map_mysql_type(native, nullable=True, *, precision=None, scale=None, length=None,
                   datetime_precision=None, **catalog):
    if not isinstance(native,str) or not native:
        return T(K.UNSUPPORTED,str(native) or 'unknown',nullable=nullable)
    text=native.lower().strip();base=text.split('(',1)[0].split()[0]
    args=re.search(r'\((\d+)(?:\s*,\s*(\d+))?\)',text)
    unsigned='unsigned' in text
    widths={'tinyint':8,'smallint':16,'mediumint':32,'int':32,'integer':32,'bigint':64,'year':16}
    if base in widths:return T(K.UINT if unsigned else K.INT,native,nullable=nullable,bits=widths[base])
    if base in {'decimal','numeric','dec','fixed'}:
        p=precision if precision is not None else int(args[1]) if args else 10
        s=scale if scale is not None else int(args[2] or 0) if args else 0
        return T(K.DECIMAL,native,nullable=nullable,precision=int(p),scale=int(s))
    if base in {'float','double','real'}:return T(K.FLOAT,native,nullable=nullable,bits=32 if base=='float' else 64)
    if base in {'char','varchar','tinytext','text','mediumtext','longtext','enum'}:
        size=length if length is not None else int(args[1]) if args and base in {'char','varchar'} else None
        return T(K.STRING,native,nullable=nullable,length=int(size) if size else None)
    if base in {'binary','varbinary','tinyblob','blob','mediumblob','longblob','bit'}:
        size=length if length is not None else int(args[1]) if args and base in {'binary','varbinary'} else None
        if base=='bit':size=(int(args[1]) if args else 1)+7;size//=8
        return T(K.BINARY,native,nullable=nullable,length=int(size) if size else None)
    if base=='date':return T(K.DATE,native,nullable=nullable)
    if base in {'datetime','timestamp'}:
        p=int(datetime_precision if datetime_precision is not None else args[1] if args else 0)
        if not 0<=p<=6:return T(K.UNSUPPORTED,native,nullable=nullable)
        return T(K.TIMESTAMPTZ if base=='timestamp' else K.TIMESTAMP,native,nullable=nullable,
                 precision=p,unit='us' if p else 's',timezone='UTC' if base=='timestamp' else None)
    if base=='json':return T(K.JSON,native,nullable=nullable)
    # TIME is a signed duration up to 838 hours, not a time of day. SET, spatial,
    # UUID/INET/vendor extension semantics need their own tested conversion.
    return T(K.UNSUPPORTED,native,nullable=nullable)
