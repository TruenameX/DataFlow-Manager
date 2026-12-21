"""Registry for staged private files. Storage, publication and grants live outside parsers."""
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from io import BufferedRandom, BytesIO, FileIO
import json
from importlib.util import find_spec
import math
import os
import re
import struct
from time import monotonic
from types import MappingProxyType
from uuid import UUID

from .sdk import ConnectorError

MiB = 1 << 20
MAX_BATCH = 8 * MiB
MAX_RECORD = 256 << 10
SAMPLE_WARNING = "sampled_schema_may_not_describe_entire_dataset"


@dataclass(frozen=True)
class Format:
    max_bytes: int
    codecs: tuple[str, ...] = ()
    options: tuple[str, ...] = ()
    embedded: bool = False
    dependencies: tuple[str, ...] = ()


REGISTRY = MappingProxyType({
    "csv": Format(256 * MiB, options=("delimiter", "spreadsheet_safe")),
    "jsonl": Format(256 * MiB),
    "json": Format(4 * MiB),
    "parquet": Format(256 * MiB, ("snappy", "zstd", "none"), embedded=True),
    "orc": Format(16 * MiB, ("zstd", "snappy", "uncompressed"), embedded=True),
    "avro": Format(32 * MiB, ("null",), embedded=True, dependencies=("fastavro",)),
    "xlsx": Format(8 * MiB, options=("sheet", "header_row", "min_column", "max_column", "max_row"),
                   dependencies=("openpyxl", "defusedxml")),
})


def validate_options(format, options=None):
    if type(format) is not str or format not in REGISTRY:
        raise ConnectorError("unsupported_operation")
    spec = REGISTRY[format]
    if any(find_spec(name) is None for name in ("pyarrow", *spec.dependencies)):
        raise ConnectorError("driver_unavailable")
    options = {} if options is None else options
    allowed = set(spec.options) | ({"compression"} if spec.codecs else set())
    if type(options) is not dict or options.keys() - allowed:
        raise ConnectorError("invalid_configuration")
    for k, v in options.items():
        if k == "compression":
            valid = v in spec.codecs
        elif k == "delimiter":
            valid = v in (",", ";", "|", "\t")
        elif k == "spreadsheet_safe":
            valid = type(v) is bool
        elif k == "sheet":
            valid = type(v) is str and 1 <= len(v) <= 31 and not re.search(r'[\x00-\x1f\\/*?:\[\]]', v)
        else:
            valid = type(v) is int and 1 <= v <= (256 if k.endswith("column") else 10001)
        if not valid:
            raise ConnectorError("invalid_configuration")
    if (options.get("min_column", 1) > options.get("max_column", 256)
            or options.get("header_row", 1) > options.get("max_row", 10001)):
        raise ConnectorError("invalid_configuration")
    return dict(options)


def _limit(ok):
    if not ok:
        raise ConnectorError("resource_limit")


def _schema(schema, fmt=None):
    import pyarrow as pa
    def fields(group, depth):
        _limit(depth <= 12 and 1 <= len(group) <= 256)
        names = [f.name for f in group]
        if len(set(names)) != len(names) or any(not n or len(n) > 256 or "\x00" in n for n in names):
            raise ConnectorError("schema_drift")
        for field in group:
            t = field.type
            if fmt == "parquet" and depth == 0 and t in (pa.uuid(), pa.json_()):
                continue
            if fmt == "parquet" and depth == 0 and pa.types.is_map(t):
                if not pa.types.is_string(t.key_type) or t.keys_sorted:
                    raise ConnectorError("unsupported_operation")
                fields([t.item_field], depth + 1)
            elif pa.types.is_struct(t):
                fields(t, depth + 1)
            elif pa.types.is_list(t):
                fields([t.value_field], depth + 1)
            elif not any(fn(t) for fn in (pa.types.is_integer, pa.types.is_boolean, pa.types.is_string,
                    pa.types.is_decimal, pa.types.is_binary, pa.types.is_fixed_size_binary, pa.types.is_floating,
                    pa.types.is_date, pa.types.is_timestamp, pa.types.is_time)):
                raise ConnectorError("unsupported_operation")
    fields(schema, 0)
    return schema


