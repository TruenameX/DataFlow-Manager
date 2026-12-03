"""Pipeline design only: no connections, SQL execution or ETL runtime."""
from .definition import DefinitionError, parse_definition
from .registry import registry_data
from .validation import validate_definition
from .planning import logical_plan
from .compiler import sql_preview

__all__=['DefinitionError','parse_definition','registry_data','validate_definition','logical_plan','sql_preview']
