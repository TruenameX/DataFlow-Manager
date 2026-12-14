"""All fixtures are synthetic, independent readers verify staged values."""
from datetime import date, datetime, time, timezone
from decimal import Decimal
from io import BytesIO
import csv
import json
from zipfile import ZipFile, ZIP_DEFLATED

import pytest
pa = pytest.importorskip("pyarrow")
from dataflow_manager.connectors.formats import (
    REGISTRY, discover_schema, infer_schema, list_sheets, read_batches, write_batch,
)
from dataflow_manager.connectors.sdk import ConnectorError

FORMATS = tuple(REGISTRY)
BATCH = pa.record_batch({"id": [1, 2, 3], "name": ["Москва", "", None], "code": ["007", "001", "008"]})


def values(path, fmt, schema, **kwargs):
    return [row for batch in read_batches(path, fmt, schema, **kwargs) for row in batch.to_pylist()]


@pytest.mark.parametrize("fmt", FORMATS)
def test_roundtrip_and_independent_reader(tmp_path, fmt):
    path = tmp_path / ("part." + fmt)
    write_batch(path, BATCH, fmt)
    expected = BATCH.to_pylist()
    assert discover_schema(path, fmt).names == BATCH.schema.names
    assert values(path, fmt, BATCH.schema, batch_rows=1) == expected
    with pytest.raises(ConnectorError, match="object_exists"):
        write_batch(path, BATCH, fmt)
    if fmt == "csv":
        assert list(csv.reader(path.read_text().splitlines())) == [
            ["id", "name", "code"], ["1", "Москва", "007"], ["2", "", "001"], ["3", r"\N", "008"]]
    elif fmt == "json":
        assert json.loads(path.read_bytes()) == expected
    elif fmt == "jsonl":
        assert [json.loads(line) for line in path.read_bytes().splitlines()] == expected
    elif fmt == "avro":
        import fastavro
        with path.open("rb") as inp:
            assert list(fastavro.reader(inp)) == expected
    elif fmt == "xlsx":
        import openpyxl
        book = openpyxl.load_workbook(path)
        assert list(book.active.values) == [("id", "name", "code"), (1, "Москва", "007"),
                                            (2, None, "001"), (3, None, "008")]
        book.close()
    elif fmt == "orc":
        import pyarrow.orc as orc
        assert orc.read_table(path).to_pylist() == expected
    else:
        import pyarrow.parquet as pq
        assert pq.read_table(path).to_pylist() == expected


@pytest.mark.parametrize("fmt", FORMATS)
def test_empty_and_malformed(tmp_path, fmt):
    path = tmp_path / fmt
    write_batch(path, BATCH.slice(0, 0), fmt)
    assert not values(path, fmt, BATCH.schema)
    for data in (b"", b"invalid\xff"):
        path.write_bytes(data)
        if fmt == "jsonl" and not data:
            assert not values(path, fmt, BATCH.schema)
        else:
            with pytest.raises(ConnectorError):
                values(path, fmt, BATCH.schema)


@pytest.mark.parametrize("fmt", FORMATS)
def test_typed_temporal_decimal(tmp_path, fmt):
    schema = pa.schema([("d", pa.decimal128(27, 6)), ("day", pa.date32()),
                        ("stamp", pa.timestamp("us", tz="UTC"))])
    data = [{"d": Decimal("999999999999999999.123456"), "day": date(2026, 1, 2),
             "stamp": datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=timezone.utc)}]
    path = tmp_path / fmt
    write_batch(path, pa.RecordBatch.from_pylist(data, schema=schema), fmt)
    assert values(path, fmt, schema) == data


@pytest.mark.parametrize("fmt", FORMATS)
def test_strict_options_limits_and_diagnostics(tmp_path, fmt):
    with pytest.raises(ConnectorError, match="invalid_configuration"):
        write_batch(tmp_path / fmt, BATCH, fmt, {"uri": "file:///forbidden"})
    with pytest.raises(ConnectorError, match="resource_limit"):
        write_batch(tmp_path / fmt, pa.record_batch({"text": ["x" * 262145]}), fmt)
    with pytest.raises(ConnectorError, match="resource_limit"):
        write_batch(tmp_path / fmt, pa.record_batch({"x": list(range(10001))}), fmt)
    path = tmp_path / ("secret." + fmt)
    path.write_bytes(b"SYNTHETIC_PRIVATE_PASSWORD_546\xff")
    with pytest.raises(ConnectorError) as error:
        values(path, fmt, BATCH.schema)
    assert "SYNTHETIC" not in str(error.value)


