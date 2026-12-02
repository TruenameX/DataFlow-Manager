import importlib.util
from pathlib import Path
import struct
import pytest

spec = importlib.util.spec_from_file_location("_dfm_frontend_frames", Path(__file__).resolve().parents[1] / "postgres_frontend_frames.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.mark.parametrize("kind", [b"Q", b"P", b"B", b"E"])
def test_partial_sql_frame_is_recorded_before_forward_and_rejected_on_eof(kind):
    observed = []
    parser = module.FrontendFrames(observed.append)
    parser.feed(struct.pack("!II", 8, 196608))
    parser.feed(kind)
    assert observed == [kind.decode()]
    with pytest.raises(ValueError, match="PROTOCOL_TRUNCATED"):
        parser.finish()


def test_fragmented_frontend_frames_are_counted_once():
    observed = []
    parser = module.FrontendFrames(observed.append)
    wire = struct.pack("!II", 8, 196608) + b"p" + struct.pack("!I", 6) + b"xx" + b"X" + struct.pack("!I", 4)
    for byte in wire:
        parser.feed(bytes([byte]))
    parser.finish()
    assert observed == ["p", "X"]
