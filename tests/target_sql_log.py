"""Detect PostgreSQL simple and extended SQL execution in server log bytes."""
import re
from uuid import uuid4

import psycopg

_SQL_EVENT = re.compile(rb"\b(?:statement:|execute(?:[ \t]+[^\r\n:]+)?:)", re.IGNORECASE)
_SIMPLE = re.compile(rb"\bstatement:", re.IGNORECASE)
_EXTENDED = re.compile(rb"\bexecute(?:[ \t]+[^\r\n:]+)?:", re.IGNORECASE)


def has_sql_event(data: bytes) -> bool:
    return _SQL_EVENT.search(data) is not None


def verify_logging_controls(connection, read_since, offset):
    """Check simple and extended protocol logs before starting no-SQL window.

    read_since(offset) returns bytes without exposing log content. The unique
    markers are synthetic SQL comments, not credentials or bind parameters.
    """
    marker = "dfm_simple_control_" + uuid4().hex
    with psycopg.ClientCursor(connection) as cursor:
        cursor.execute("SELECT 1 /* " + marker + " */")
    simple = read_since(offset)
    if marker.encode() not in simple or not _SIMPLE.search(simple):
        raise RuntimeError("SIMPLE_LOG_CONTROL_FAILED")
    offset += len(simple)
    marker = "dfm_extended_control_" + uuid4().hex
    connection.execute("SELECT %s /* " + marker + " */", (1,))
    extended = read_since(offset)
    if marker.encode() not in extended or not _EXTENDED.search(extended):
        raise RuntimeError("EXTENDED_LOG_CONTROL_FAILED")
    return offset + len(extended)
