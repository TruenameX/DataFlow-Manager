"""Native type preservation with bounded parsers. Unknown types fail closed."""
from dataclasses import replace
import re
from .datasets import DataType, TypeKind as K


def postgres_type(native: str, *, nullable=True) -> DataType:
    # Legacy parser stays the compatibility contract for saved v04/v05 plans.
    from dataflow_manager.pipelines.types import parse_type
    t = parse_type(native)
    kwargs = {"native": native, "nullable": nullable}
    if not t.known: return DataType(K.UNSUPPORTED, **kwargs)
    if t.base in {"smallint", "integer", "bigint"}:
        return DataType(K.INT, bits={"smallint":16,"integer":32,"bigint":64}[t.base], **kwargs)
    if t.base == "numeric" and t.precision is not None:
        return DataType(K.DECIMAL, precision=t.precision, scale=t.scale, **kwargs)
    if t.base in {"real", "double precision"}:
        return DataType(K.FLOAT, bits=32 if t.base == "real" else 64, **kwargs)
    if t.base in {"text", "character varying", "character"}:
        return DataType(K.STRING, length=t.length, **kwargs)
    simple = {"boolean":K.BOOLEAN,"date":K.DATE,"uuid":K.UUID,"json":K.JSON,"jsonb":K.JSON,"bytea":K.BINARY}
    if t.base in simple: return DataType(simple[t.base], **kwargs)
    if t.base in {"timestamp without time zone", "timestamp with time zone", "time without time zone"}:
        kind = K.TIME if t.base.startswith("time ") else (K.TIMESTAMPTZ if t.base == "timestamp with time zone" else K.TIMESTAMP)
        return DataType(kind, precision=t.precision if t.precision is not None else 6, timezone="UTC" if kind is K.TIMESTAMPTZ else None, unit="us", **kwargs)
    return DataType(K.UNSUPPORTED, **kwargs)


def arrow_data_type(t,*,nullable=True,_depth=0):
    import pyarrow as pa
    native=str(t)
    if _depth>16:return DataType(K.UNSUPPORTED,native,nullable=nullable)
    kw={'native':native,'nullable':nullable}
    if pa.types.is_boolean(t):return DataType(K.BOOLEAN,**kw)
    if pa.types.is_integer(t):return DataType(K.INT if pa.types.is_signed_integer(t) else K.UINT,bits=t.bit_width,**kw)
    if pa.types.is_floating(t):return DataType(K.FLOAT,bits=t.bit_width,**kw)
    if pa.types.is_decimal(t):return DataType(K.DECIMAL,precision=t.precision,scale=t.scale,**kw)
    if pa.types.is_string(t) or pa.types.is_large_string(t):return DataType(K.STRING,**kw)
    if pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_fixed_size_binary(t):
        return DataType(K.BINARY,length=t.byte_width if pa.types.is_fixed_size_binary(t) else None,**kw)
    if pa.types.is_date(t):return DataType(K.DATE,**kw)
    if pa.types.is_time(t):return DataType(K.TIME,unit=t.unit,precision={'s':0,'ms':3,'us':6,'ns':9}[t.unit],**kw)
    if pa.types.is_timestamp(t):return DataType(K.TIMESTAMPTZ if t.tz else K.TIMESTAMP,timezone=t.tz,unit=t.unit,precision={'s':0,'ms':3,'us':6,'ns':9}[t.unit],**kw)
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return DataType(K.ARRAY,children=((t.value_field.name,arrow_data_type(t.value_type,nullable=t.value_field.nullable,_depth=_depth+1)),),**kw)
    if pa.types.is_map(t) and pa.types.is_string(t.key_type) and not t.keys_sorted:
        key=arrow_data_type(t.key_type,nullable=False,_depth=_depth+1)
        item=arrow_data_type(t.item_type,nullable=t.item_field.nullable,_depth=_depth+1)
        return DataType(K.MAP,children=(("key",key),("value",item)),**kw)
    if pa.types.is_struct(t):
        return DataType(K.STRUCT,children=tuple((f.name,arrow_data_type(f.type,nullable=f.nullable,_depth=_depth+1)) for f in t),**kw)
    if t==pa.uuid():return DataType(K.UUID,**kw)
    if t==pa.json_():return DataType(K.JSON,**kw)
    return DataType(K.UNSUPPORTED,**kw)


