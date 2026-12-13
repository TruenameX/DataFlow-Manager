"""StarRocks native descriptors; analytical aggregates never masquerade as strings."""
import re
from .datasets import DataType as T,TypeKind as K


def _parts(text):
    result=[];start=depth=0
    for i,c in enumerate(text):
        if c in '<(':depth+=1
        elif c in '>)':depth-=1
        elif c==',' and depth==0:result.append(text[start:i].strip());start=i+1
    result.append(text[start:].strip());return result


def map_starrocks_type(native,nullable=True,*,precision=None,scale=None,length=None,datetime_precision=None,depth=0,**catalog):
    if type(native) is not str or len(native)>8192 or depth>16:return T(K.UNSUPPORTED,str(native)[:8192] or 'unknown',nullable=nullable)
    text=native.strip().upper();base=text.split('(',1)[0].strip()
    integer={'TINYINT':8,'SMALLINT':16,'INT':32,'INTEGER':32,'BIGINT':64,'LARGEINT':128}
    if base in integer:return T(K.INT,native,nullable=nullable,bits=integer[base])
    if base in {'BOOLEAN','BOOL'}:return T(K.BOOLEAN,native,nullable=nullable)
    if base.startswith(('DECIMAL','NUMERIC')):
        m=re.fullmatch(r'(?:DECIMAL(?:32|64|128|256)?|NUMERIC)\((\d+),\s*(\d+)\)',text)
        p=precision if precision is not None else int(m[1]) if m else None
        s=scale if scale is not None else int(m[2]) if m else None
        if type(p) is not int or type(s) is not int or not 1<=p<=76 or not 0<=s<=p:return T(K.UNSUPPORTED,native,nullable=nullable)
        return T(K.DECIMAL,native,nullable=nullable,precision=p,scale=s)
    if base in {'FLOAT','DOUBLE'}:return T(K.FLOAT,native,nullable=nullable,bits=32 if base=='FLOAT' else 64)
    if base in {'CHAR','VARCHAR','STRING'}:
        m=re.search(r'\((\d+)\)',text);n=length if length is not None else int(m[1]) if m else None
        return T(K.STRING,native,nullable=nullable,length=n if type(n) is int and n>0 else None)
    if text=='DATE':return T(K.DATE,native,nullable=nullable)
    if text.startswith('DATETIME'):
        m=re.fullmatch(r'DATETIME(?:\((\d)\))?',text)
        if not m or int(m[1] or 0)>6:return T(K.UNSUPPORTED,native,nullable=nullable)
        p=int(datetime_precision if datetime_precision is not None else m[1] if m[1] is not None else 6)
        if not 0<=p<=6:return T(K.UNSUPPORTED,native,nullable=nullable)
        return T(K.TIMESTAMP,native,nullable=nullable,precision=p,unit='us' if p else 's')
    if text=='JSON':return T(K.JSON,native,nullable=nullable)
    if text.startswith('ARRAY<') and text.endswith('>'):
        return T(K.ARRAY,native,nullable=nullable,children=(('item',map_starrocks_type(native[6:-1],depth=depth+1)),))
    if text.startswith('STRUCT<') and text.endswith('>'):
        children=[]
        for p in _parts(native[7:-1]):
            if ':' not in p:return T(K.UNSUPPORTED,native,nullable=nullable)
            n,v=p.split(':',1);n=n.strip(' `')
            if not n or n in {x[0] for x in children}:return T(K.UNSUPPORTED,native,nullable=nullable)
            children.append((n,map_starrocks_type(v,depth=depth+1)))
        return T(K.STRUCT,native,nullable=nullable,children=tuple(children))
    # MAP, BITMAP, HLL, PERCENTILE and vendor-specific analytical state need a
    # distinct tested representation; native remains available in metadata.
    return T(K.UNSUPPORTED,native,nullable=nullable)