def _validate_batch(batch, format):
    import pyarrow as pa
    _limit(batch.num_rows <= 10000 and batch.nbytes <= MAX_BATCH)
    batch.validate(full=True)

    def check(value, field):
        if value is None:
            if not field.nullable:
                raise ConnectorError("conversion_error")
        elif pa.types.is_map(field.type):
            _limit(len(value) <= 4096)
            if len({key for key, _ in value}) != len(value):
                raise ConnectorError("conversion_error")
            for _, item in value:
                check(item, field.type.item_field)
        elif pa.types.is_struct(field.type):
            for child in field.type:
                check(value[child.name], child)
        elif pa.types.is_list(field.type):
            _limit(len(value) <= 4096)
            for child in value:
                check(child, field.type.value_field)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ConnectorError("conversion_error")

    for i in range(batch.num_rows):
        _limit(batch.slice(i, 1).nbytes <= MAX_RECORD)
    for field, column in zip(batch.schema, batch.columns):
        if not field.nullable and column.null_count:
            raise ConnectorError("conversion_error")
        if (pa.types.is_timestamp(field.type) or pa.types.is_time(field.type)) and field.type.unit == "ns":
            if format not in ("parquet", "orc"):
                raise ConnectorError("unsupported_operation")
        elif field.type == pa.json_():
            for scalar in column:
                raw = scalar.as_py()
                if raw is not None:
                    strict_json(raw.encode("utf8"))
        elif pa.types.is_nested(field.type) or pa.types.is_floating(field.type):
            for scalar in column:
                if scalar.is_valid and (pa.types.is_list(field.type) or pa.types.is_map(field.type)):
                    _limit(len(scalar) <= 4096)
                check(scalar.as_py(), field)
    return batch


def _json_value(value):
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, bytes):
        raise ConnectorError("unsupported_operation")
    if isinstance(value, list):
        return [_json_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _json_value(v) for k, v in value.items()}
    if type(value) is int and not -(2**53) < value < 2**53:
        return str(value)
    return value


_STRUCTURAL = re.compile(rb'\\.|["{}\[\],]')
_EMPTY_LEAF = re.compile(rb'[ \t\r\n]*[\]}]')


def _json_decoder(raw):
    # Count members before the JSON parser builds a list of all values/pairs.
    # Syntax and duplicate keys are still validated by the strict decoder.
    remaining = []
    quoted = False
    for token in _STRUCTURAL.finditer(raw):
        symbol = token[0]
        if symbol == b'"':
            quoted = not quoted
        elif not quoted:
            if symbol in (b'{', b'['):
                _limit(len(remaining) <= 16)
                if len(remaining) == 16:
                    # The former post-parse depth check allowed an empty leaf.
                    _limit(_EMPTY_LEAF.match(raw, token.end()))
                remaining.append(256 if symbol == b'{' else 4096 if remaining else 10000)
            elif symbol in (b'}', b']') and remaining:
                remaining.pop()
            elif symbol == b',' and remaining:
                remaining[-1] -= 1
                _limit(remaining[-1] > 0)

    def pairs(items):
        d = dict(items)
        if len(d) != len(items):
            raise ConnectorError("conversion_error")
        return d

    def decimal(value):
        d = Decimal(value)
        _limit(d.is_finite() and abs(d.as_tuple().exponent) <= 1024)
        return d

    return json.JSONDecoder(parse_float=decimal, parse_constant=decimal, object_pairs_hook=pairs)


def strict_json(raw):
    return _json_decoder(raw).decode(raw.decode("utf8"))