def _arguments(text):
    parts=[];start=0;depth=0;quoted=False;escaped=False
    for i,c in enumerate(text):
        if escaped: escaped=False;continue
        if c == "\\" and quoted: escaped=True;continue
        if c == "'": quoted=not quoted
        if quoted: continue
        if c == "(": depth+=1
        elif c == ")": depth-=1
        elif c == "," and depth == 0: parts.append(text[start:i].strip());start=i+1
        if depth<0: raise ValueError("invalid native type")
    if quoted or depth: raise ValueError("invalid native type")
    return parts+[text[start:].strip()]


def clickhouse_type(native: str, *, _depth=0) -> DataType:
    if type(native) is not str or len(native)>4096 or _depth>16:
        raise ValueError("invalid native type")
    kwargs={"native":native,"nullable":False}
    match=re.fullmatch(r"(Nullable|LowCardinality|Array)\((.+)\)",native)
    if match:
        child=clickhouse_type(match[2],_depth=_depth+1)
        if match[1]=="Array": return DataType(K.ARRAY,children=(("item",child),),**kwargs)
        return replace(child,native=native,nullable=match[1]=="Nullable" or child.nullable)
    match=re.fullmatch(r"(U?Int)(8|16|32|64|128|256)",native)
    if match:return DataType(K.UINT if match[1]=="UInt" else K.INT,bits=int(match[2]),**kwargs)
    match=re.fullmatch(r"Float(32|64)",native)
    if match:return DataType(K.FLOAT,bits=int(match[1]),**kwargs)
    match=re.fullmatch(r"Decimal\((\d{1,2}),\s*(\d{1,2})\)",native)
    if match:
        p,s=map(int,match.groups())
        if not 0<=s<=p<=76:raise ValueError("invalid native type")
        return DataType(K.DECIMAL,precision=p,scale=s,**kwargs)
    match=re.fullmatch(r"Decimal(32|64|128|256)\((\d{1,2})\)",native)
    if match:
        p={32:9,64:18,128:38,256:76}[int(match[1])];s=int(match[2])
        if s>p:raise ValueError("invalid native type")
        return DataType(K.DECIMAL,precision=p,scale=s,**kwargs)
    match=re.fullmatch(r"FixedString\((\d{1,7})\)",native)
    if match:return DataType(K.BINARY,length=int(match[1]),**kwargs)
    if native in {"String","Bool","Date","Date32","UUID","JSON"}:
        return DataType({"String":K.BINARY,"Bool":K.BOOLEAN,"Date":K.DATE,"Date32":K.DATE,"UUID":K.UUID,"JSON":K.JSON}[native],**kwargs)
    match=re.fullmatch(r"DateTime(?:64\((\d)(?:,\s*'([^']+)')?\)|\('([^']+)'\))?",native)
    if match:
        precision=int(match[1] or 0);zone=match[2] or match[3]
        # Native DateTime is epoch-based; server timezone must be supplied by metadata.
        return DataType(K.TIMESTAMPTZ,precision=precision,timezone=zone,unit="s" if precision==0 else "ms" if precision<=3 else "us" if precision<=6 else "ns",**kwargs)
    if native.startswith("Tuple(") and native.endswith(")"):
        fields=[]
        for i,arg in enumerate(_arguments(native[6:-1])):
            named=re.fullmatch(r"([a-zA-Z_][a-zA-Z0-9_]*)\s+(.+)",arg)
            name,t=(named[1],named[2]) if named else (str(i),arg)
            fields.append((name,clickhouse_type(t,_depth=_depth+1)))
        return DataType(K.STRUCT,children=tuple(fields),**kwargs)
    return DataType(K.UNSUPPORTED,**kwargs)
