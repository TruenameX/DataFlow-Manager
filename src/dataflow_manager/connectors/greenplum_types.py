"""Greenplum native type identity; unknown types never become text."""
from dataclasses import replace
from .datasets import DataType,TypeKind as K
from .type_mapping import postgres_type


def map_greenplum_type(native,nullable=True,*,_depth=0,**_):
    if type(native) is not str or not native or len(native)>4096 or _depth>16:
        return DataType(K.UNSUPPORTED,str(native)[:4096] or 'unknown',nullable=nullable)
    if native.endswith('[]'):
        child=map_greenplum_type(native[:-2],_depth=_depth+1)
        return DataType(K.ARRAY,native,nullable=nullable,children=(('item',child),))
    return postgres_type(native,nullable=nullable)