def _typed(value, t):
    import pyarrow as pa
    if value is None:
        return None
    if pa.types.is_decimal(t):
        if type(value) not in (str, int, Decimal):
            raise ValueError
        result = Decimal(value)
        if not result.is_finite() or abs(result.as_tuple().exponent) > 1024:
            raise ValueError
        return result
    if pa.types.is_integer(t):
        if type(value) is str and re.fullmatch(r"-?(0|[1-9][0-9]*)", value):
            return int(value)
        if type(value) is not int:
            raise ValueError
    elif pa.types.is_timestamp(t) or pa.types.is_time(t):
        if t.unit == "ns":
            raise ConnectorError("unsupported_operation")
        if isinstance(value, str):
            fraction = re.search(r"[.,](\d+)", value)
            if fraction and len(fraction[1].rstrip("0")) > {"s": 0, "ms": 3, "us": 6}[t.unit]:
                raise ValueError
            value = (datetime if pa.types.is_timestamp(t) else time).fromisoformat(value)
        if not isinstance(value, datetime if pa.types.is_timestamp(t) else time):
            raise ValueError
        if bool(getattr(t, "tz", None)) != (value.tzinfo is not None):
            raise ValueError
        if value.microsecond % {"s": 1000000, "ms": 1000, "us": 1}[t.unit]:
            raise ValueError
    elif pa.types.is_date(t):
        if isinstance(value, str):
            return date.fromisoformat(value)
        if type(value) is not date:
            raise ValueError
    elif pa.types.is_list(t):
        if type(value) is not list:
            raise ValueError
        return [_typed(v, t.value_type) for v in value]
    elif pa.types.is_struct(t):
        return _row(value, t)
    elif pa.types.is_boolean(t):
        if type(value) is not bool:
            raise ValueError
    elif pa.types.is_string(t):
        if type(value) is not str:
            raise ValueError
    elif pa.types.is_floating(t):
        if type(value) not in (int, Decimal, float):
            raise ValueError
        result = float(value)
        if pa.types.is_float32(t):
            # Validate before Arrow can silently narrow a double to binary32.
            result = struct.unpack("!f", struct.pack("!f", result))[0]
        if (not math.isfinite(result)
                or (type(value) is int and result != value)
                or (type(value) is Decimal and Decimal(str(result)) != value)
                or (type(value) is float and result != value)):
            raise ValueError
        return result
    else:
        raise ConnectorError("unsupported_operation")
    return value


def _row(row, schema):
    if type(row) is not dict or set(row) != {f.name for f in schema}:
        raise ConnectorError("schema_drift")
    return {f.name: _typed(row[f.name], f.type) for f in schema}


def _csv_cell(value, opts):
    if value is None:
        return r"\N"
    if isinstance(value, (dict, list, bytes)):
        raise ConnectorError("unsupported_operation")
    text = str(_json_value(value))
    if opts.get("spreadsheet_safe") and isinstance(value, str) and (
            text.startswith(("\t", "\r", "\n")) or text.lstrip().startswith(("=", "+", "-", "@"))):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'


def _python_rows(batch):
    """Keep Python copies of nested data local to the row being encoded."""
    names = batch.schema.names
    for row in zip(*batch.columns):
        yield {name: scalar.as_py() for name, scalar in zip(names, row)}


class _NativeSink:
    """Keep write exceptions out of native finalizers (ORC can abort there).

    Once the private file rejects a chunk, discard further callbacks while
    the native writer unwinds, then fail before the part can be published.
    """
    closed = False

    def __init__(self, output):
        self.output = output
        self.position = 0
        self.failure = None

    def writable(self):
        return True

    def tell(self):
        return self.position

    def write(self, data):
        size = memoryview(data).nbytes
        if self.failure is None:
            try:
                if self.output.write(data) != size:
                    raise OSError
            except Exception as error:
                self.failure = error.code if isinstance(error, ConnectorError) else "conversion_error"
        self.position += size
        return size


