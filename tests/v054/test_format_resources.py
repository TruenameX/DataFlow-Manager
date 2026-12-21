"""ST04-B. Small inputs and structural probes only, no allocation stress."""
import io
import json
import stat
import struct
from types import SimpleNamespace

import pytest

from dataflow_manager.connectors import formats
from dataflow_manager.connectors.s3 import S3Connector
from dataflow_manager.connectors.sdk import ConnectorError

pa = pytest.importorskip("pyarrow")


def test_json_preflight_before_parser(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("over-budget structure reached JSON decoder")

    monkeypatch.setattr(json, "JSONDecoder", forbidden)
    for raw in (
        b"[" * 17 + b"0" + b"]" * 17,
        b"[" + b"0," * 10000 + b"0]",
        b'{"a":[' + b"0," * 4096 + b"0]}",
        json.dumps({str(i): i for i in range(257)}).encode(),
    ):
        with pytest.raises(ConnectorError, match="resource_limit"):
            formats.strict_json(raw)


def test_json_exact_bounds_and_escaped_delimiters():
    item = {'quote"': '\\",[]}{' * 257, "items": [None] * 4096}
    assert formats.strict_json(json.dumps(item).encode()) == item
    assert formats.strict_json(b'[' * 16 + b'0' + b']' * 16)
    assert len(formats.strict_json(json.dumps([0] * 10000).encode())) == 10000


@pytest.mark.parametrize("tail", [",]", ',{"id":1,"id":2}]', "] [1]", ",null]garbage]"])
def test_json_invalid_tail_before_preview_or_inference(tmp_path, tail):
    path = tmp_path / "input.json"
    path.write_text("[" + ",".join(['{"id":1}'] * 101) + tail)
    with pytest.raises(ConnectorError):
        next(formats.read_batches(path, "json", pa.schema([("id", pa.int64())]), batch_rows=20))
    with pytest.raises(ConnectorError):
        formats.discover_schema(path, "json")


def test_jsonl_record_overflow_before_decode(tmp_path, monkeypatch):
    path = tmp_path / "input"
    path.write_bytes(b" " * (formats.MAX_RECORD + 1))
    monkeypatch.setattr(formats, "strict_json", lambda *_: pytest.fail("reached parser"))
    with pytest.raises(ConnectorError, match="resource_limit"):
        next(formats.read_batches(path, "jsonl", pa.schema([("id", pa.int64())])))


def test_parquet_framing_precedes_native_open(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    monkeypatch.setattr(pq, "ParquetFile", lambda *_a, **_kw: pytest.fail("reached native open"))
    path = tmp_path / "bad.parquet"
    for data in (b"PAR1" + struct.pack("<I", 1) + b"PAR1", b"INVALID" + struct.pack("<I", 1) + b"PAR1"):
        path.write_bytes(data)
        with pytest.raises(ConnectorError):
            formats.discover_schema(path, "parquet")


def test_parquet_inconsistent_metadata_before_payload(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    path = tmp_path / "part"
    path.write_bytes(b"PAR1" + b"x" + struct.pack("<I", 1) + b"PAR1")
    chunk = SimpleNamespace(total_compressed_size=100, total_uncompressed_size=10, compression="ZSTD")
    group = SimpleNamespace(num_rows=1, total_byte_size=10, num_columns=1, column=lambda _: chunk)
    metadata = SimpleNamespace(num_rows=1, row_group=lambda _: group)
    file = SimpleNamespace(num_row_groups=1, metadata=metadata)
    monkeypatch.setattr(pq, "ParquetFile", lambda *_a, **_kw: file)
    with pytest.raises(ConnectorError, match="resource_limit"):
        formats.discover_schema(path, "parquet")
    chunk.total_compressed_size = 0
    metadata.num_rows = 2
    with pytest.raises(ConnectorError, match="conversion_error"):
        formats.discover_schema(path, "parquet")


def test_orc_section_overlap_before_native_open(tmp_path, monkeypatch):
    import pyarrow.orc as orc

    # A four-byte packet can fit in the combined tail but cannot be split
    # between a three-byte metadata section and a one-byte footer.
    script = bytes([8, 1, 16, 5, 40, 3])
    path = tmp_path / "bad.orc"
    path.write_bytes(b"ORC" + bytes([3, 0, 0, 0]) + script + bytes([len(script)]))
    monkeypatch.setattr(orc, "ORCFile", lambda *_: pytest.fail("reached native open"))
    with pytest.raises(ConnectorError, match="resource_limit"):
        formats.discover_schema(path, "orc")


def test_s3_legacy_footer_only_and_thrift_limits(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    batch = pa.record_batch({"id": [1, 2, 3]})
    path = tmp_path / "part"
    formats.write_batch(path, batch, "parquet")
    data = path.read_bytes()
    length = int.from_bytes(data[-8:-4], "little")
    obj = {"size": len(data), "etag": "synthetic"}
    connector = object.__new__(S3Connector)
    connector.metadata = lambda _: obj
    connector._key = lambda key: key
    calls = []

    def get(method, **params):
        assert method == "get_object" and params["IfMatch"] == obj["etag"]
        start, end = map(int, params["Range"][6:].split("-"))
        calls.append((start, end))
        return {"Body": io.BytesIO(data[start:end + 1])}

    connector._call = get
    native = pq.ParquetFile

    def guarded(stream, **kwargs):
        assert kwargs["thrift_string_size_limit"] == kwargs["thrift_container_size_limit"] == length
        return native(stream, **kwargs)

    monkeypatch.setattr(pq, "ParquetFile", guarded)
    assert connector.parquet_schema("input")[0] == batch.schema
    assert calls == [(len(data) - 8, len(data) - 1), (len(data) - 8 - length, len(data) - 9)]


def test_staging_cap_applies_before_write_and_preserves_existing(tmp_path, monkeypatch):
    path = tmp_path / "out"
    batch = pa.record_batch({"id": [1]})

    def encode(output, *_):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        output.write(b"abc")
        output.seek(2)
        output.write(b"d")
        output.write(b"e")
        pytest.fail("writer exceeded quota")

    monkeypatch.setattr(formats, "_write", encode)
    monkeypatch.setattr(formats, "REGISTRY", {"csv": formats.Format(3)})
    with pytest.raises(ConnectorError, match="resource_limit"):
        formats.write_batch(path, batch, "csv")
    assert not path.exists()
    path.write_bytes(b"old")
    with pytest.raises(ConnectorError, match="object_exists"):
        formats.write_batch(path, batch, "csv")
    assert path.read_bytes() == b"old"


def test_replaced_staging_not_unlinked(tmp_path, monkeypatch):
    path = tmp_path / "out"

    def substitute(output, *_):
        path.rename(tmp_path / "original")
        path.write_bytes(b"unrelated")
        raise ConnectorError("resource_limit")

    monkeypatch.setattr(formats, "_write", substitute)
    with pytest.raises(ConnectorError, match="resource_limit"):
        formats.write_batch(path, pa.record_batch({"id": [1]}), "csv")
    assert path.read_bytes() == b"unrelated"


@pytest.mark.parametrize("fmt", ["json", "jsonl"])
def test_escaped_output_record_overflow_no_partial_file(tmp_path, fmt):
    path = tmp_path / "destination"
    batch = pa.record_batch({"name": ["valid", "\x01" * (formats.MAX_RECORD // 5)]})
    with pytest.raises(ConnectorError, match="resource_limit"):
        formats.write_batch(path, batch, fmt)
    assert not path.exists()


def test_all_writers_stop_at_staging_limit_including_native_finalizers(tmp_path):
    """Use a child: a native ORC destructor must not abort on a rejected write."""
    import os
    import subprocess
    import sys

    child = r"""
from dataclasses import replace
from pathlib import Path
import pyarrow as pa
from dataflow_manager.connectors import formats
from dataflow_manager.connectors.sdk import ConnectorError

for fmt, spec in formats.REGISTRY.items():
    # A tiny fixture-only quota exercises the writer without memory pressure.
    formats.REGISTRY = {fmt: replace(spec, max_bytes=11)}
    path = Path(fmt)
    try:
        formats.write_batch(path, pa.record_batch({"id": [12, 34, 56]}), fmt)
    except ConnectorError as error:
        assert error.code == "resource_limit" and not path.exists()
    else:
        raise AssertionError(fmt)
"""
    pytest.importorskip("openpyxl")
    pytest.importorskip("defusedxml")
    pytest.importorskip("fastavro")
    result = subprocess.run([sys.executable, "-IB", "-c", child], cwd=tmp_path,
                            env={"PATH": os.defpath, "TMPDIR": str(tmp_path)},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    assert result.returncode == 0
