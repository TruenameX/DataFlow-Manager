"""Oracle native types: metadata exactness is broader than the local runtime."""
import re
from .datasets import DataType,TypeKind as K


def map_oracle_type(native,nullable=True,**parameters):
    text=str(native);kind=text.upper().strip();precision=parameters.get('precision',parameters.get('data_precision'))
    scale=parameters.get('scale',parameters.get('data_scale'));length=parameters.get('length',parameters.get('char_length',parameters.get('data_length')))
    def result(k,**kw):return DataType(k,text,nullable=nullable,**kw)
    if kind in {'NUMBER','DECIMAL','NUMERIC','INTEGER','INT','SMALLINT'} or kind.startswith(('NUMBER(','DECIMAL(','NUMERIC(')):
        match=re.fullmatch(r'(?:NUMBER|DECIMAL|NUMERIC)\((\d+)(?:,\s*(-?\d+))?\)',kind)
        if match:precision=int(match[1]);scale=int(match[2] or 0)
        if precision is None or scale is None:return result(K.UNSUPPORTED)
        return result(K.DECIMAL,precision=int(precision),scale=int(scale))
    # Oracle FLOAT is NUMBER with binary precision, not IEEE binary floating point.
    if kind=='FLOAT' or kind.startswith('FLOAT('):return result(K.UNSUPPORTED)
    if kind in {'BINARY_FLOAT','BINARY_DOUBLE'}:return result(K.FLOAT,bits=32 if kind=='BINARY_FLOAT' else 64)
    if kind in {'VARCHAR2','NVARCHAR2','CHAR','NCHAR','CLOB','NCLOB','LONG'}:
        return result(K.STRING,length=int(length) if length and kind not in {'CLOB','NCLOB','LONG'} else None)
    if kind in {'RAW','BLOB','LONG RAW'}:return result(K.BINARY,length=int(length) if length and kind=='RAW' else None)
    # Oracle DATE carries hours/minutes/seconds. Mapping it to date32 loses data.
    if kind=='DATE':return result(K.TIMESTAMP,unit='s',precision=0)
    if kind.startswith('TIMESTAMP'):
        match=re.match(r'TIMESTAMP(?:\((\d+)\))?',kind);p=int(match[1]) if match and match[1] else int(scale if scale is not None else 6)
        if not 0<=p<=9:return result(K.UNSUPPORTED)
        unit='s' if p==0 else 'ms' if p<=3 else 'us' if p<=6 else 'ns'
        if 'TIME ZONE' in kind:return result(K.TIMESTAMPTZ,unit=unit,precision=p,timezone='UTC')
        return result(K.TIMESTAMP,unit=unit,precision=p)
    if kind=='BOOLEAN':return result(K.BOOLEAN)
    if kind=='JSON':return result(K.JSON)
    return result(K.UNSUPPORTED)