def _write(output, batch, fmt, opts):
    import pyarrow as pa
    compression = opts.get("compression")
    if fmt == "parquet":
        import pyarrow.parquet as pq
        sink = _NativeSink(output)
        pq.write_table(pa.Table.from_batches([batch]), sink, compression=compression or "snappy",
                       version="2.6", row_group_size=2048)
        if sink.failure:
            raise ConnectorError(sink.failure)
    elif fmt == "orc":
        import pyarrow.orc as orc
        sink = _NativeSink(output)
        orc.write_table(pa.Table.from_batches([batch]), sink, compression=compression or "zstd",
                        stripe_size=MiB, batch_size=1024)
        if sink.failure:
            raise ConnectorError(sink.failure)
    elif fmt == "avro":
        import fastavro
        from .format_avro import native, inspect
        fastavro.writer(output, native(batch.schema), _python_rows(batch), validator=True, strict=True)
        output.seek(0)
        inspect(output, verify=True)
    elif fmt == "xlsx":
        from .format_xlsx import write
        write(output, batch, opts)
    else:
        delimiter = opts.get("delimiter", ",")
        if fmt == "csv":
            output.write((delimiter.join(_csv_cell(n, opts) for n in batch.schema.names) + "\n").encode())
        if fmt == "json":
            output.write(b"[")
        for i, row in enumerate(_python_rows(batch)):
            if fmt == "csv":
                line = delimiter.join(_csv_cell(row[n], opts) for n in batch.schema.names)
                encoded = line.encode()
                _limit(len(encoded) + 1 <= MAX_RECORD)
            else:
                from .worker import bounded_json
                try:
                    encoded = bounded_json(_json_value(row), MAX_RECORD - 1, ensure_ascii=False, allow_nan=False)
                except ValueError:
                    raise ConnectorError("resource_limit") from None
            if i and fmt == "json":
                output.write(b",")
            output.write(encoded + (b"" if fmt == "json" else b"\n"))
            _limit(output.tell() <= REGISTRY[fmt].max_bytes)
        if fmt == "json":
            output.write(b"]")


class _Part(BufferedRandom):
    """Seekable private staging for native codecs, XLSX and Avro verification."""
    def __init__(self, path, limit):
        self.limit = limit
        super().__init__(FileIO(path, "x+", opener=lambda name, flags: os.open(name, flags, 0o600)))

    def write(self, data):
        _limit(self.tell() + memoryview(data).nbytes <= self.limit)
        return super().write(data)


def write_batch(path, batch, format, options=None):
    """Write one complete part into protected staging, never overwrite or reopen."""
    opts = validate_options(format, options)
    try:
        _schema(batch.schema, format)
        _validate_batch(batch, format)
        # This is the worker's unpublished, exclusive path. An encoder failure
        # cannot expose a partial part to the external storage adapter.
        with _Part(path, REGISTRY[format].max_bytes) as output:
            identity = os.fstat(output.fileno())
            try:
                _write(output, batch, format, opts)
                output.flush()
                _limit(os.fstat(output.fileno()).st_size <= output.limit)
            except BaseException:
                if os.path.samestat(identity, os.stat(path, follow_symlinks=False)):
                    os.unlink(path)
                raise
    except FileExistsError:
        raise ConnectorError("object_exists") from None
    except ConnectorError:
        raise
    except ImportError:
        raise ConnectorError("driver_unavailable") from None
    except Exception:
        raise ConnectorError("conversion_error") from None


def _parquet(source):
    import pyarrow.parquet as pq
    size = source.seek(0, 2)
    if size < 12:
        raise ConnectorError("conversion_error")
    source.seek(-8, 2)
    length, magic = struct.unpack("<I4s", source.read(8))
    _limit(0 < length <= size - 12)
    source.seek(0)
    if magic != b"PAR1" or source.read(4) != b"PAR1":
        raise ConnectorError("conversion_error")
    source.seek(0)
    file = pq.ParquetFile(source, thrift_string_size_limit=MiB, thrift_container_size_limit=65536,
                          page_checksum_verification=True)
    _limit(file.num_row_groups <= 4096 and file.metadata.num_rows <= 10000000)
    total = rows = 0
    for i in range(file.num_row_groups):
        group = file.metadata.row_group(i)
        _limit(0 <= group.total_byte_size <= 64 * MiB)
        total += group.total_byte_size
        _limit(group.num_rows >= 0)
        rows += group.num_rows
        for j in range(group.num_columns):
            chunk = group.column(j)
            _limit(0 <= chunk.total_compressed_size <= size - length - 12)
            _limit(0 <= chunk.total_uncompressed_size <= group.total_byte_size)
            if chunk.compression not in ("UNCOMPRESSED", "SNAPPY", "ZSTD"):
                raise ConnectorError("unsupported_operation")
    if rows != file.metadata.num_rows:
        raise ConnectorError("conversion_error")
    _limit(total <= 512 * MiB)
    return file


