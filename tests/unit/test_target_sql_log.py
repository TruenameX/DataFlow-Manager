"""Both PostgreSQL wire-protocol logging forms must be detected."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("_target_sql_log", Path(__file__).resolve().parents[1] / "target_sql_log.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_detects_simple_and_extended_sql_logs():
    assert module.has_sql_event(b"LOG: statement: SELECT 1\n")
    assert module.has_sql_event(b"LOG: execute <unnamed>: SELECT $1\n")
    assert module.has_sql_event(b"LOG: execute prepared_name: SELECT $1\n")
    assert not module.has_sql_event(b"LOG: connection authorized\n")
