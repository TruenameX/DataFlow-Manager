"""Restricted Avro OCF. No external schemas, recursion or ambiguous unions."""
from io import BytesIO
import json
import re
from .sdk import ConnectorError


def _unsupported():
    raise ConnectorError("unsupported_operation")


def native(schema):
    import pyarrow as pa
    primitives = {
        pa.bool_(): "boolean", pa.int32(): "int", pa.int64(): "long",
        pa.float32(): "float", pa.float64(): "double", pa.string(): "string",
        pa.binary(): "bytes", pa.date32(): {"type": "int", "logicalType": "date"},
        pa.time32("ms"): {"type": "int", "logicalType": "time-millis"},
        pa.time64("us"): {"type": "long", "logicalType": "time-micros"},
    }
    index = 0

    def convert(field):
        t = field.type
        if t in primitives:
            result = primitives[t]
        elif pa.types.is_decimal128(t) and 0 <= t.scale <= t.precision:
            result = {"type": "bytes", "logicalType": "decimal",
                      "precision": t.precision, "scale": t.scale}
        elif pa.types.is_timestamp(t) and t.unit in ("ms", "us") and t.tz in (None, "UTC"):
            prefix = "" if t.tz else "local-"
            result = {"type": "long", "logicalType": prefix + "timestamp-" +
                      ("millis" if t.unit == "ms" else "micros")}
        elif pa.types.is_list(t):
            result = {"type": "array", "items": convert(t.value_field)}
        elif pa.types.is_struct(t):
            result = record(t)
        else:
            _unsupported()
        return ["null", result] if field.nullable else result

    def record(fields):
        nonlocal index
        index += 1
        name = f"Record{index}"
        if any(not re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*", f.name) for f in fields):
            _unsupported()
        return {"name": name, "type": "record",
                "fields": [{"name": f.name, "type": convert(f)} for f in fields]}

    return record(schema)


def arrow(record):
    import pyarrow as pa
    types = {"int": pa.int32(), "long": pa.int64(), "string": pa.string(),
             "bytes": pa.binary(), "boolean": pa.bool_(), "float": pa.float32(),
             "double": pa.float64()}
    logical = {("int", "date"): pa.date32(), ("int", "time-millis"): pa.time32("ms"),
               ("long", "time-micros"): pa.time64("us")}
    for prefix, tz in (("local-", None), ("", "UTC")):
        for suffix, unit in (("micros", "us"), ("millis", "ms")):
            logical["long", prefix + "timestamp-" + suffix] = pa.timestamp(unit, tz=tz)

    def field(name, t, depth):
        if depth > 12:
            raise ConnectorError("resource_limit")
        nullable = isinstance(t, list)
        if nullable:
            if len(t) != 2 or t.count("null") != 1:
                _unsupported()
            t = next(item for item in t if item != "null")
        if isinstance(t, str):
            dtype = types.get(t)
        elif "logicalType" in t:
            if t["logicalType"] == "decimal" and t["type"] == "bytes":
                dtype = pa.decimal128(t["precision"], t.get("scale", 0))
            else:
                dtype = logical.get((t["type"], t["logicalType"]))
        elif t["type"] == "record":
            dtype = pa.struct([field(f["name"], f["type"], depth + 1) for f in t["fields"]])
        elif t["type"] == "array":
            dtype = pa.list_(field("item", t["items"], depth + 1))
        else:
            dtype = types.get(t["type"])
        if dtype is None:
            _unsupported()
        return pa.field(name, dtype, nullable=nullable)

    if record["type"] != "record":
        _unsupported()
    return pa.schema([field(f["name"], f["type"], 0) for f in record["fields"]])


def _long(source):
    value = 0
    for shift in range(0, 64, 7):
        b = source.read(1)[0]
        value |= (b & 127) << shift
        if not b & 128:
            return (value >> 1) ^ -(value & 1)
    raise ConnectorError("conversion_error")


def _bytes(source, limit):
    length = _long(source)
    if not 0 <= length <= limit:
        raise ConnectorError("resource_limit")
    result = source.read(length)
    if len(result) != length:
        raise ConnectorError("conversion_error")
    return result


def _skip(source, t):
    """Bound lengths, union tags and array counts before the native decoder."""
    if isinstance(t, list):
        tag = _long(source)
        if tag not in (0, 1):
            raise ConnectorError("conversion_error")
        return _skip(source, t[tag])
    kind = t if isinstance(t, str) else t["type"]
    if kind == "record":
        for f in t["fields"]:
            _skip(source, f["type"])
    elif kind == "array":
        count = 0
        while n := _long(source):
            if n < 0:
                _unsupported()
            count += n
            if count > 4096:
                raise ConnectorError("resource_limit")
            for _ in range(n):
                _skip(source, t["items"])
    elif kind in ("bytes", "string"):
        _bytes(source, 262144)
    elif kind in ("int", "long"):
        value = _long(source)
        bits = 31 if kind == "int" else 63
        if not -(1 << bits) <= value < (1 << bits):
            raise ConnectorError("conversion_error")
    elif kind == "boolean":
        if source.read(1) not in (b"\0", b"\1"):
            raise ConnectorError("conversion_error")
    elif kind != "null":
        source.seek({"float": 4, "double": 8}[kind], 1)


def inspect(source, *, verify=False):
    from .formats import strict_json
    if source.read(4) != b"Obj\x01":
        raise ConnectorError("conversion_error")
    meta = {}
    while n := _long(source):
        if not 1 <= n <= 16 - len(meta):
            raise ConnectorError("resource_limit")
        for _ in range(n):
            key = _bytes(source, 128)
            if key in meta:
                raise ConnectorError("conversion_error")
            meta[key] = _bytes(source, 65536)
    if meta.get(b"avro.codec", b"null") != b"null":
        _unsupported()
    record = strict_json(meta[b"avro.schema"])
    schema = arrow(record)
    sync = source.read(16)
    if len(sync) != 16:
        raise ConnectorError("conversion_error")
    rows = 0
    while verify and source.read(1):
        source.seek(-1, 1)
        n = _long(source)
        rows += n
        if n < 1 or rows > 1000000:
            raise ConnectorError("resource_limit")
        data = _bytes(source, 8388608)
        block = BytesIO(data)
        for _ in range(n):
            start = block.tell()
            _skip(block, record)
            if block.tell() - start > 262144:
                raise ConnectorError("resource_limit")
        if block.tell() != len(data) or source.read(16) != sync:
            raise ConnectorError("conversion_error")
    source.seek(0)
    return schema
