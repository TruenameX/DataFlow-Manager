"""Teradata catalog/native types, retaining unsupported native semantics.

This mapping is structural; native execution is NOT VERIFIED until a genuine
Teradata server passes the connector contract suite. No string fallback exists.
"""
import re
from .datasets import DataType as T,TypeKind as K

CATALOG_TYPES={'I1':'BYTEINT','I2':'SMALLINT','I':'INTEGER','I8':'BIGINT','D':'DECIMAL','N':'NUMBER',
    'F':'FLOAT','CF':'CHAR','CV':'VARCHAR','BF':'BYTE','BV':'VARBYTE','BO':'BLOB','CO':'CLOB',
    'DA':'DATE','AT':'TIME','TZ':'TIME WITH TIME ZONE','TS':'TIMESTAMP','SZ':'TIMESTAMP WITH TIME ZONE','JN':'JSON'}


def map_teradata_type(native,nullable=True,*,precision=None,scale=None,length=None,
                       datetime_precision=None,**catalog):
    if type(native) is not str or not native.strip():return T(K.UNSUPPORTED,str(native) or 'unknown',nullable=nullable)
    original=native;text=CATALOG_TYPES.get(native.strip().upper(),native.strip().upper())
    args=re.search(r'\((\d+)(?:\s*,\s*(-?\d+))?\)',text)
    base=text.split('(',1)[0].strip()
    integer={'BYTEINT':8,'SMALLINT':16,'INTEGER':32,'INT':32,'BIGINT':64}
    if base in integer:return T(K.INT,original,nullable=nullable,bits=integer[base])
    if base in {'DECIMAL','NUMERIC','NUMBER'}:
        p=precision if precision is not None else int(args[1]) if args else None
        s=scale if scale is not None else int(args[2] or 0) if args else None
        # Unconstrained NUMBER has variable scale and is never guessed as float.
        if type(p) is not int or type(s) is not int or not 1<=p<=38 or not 0<=s<=p:
            return T(K.UNSUPPORTED,original,nullable=nullable)
        return T(K.DECIMAL,original,nullable=nullable,precision=p,scale=s)
    if base in {'FLOAT','REAL','DOUBLE PRECISION'}:return T(K.FLOAT,original,nullable=nullable,bits=64)
    if base in {'CHAR','CHARACTER','VARCHAR','CHARACTER VARYING','CLOB'}:
        n=length if length is not None else int(args[1]) if args else None
        return T(K.STRING,original,nullable=nullable,length=n if type(n) is int and n>0 else None)
    if base in {'BYTE','VARBYTE','BLOB'}:
        n=length if length is not None else int(args[1]) if args else None
        return T(K.BINARY,original,nullable=nullable,length=n if type(n) is int and n>0 else None)
    if text=='DATE':return T(K.DATE,original,nullable=nullable)
    if text.startswith(('TIME','TIMESTAMP')):
        p=datetime_precision if datetime_precision is not None else int(args[1]) if args else 6
        if type(p) is not int or not 0<=p<=6:return T(K.UNSUPPORTED,original,nullable=nullable)
        zone='WITH TIME ZONE' in text
        kind=(K.TIMESTAMPTZ if zone else K.TIMESTAMP) if text.startswith('TIMESTAMP') else K.TIME
        return T(kind,original,nullable=nullable,precision=p,unit='us' if p else 's',timezone='UTC' if zone else None)
    if text=='JSON':return T(K.JSON,original,nullable=nullable)
    # INTERVAL, PERIOD, ARRAY, UDT, XML and analytical extensions have no tested
    # universal runtime representation. Preserve the native descriptor explicitly.
    return T(K.UNSUPPORTED,original,nullable=nullable)