@pytest.mark.parametrize("fmt", ("jsonl", "json", "avro", "parquet", "orc"))
def test_nested_types(tmp_path, fmt):
    schema = pa.schema([("items", pa.list_(pa.struct([("n", pa.int64())])))])
    rows = [{"items": [{"n": 1}, None]}, {"items": []}, {"items": None}]
    write_batch(tmp_path / fmt, pa.RecordBatch.from_pylist(rows, schema=schema), fmt)
    assert values(tmp_path / fmt, fmt, schema) == rows


@pytest.mark.parametrize("fmt", ("jsonl", "json"))
@pytest.mark.parametrize("bad", ['{"x":1,"x":2}', '{}', '{"x":1,"y":null}', '{"x":true}', '{"x":NaN}',
                                 '{"x":999999999999999999999}', '{"x":"003"}', '{"x":{}}',
                                 '{"x":' + '[' * 20 + ']' * 20 + '}'])
def test_reject_invalid_json(tmp_path, fmt, bad):
    path = tmp_path / fmt
    path.write_text(bad if fmt == "jsonl" else f"[{bad}]")
    with pytest.raises(ConnectorError):
        values(path, fmt, pa.schema([("x", pa.int64())]))


@pytest.mark.parametrize("fmt", ("csv", "json", "jsonl", "xlsx"))
def test_explicit_sample(tmp_path, fmt):
    with pytest.raises(ConnectorError, match="write_forbidden"):
        infer_schema(tmp_path / "absent", fmt)


@pytest.mark.parametrize("fmt,codec", [(fmt, codec) for fmt in ("parquet", "orc") for codec in REGISTRY[fmt].codecs])
def test_codec_projection(tmp_path, fmt, codec):
    path = tmp_path / fmt
    write_batch(path, BATCH, fmt, {"compression": codec})
    assert values(path, fmt, BATCH.schema, columns=["code", "id"]) == BATCH.select(["code", "id"]).to_pylist()


def test_csv_spreadsheet_profile(tmp_path):
    batch = pa.record_batch({"=header": ["@bad", " =bad", "+bad", "-bad", "\tbad"]})
    for safe in (False, True):
        path = tmp_path / str(safe)
        write_batch(path, batch, "csv", {"spreadsheet_safe": safe, "delimiter": ";"})
        with path.open() as source:
            actual = list(csv.reader(source, delimiter=";"))
            assert actual == [[("'" if safe else "") + v] for v in ["=header", *batch.column(0).to_pylist()]]


def test_xlsx_text_range_and_dangerous_elements(tmp_path):
    import openpyxl
    path = tmp_path / "book.xlsx"
    batch = pa.record_batch({"ignored": [1, 2], "label": ["=1+2", "#N/A"], "id": [2**60, 5]})
    write_batch(path, batch, "xlsx", {"sheet": "Лист"})
    assert list_sheets(path) == ["Лист"]
    assert values(path, "xlsx", batch.schema) == batch.to_pylist()
    opts = {"sheet": "Лист", "min_column": 2, "max_column": 2, "max_row": 2}
    assert values(path, "xlsx", batch.select(["label"]).schema, options=opts) == [{"label": "=1+2"}]
    book = openpyxl.load_workbook(path)
    assert book.active["B2"].data_type == "s"
    assert book.active["C2"].value == str(2**60)
    book.active["B2"] = "=1+2"
    book.save(path)
    with pytest.raises(ConnectorError):
        list_sheets(path)


@pytest.mark.parametrize("payload", [
    b'<!DOCTYPE x [<!ENTITY test "bomb">]><foo>&test;</foo>',
    b'<Relationship TargetMode="External"/>', b'<foo><mergeCell/></foo>',
    b'<foo>' + b"x" * (17 << 20) + b'</foo>',
])
def test_xlsx_archive_limits(tmp_path, payload):
    path = tmp_path / "attack.xlsx"
    with ZipFile(path, "w", ZIP_DEFLATED) as book:
        book.writestr("xl/workbook.xml", payload)
    with pytest.raises(ConnectorError):
        list_sheets(path)


def test_avro_refuse_union_and_codec(tmp_path):
    import fastavro
    path = tmp_path / "data.avro"
    for codec, types in (("null", ["int", "string"]), ("deflate", ["null", "long"])):
        with path.open("wb") as stream:
            fastavro.writer(stream, {"name": "Test", "type": "record", "fields": [
                {"name": "x", "type": types}]}, [{"x": 1}], codec=codec)
        with pytest.raises(ConnectorError):
            discover_schema(path, "avro")


