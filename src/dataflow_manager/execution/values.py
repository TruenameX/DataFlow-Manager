"""Exact bounded batch values; no row values appear in raised diagnostics."""
from datetime import date,datetime,timezone
from decimal import Decimal,InvalidOperation,localcontext
import re
from dataflow_manager.pipelines.types import parse_type,INT_BITS
from .domain import ExecutionError


def bounded(row,limits,*,ascii_text=False):
    size=0
    for value in row:
        if isinstance(value,str):
            if ascii_text and not value.isascii():raise ExecutionError('unsupported_profile')
            size+=len(value.encode('utf-8'))
        elif isinstance(value,Decimal):
            if not value.is_finite():raise ExecutionError('conversion_error')
            size+=len(str(value))
        elif value is None:size+=1
        elif type(value) is bool:size+=1
        elif type(value) is int:size+=8
        elif isinstance(value,(date,datetime)):size+=32
        else:raise ExecutionError('unsupported_profile')
        if size>limits.row_bytes:raise ExecutionError('row_limit')
    return size


def to_local(row,schemas,*,numeric_text=False):
    result=[]
    for value,column in zip(row,schemas):
        if isinstance(value,datetime) and value.tzinfo is not None:value=value.astimezone(timezone.utc).replace(tzinfo=None)
        if numeric_text and isinstance(value,Decimal):
            # Decimal.normalize() applies the ambient precision and can round
            # unconstrained PostgreSQL numeric. Canonicalize text, not value.
            text=format(value,'f') if value else '0'
            value=text.rstrip('0').rstrip('.') if '.' in text else text
        result.append(value)
    return tuple(result)


def target_value(value,column):
    t=parse_type(column['data_type'])
    if value is None:
        if not column['nullable']:raise ExecutionError('conversion_error')
        return None
    try:
        if t.base=='numeric':
            if type(value) is float:raise ValueError
            if isinstance(value,str) and not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',value):raise ValueError
            d=Decimal(value) if not isinstance(value,Decimal) else value
            if not d.is_finite():raise ValueError
            if t.precision is not None:
                with localcontext() as ctx:
                    ctx.prec=100
                    quantum=Decimal(1).scaleb(-t.scale)
                    if d.quantize(quantum)!=d or abs(d)>=Decimal(10)**(t.precision-t.scale):raise ValueError
            native=column.get('native_type','')
            integer=re.fullmatch(r'(u?int)(8|16|32|64|128|256)',native,re.IGNORECASE)
            if integer:
                bits=int(integer[2]);unsigned=integer[1].lower().startswith('u')
                if d!=d.to_integral_value() or not (0 if unsigned else -2**(bits-1))<=d<(2**bits if unsigned else 2**(bits-1)):raise ValueError
            return d
        if t.base in INT_BITS:
            if isinstance(value,Decimal) and value.is_finite() and value==value.to_integral_value():value=int(value)
            elif isinstance(value,str) and re.fullmatch(r'[+-]?[0-9]+',value):value=int(value)
            if type(value) is not int or not -(2**(INT_BITS[t.base]-1))<=value<2**(INT_BITS[t.base]-1):raise ValueError
            integer=re.fullmatch(r'(u?int)(8|16|32|64|128|256)',column.get('native_type',''),re.IGNORECASE)
            if integer:
                bits=int(integer[2]);unsigned=integer[1].lower().startswith('u')
                if not (0 if unsigned else -2**(bits-1))<=value<(2**bits if unsigned else 2**(bits-1)):raise ValueError
        elif t.base in ('text','character varying'):
            if type(value) is bool:value='true' if value else 'false'
            elif type(value) is int:value=str(value)
            elif isinstance(value,Decimal):value=format(value,'f')
            if type(value) is not str or '\x00' in value or t.length is not None and len(value)>t.length:raise ValueError
        elif t.base=='boolean':
            if type(value) is not bool:raise ValueError
        elif t.base.startswith('timestamp'):
            if not isinstance(value,datetime):raise ValueError
            if t.base=='timestamp with time zone':value=value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
            elif value.tzinfo is not None:raise ValueError
            if t.precision is not None and value.microsecond%(10**(6-t.precision)):raise ValueError
            native=column.get('native_type','')
            native_timestamp=re.fullmatch(r'timestamp\[(s|ms|us|ns)(?:, tz=([^\]]+))?\]',native)
            if native_timestamp:
                precision={'s':0,'ms':3,'us':6,'ns':9}[native_timestamp[1]]
                if precision<6 and value.microsecond%(10**(6-precision)):raise ValueError
                if bool(native_timestamp[2])!=(t.base=='timestamp with time zone'):raise ValueError
        elif t.base=='date':
            if type(value) is not date:raise ValueError
        else:raise ValueError
        return value
    except (ValueError,TypeError,InvalidOperation,OverflowError):raise ExecutionError('conversion_error') from None
