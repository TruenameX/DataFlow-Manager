"""Compatibility import for the PostgreSQL reference adapter."""
import sys
from dataflow_manager.connectors.postgresql import execution as _adapter
sys.modules[__name__] = _adapter