@pytest.mark.parametrize("dtype,raw", [(pa.float32(), "16777217"), (pa.float64(), "9007199254740993"),
                                        (pa.float32(), "16777217.0"), (pa.float64(), "1e-999")])
def test_json_refuse_float_precision_loss(tmp_path, dtype, raw):
    path = tmp_path / "json"
    path.write_text('[{"x":' + raw + '}]')
    with pytest.raises(ConnectorError, match="conversion_error"):
        values(path, "json", pa.schema([("x", dtype)]))


def test_orc_expansion_guard_before_native_decode(tmp_path, monkeypatch):
    import pyarrow.orc as orc
    path = tmp_path / "bomb.orc"
    # Tiny compressed packets claim a 64 KiB expansion apiece, with the
    # inflated stream supplied as the file footer.
    footer = bytes([2, 0, 0, 0]) * 1024
    postscript = b"\x08\x80\x20\x10\x05\x18\x80\x80\x04"
    path.write_bytes(b"ORC" + footer + postscript + bytes([len(postscript)]))
    monkeypatch.setattr(orc, "ORCFile", lambda *_: pytest.fail("native decoder reached"))
    with pytest.raises(ConnectorError, match="resource_limit"):
        discover_schema(path, "orc")


@pytest.mark.parametrize("fmt,missing", [("avro", "fastavro"), ("xlsx", "openpyxl"),
                                          ("xlsx", "defusedxml"), ("csv", "pyarrow")])
def test_reject_missing_extras_at_configuration(monkeypatch, fmt, missing):
    from dataflow_manager.connectors import formats
    monkeypatch.setattr(formats, "find_spec", lambda name: None if name == missing else object())
    with pytest.raises(ConnectorError, match="driver_unavailable"):
        formats.validate_options(fmt)


@pytest.mark.parametrize("record", ['"unfinished', '"quoted"suffix', 'unquoted"quote', 'a,b'])
def test_csv_reject_malformed_quotes(tmp_path, record):
    path = tmp_path / "part.csv"
    path.write_text("x\n" + record)
    with pytest.raises(ConnectorError):
        values(path, "csv", pa.schema([("x", pa.string())]))


def test_csv_chunk_boundary_quoted_multiline(tmp_path):
    path = tmp_path / "part.csv"
    s = "xx\n" * 22000
    batch = pa.record_batch({"label": [s] * 18})
    write_batch(path, batch, "csv")
    assert values(path, "csv", batch.schema) == batch.to_pylist()


def test_parquet_logical_types(tmp_path):
    from uuid import UUID
    import pyarrow.parquet as pq
    from dataflow_manager.connectors.datasets import arrow_type, TypeKind, conversion, Conversion
    from dataflow_manager.connectors.type_mapping import arrow_data_type
    path = tmp_path / "logical.parquet"
    uid = UUID("01234567-89ab-cdef-0123-456789abcdef")
    typed = pa.record_batch({
        "id": pa.array([uid.bytes, None], type=pa.uuid()),
        "document": pa.array(['{"n":12345678901234567890}', None], type=pa.json_()),
        "attrs": pa.array([[("имя", "0001"), ("empty", None)], []], type=pa.map_(pa.string(), pa.string())),
    })
    write_batch(path, typed, "parquet")
    assert discover_schema(path, "parquet") == typed.schema
    expected = [{"id": uid, "document": '{"n":12345678901234567890}',
                 "attrs": [("имя", "0001"), ("empty", None)]},
                {"id": None, "document": None, "attrs": []}]
    assert values(path, "parquet", typed.schema) == expected
    assert pq.ParquetFile(path).read().to_pylist() == expected
    for f, kind in zip(typed.schema, (TypeKind.UUID, TypeKind.JSON, TypeKind.MAP), strict=True):
        mapped = arrow_data_type(f.type)
        assert mapped.kind == kind and arrow_type(mapped) == f.type
        assert conversion(mapped, mapped) == Conversion.EXACT
    for i, bad in enumerate((pa.array(['{"k":1,"k":2}'], type=pa.json_()),
                             pa.array([[("x", 1), ("x", 2)]], type=pa.map_(pa.string(), pa.int64())))):
        with pytest.raises(ConnectorError):
            write_batch(tmp_path / str(i), pa.record_batch({"bad": bad}), "parquet")
    with pytest.raises(ConnectorError):
        write_batch(tmp_path / "unsupported", typed, "csv")