def _orc(source):
    import pyarrow.orc as orc
    from .format_orc import preflight, check_stripes
    start, block = preflight(source)
    file = orc.ORCFile(source)
    _limit(file.nrows <= 100000 and file.nstripes <= 1024 and file.compression_size <= MiB)
    check_stripes(source, file, start, block)
    if file.compression not in ("UNCOMPRESSED", "SNAPPY", "ZSTD"):
        raise ConnectorError("unsupported_operation")
    return file


def _array_items(decoder, text):
    ws = json.decoder.WHITESPACE.match
    pos = ws(text, 1).end()
    if pos == len(text) - 1:
        return
    while True:
        row, pos = decoder.raw_decode(text, pos)
        yield row
        pos = ws(text, pos).end()
        if pos == len(text) - 1:
            break
        if text[pos:pos + 1] != ",":
            raise ConnectorError("conversion_error")
        pos = ws(text, pos + 1).end()


def _json_rows(source, fmt):
    if fmt == "jsonl":
        while line := source.readline(MAX_RECORD + 1):
            _limit(len(line) <= MAX_RECORD)
            yield strict_json(line)
    else:
        raw = source.read(REGISTRY["json"].max_bytes + 1)
        _limit(len(raw) <= REGISTRY["json"].max_bytes)
        decoder = _json_decoder(raw)
        text = raw.decode("utf8").strip(" \t\r\n")
        del raw
        if not text.startswith("[") or not text.endswith("]"):
            raise ConnectorError("conversion_error")
        # Keep the bounded document text, but materialize just one record at
        # a time. JSONDecoder validates each value, including nested objects.
        # A preview can stop after its first batch. Validate the entire JSON
        # before exposing any row, even when the bad tail is outside the sample.
        from .worker import bounded_json
        for row in _array_items(decoder, text):
            try:
                bounded_json(row, MAX_RECORD, default=str, ensure_ascii=False, separators=None)
            except ValueError:
                raise ConnectorError("resource_limit") from None
        yield from _array_items(decoder, text)


def _records(source, fmt, schema, opts):
    if fmt == "avro":
        from .format_avro import inspect
        import fastavro
        if inspect(source, verify=True) != schema:
            raise ConnectorError("schema_drift")
        yield from fastavro.reader(source)
    elif fmt == "xlsx":
        from .format_xlsx import rows
        records = rows(source, opts)
        try:
            if next(records, None) != schema.names:
                raise ConnectorError("schema_drift")
            for values in records:
                yield _row(dict(zip(schema.names, values, strict=True)), schema)
        finally:
            records.close()
    else:
        for row in _json_rows(source, fmt):
            yield _row(row, schema)



def _csv_grammar(source, delimiter, width):
    """Arrow accepts unterminated quotes. Check complete records before conversion."""
    sep = re.escape(delimiter.encode())
    field = re.compile(rb'(?:"(?:[^"]++|"")*+"|[^"\r\n' + sep + rb']*+)(' + sep + rb'|\r?\n|\Z)')
    rest = b""
    while True:
        chunk = source.read(MiB)
        data = rest + chunk
        start = pos = count = 0
        while pos < len(data):
            match = field.match(data, pos)
            if not match:
                if chunk:
                    break  # A quoted record may span chunks.
                raise ConnectorError("conversion_error")
            count += 1
            _limit(count <= 256)
            pos = match.end()
            ending = match[1]
            if ending == delimiter.encode():
                if pos < len(data) or chunk:
                    continue
                count += 1  # final empty field without a trailing newline
            if not ending and chunk:
                break
            _limit(pos - start <= MAX_RECORD)
            if count != width:
                raise ConnectorError("schema_drift")
            start, count = pos, 0
        rest = data[start:]
        _limit(len(rest) <= MAX_RECORD)
        if not chunk:
            if rest:
                raise ConnectorError("conversion_error")
            break
    source.seek(0)


def _raw_batches(source, fmt, schema, opts, count, columns):
    import pyarrow as pa
    if fmt == "parquet":
        file = _parquet(source)
        if file.schema_arrow != schema:
            raise ConnectorError("schema_drift")
        yield from file.iter_batches(batch_size=count, columns=columns, use_threads=False)
    elif fmt == "orc":
        file = _orc(source)
        if file.schema.names != schema.names:
            raise ConnectorError("schema_drift")
        for actual, expected in zip(file.schema, schema):
            if actual.type != expected.type and not (
                pa.types.is_timestamp(actual.type) and pa.types.is_timestamp(expected.type)
                and actual.type.tz == expected.type.tz
            ):
                raise ConnectorError("schema_drift")
        for i in range(file.nstripes):
            stripe = file.read_stripe(i, columns=columns)
            _limit(stripe.nbytes <= 32 * MiB)
            projected = pa.schema([schema.field(name) for name in stripe.schema.names])
            yield stripe.cast(projected, safe=True)
    elif fmt == "csv":
        import pyarrow.csv as pc
        _csv_grammar(source, opts.get("delimiter", ","), len(schema))
        opts_read = pc.ReadOptions(block_size=MiB, encoding="utf8", use_threads=False)
        opts_parse = pc.ParseOptions(delimiter=opts.get("delimiter", ","), newlines_in_values=True,
                                     ignore_empty_lines=False)
        opts_convert = pc.ConvertOptions(column_types={f.name: f.type for f in schema},
                                         null_values=[r"\N"], strings_can_be_null=True,
                                         quoted_strings_can_be_null=False, timestamp_parsers=[pc.ISO8601])
        with pc.open_csv(source, read_options=opts_read, parse_options=opts_parse,
                         convert_options=opts_convert) as stream:
            if stream.schema.names != schema.names:
                raise ConnectorError("schema_drift")
            for batch in stream:
                yield pa.RecordBatch.from_arrays(batch.columns, schema=schema)
    else:
        rows = []
        size = 0
        for row in _records(source, fmt, schema, opts):
            size += len(repr(row))
            rows.append(row)
            if len(rows) >= count or size >= MiB:
                yield pa.RecordBatch.from_pylist(rows, schema=schema)
                rows = []
                size = 0
        if rows:
            yield pa.RecordBatch.from_pylist(rows, schema=schema)


def read_batches(path, format, schema, *, batch_rows=10000, options=None, columns=None):
    opts = validate_options(format, options)
    _limit(type(batch_rows) is int and 1 <= batch_rows <= 10000)
    deadline = monotonic() + 120
    try:
        _schema(schema, format)
        if columns is not None:
            if (format not in ("parquet", "orc") or not columns or len(set(columns)) != len(columns)
                    or not set(columns) <= set(schema.names) or any("." in n for n in schema.names)):
                raise ConnectorError("unsupported_operation")
            columns = list(columns)
        with open(path, "rb") as source:
            _limit(os.fstat(source.fileno()).st_size <= REGISTRY[format].max_bytes)
            total = 0
            for batch in _raw_batches(source, format, schema, opts, batch_rows, columns):
                if columns is not None:
                    batch = batch.select(columns)
                total += batch.nbytes
                _limit(total <= 512 * MiB)
                for start in range(0, batch.num_rows, batch_rows):
                    if monotonic() > deadline:
                        raise ConnectorError("timeout")
                    yield _validate_batch(batch.slice(start, batch_rows), format)
    except ConnectorError:
        raise
    except ImportError:
        raise ConnectorError("driver_unavailable") from None
    except Exception:
        raise ConnectorError("conversion_error") from None


def _infer_records(records, names=None):
    import pyarrow as pa
    from itertools import islice
    rows = list(islice(records, 100))
    if names is None:
        if not rows or not isinstance(rows[0], dict):
            raise ConnectorError("schema_drift")
        names = list(rows[0])
    if any(not isinstance(n, str) for n in names) or any(
            not isinstance(row, dict) or set(row) != set(names) for row in rows):
        raise ConnectorError("schema_drift")
    fields = []
    for name in names:
        values = [r[name] for r in rows if r[name] is not None]
        if len(set(map(type, values))) > 1:
            raise ConnectorError("schema_drift")
        dtype = pa.array(values).type if values else pa.string()
        fields.append((name, dtype))
    return _schema(pa.schema(fields))


def infer_sample(sample, format, *, explicit_data_read=False, options=None):
    """Sample schema only. A partial last record is discarded."""
    if explicit_data_read is not True:
        raise ConnectorError("write_forbidden")
    _limit(type(sample) is bytes and len(sample) <= 65536)
    opts = validate_options(format, options)
    sample = sample[:sample.rfind(b"\n") + 1]
    try:
        import pyarrow as pa
        if format == "csv":
            import csv
            from io import StringIO
            # CSV samples cannot distinguish textual IDs from numbers.
            names = next(csv.reader(StringIO(sample.decode("utf8")), delimiter=opts.get("delimiter", ","),
                                    strict=True))
            schema = _schema(pa.schema([(name, pa.string()) for name in names]))
        elif format == "jsonl":
            schema = _infer_records(_json_rows(BytesIO(sample), "jsonl"))
        else:
            raise ConnectorError("unsupported_operation")
        return schema, SAMPLE_WARNING
    except ConnectorError:
        raise
    except Exception:
        raise ConnectorError("conversion_error") from None


def infer_schema(path, format, *, explicit_data_read=False, sample_bytes=65536, options=None):
    opts = validate_options(format, options)
    if not REGISTRY[format].embedded and explicit_data_read is not True:
        raise ConnectorError("write_forbidden")
    _limit(type(sample_bytes) is int and 1 <= sample_bytes <= 65536)
    try:
        with open(path, "rb") as source:
            size = os.fstat(source.fileno()).st_size
            _limit(size <= REGISTRY[format].max_bytes)
            if format == "parquet":
                return _schema(_parquet(source).schema_arrow, format), "structural_parquet_metadata"
            if format == "orc":
                return _schema(_orc(source).schema), "structural_orc_metadata"
            if format == "avro":
                from .format_avro import inspect
                return _schema(inspect(source)), "structural_avro_metadata"
            if format == "json":
                return _infer_records(_json_rows(source, format)), SAMPLE_WARNING
            if format == "xlsx":
                from .format_xlsx import rows
                records = rows(source, opts)
                try:
                    names = next(records)
                    return _infer_records((dict(zip(names, r, strict=True)) for r in records), names), SAMPLE_WARNING
                finally:
                    records.close()
            sample = source.read(sample_bytes)
            if size == len(sample) < 65536 and not sample.endswith(b"\n"):
                sample += b"\n"
            return infer_sample(sample, format, explicit_data_read=True, options=opts)
    except ConnectorError:
        raise
    except ImportError:
        raise ConnectorError("driver_unavailable") from None
    except Exception:
        raise ConnectorError("conversion_error") from None


def discover_schema(path, format, options=None):
    """Explicit sample action only. For origin and default-deny use infer_schema."""
    return infer_schema(path, format, explicit_data_read=True, options=options)[0]


def list_sheets(path):
    from .format_xlsx import rows
    try:
        with open(path, "rb") as source:
            _limit(os.fstat(source.fileno()).st_size <= REGISTRY["xlsx"].max_bytes)
            records = rows(source, {}, sheets_only=True)
            try:
                return next(records)
            finally:
                records.close()
    except ConnectorError:
        raise
    except Exception:
        raise ConnectorError("conversion_error") from None
