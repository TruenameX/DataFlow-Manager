"""Bounded explicit-schema Parquet, CSV and JSONL files; UTF-8 only.

CSV: RFC4180 comma delimiter, quote/double-quote escaping, header required,
unquoted \\N is NULL, quoted \\N stays a string. JSONL dates/times are ISO8601,
decimals/UInt64 are strings to preserve exactness for external JSON consumers.
Incompatible rows fail the whole file. No sampled values enter metadata.
"""
from datetime import date, datetime, time
from decimal import Decimal
import json
from pathlib import Path
from uuid import UUID
from .sdk import ConnectorError


def _validate_batch(batch,format):
    import pyarrow as pa
    batch.validate(full=True)
    def schema_type(t):
        if pa.types.is_timestamp(t) and t.unit=='ns' and format!='parquet':raise ConnectorError('unsupported_operation')
        if pa.types.is_struct(t):
            for f in t:schema_type(f.type)
        if pa.types.is_list(t):schema_type(t.value_type)
    for f in batch.schema:schema_type(f.type)
    def check(value,field):
        if value is None:
            if not field.nullable:raise ConnectorError('conversion_error')
            return
        if pa.types.is_struct(field.type):
            for child in field.type:check(value[child.name],child)
        elif pa.types.is_list(field.type):
            for child in value:check(child,field.type.value_field)
    for row in batch.to_pylist():
        for field in batch.schema:check(row[field.name],field)
    return batch


def _json_value(value):
    if isinstance(value,(Decimal,UUID)):return str(value)
    if isinstance(value,(datetime,date,time)):return value.isoformat()
    if isinstance(value,bytes):raise ConnectorError('unsupported_operation')
    if isinstance(value,list):return [_json_value(v) for v in value]
    if isinstance(value,dict):return {k:_json_value(v) for k,v in value.items()}
    if type(value) is int and not -(2**53)<value<2**53:return str(value)
    return value


def write_batch(path,batch,format):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pyarrow.csv as pc
    import os
    if Path(path).exists():raise ConnectorError('object_exists')
    if batch.num_rows>10000 or batch.nbytes>8388608:raise ConnectorError('resource_limit')
    _validate_batch(batch,format)
    # Reserve with exclusive creation before writers reopen this private file.
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(descriptor)
    try:
        if format=='parquet':pq.write_table(pa.Table.from_batches([batch]),path,compression='snappy',version='2.6')
        elif format=='csv':
            # Arrow CSV writer's empty null representation is ambiguous with empty
            # strings for other consumers. Use explicit RFC4180 serialization.
            with open(path,'w',encoding='utf-8',newline='') as output:
                import csv
                def cell(v):
                    if v is None:return r'\N'
                    if isinstance(v,bytes):raise ConnectorError('unsupported_operation')
                    if isinstance(v,(dict,list)):raise ConnectorError('unsupported_operation')
                    text=str(_json_value(v))
                    if text==r'\N' or ',' in text or '"' in text or '\n' in text or '\r' in text or text=='':
                        return '"'+text.replace('"','""')+'"'
                    return text
                output.write(','.join('"'+n.replace('"','""')+'"' for n in batch.schema.names)+'\n')
                for row in batch.to_pylist():output.write(','.join(cell(row[n]) for n in batch.schema.names)+'\n')
        elif format=='jsonl':
            with open(path,'w',encoding='utf-8',newline='\n') as output:
                for row in batch.to_pylist():output.write(json.dumps(_json_value(row),ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
        else:raise ConnectorError('unsupported_operation')
    except ConnectorError:raise
    except Exception:raise ConnectorError('conversion_error') from None


def _json_typed(value,type):
    import pyarrow as pa
    if value is None:return None
    if pa.types.is_decimal(type):
        if not isinstance(value,(str,int,Decimal)) or isinstance(value,bool):raise ValueError
        return Decimal(value)
    if pa.types.is_integer(type):
        if isinstance(value,str):
            if not value or value.strip()!=value or value.lstrip('-').isdigit() is False:raise ValueError
            return int(value)
        if value.__class__ is not int:raise ValueError
    if pa.types.is_timestamp(type):
        if not isinstance(value,str):raise ValueError
        if type.unit=='ns':raise ConnectorError('unsupported_operation')
        import re
        fraction=re.search(r'\.(\d+)',value)
        precision={'s':0,'ms':3,'us':6}[type.unit]
        if fraction and len(fraction[1].rstrip('0'))>precision:raise ConnectorError('conversion_error')
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if bool(type.tz)!=(parsed.tzinfo is not None):raise ValueError
        return parsed
    if pa.types.is_date(type):return date.fromisoformat(value)
    if pa.types.is_time(type):return time.fromisoformat(value)
    if pa.types.is_list(type):return [_json_typed(v,type.value_type) for v in value]
    if pa.types.is_struct(type):return {f.name:_json_typed(value[f.name],f.type) for f in type}
    return value


def read_batches(path,format,schema,*,batch_rows=10000):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import pyarrow.csv as pc
    if not 1<=batch_rows<=10000 or Path(path).stat().st_size>268435456:raise ConnectorError('resource_limit')
    try:
        if format=='parquet':
            file=pq.ParquetFile(path)
            if not file.schema_arrow.equals(schema,check_metadata=False):raise ConnectorError('schema_drift')
            for batch in file.iter_batches(batch_size=batch_rows):yield _validate_batch(batch,format)
        elif format=='csv':
            options=pc.ConvertOptions(column_types={f.name:f.type for f in schema},
                null_values=[r'\N'],strings_can_be_null=True,quoted_strings_can_be_null=False,
                timestamp_parsers=[pc.ISO8601])
            with pc.open_csv(path,read_options=pc.ReadOptions(block_size=1048576,encoding='utf8'),convert_options=options) as stream:
                if stream.schema.names!=schema.names:raise ConnectorError('schema_drift')
                for batch in stream:
                    batch=pa.RecordBatch.from_arrays(batch.columns,schema=schema)
                    for start in range(0,batch.num_rows,batch_rows):yield _validate_batch(batch.slice(start,batch_rows),format)
        elif format=='jsonl':
            with open(path,encoding='utf-8') as source:
                rows=[]
                while True:
                    line=source.readline(262146)
                    if not line:break
                    if len(line.encode())>262144:raise ConnectorError('resource_limit')
                    # Decimal is preserved from a raw JSON number, never via float.
                    row=json.loads(line,parse_float=Decimal,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
                    if not isinstance(row,dict) or set(row)!=set(schema.names):raise ConnectorError('schema_drift')
                    rows.append({f.name:_json_typed(row[f.name],f.type) for f in schema})
                    if len(rows)>=batch_rows:yield _validate_batch(pa.RecordBatch.from_pylist(rows,schema=schema),format);rows=[]
                if rows:yield _validate_batch(pa.RecordBatch.from_pylist(rows,schema=schema),format)
        else:raise ConnectorError('unsupported_operation')
    except ConnectorError:raise
    except Exception:raise ConnectorError('conversion_error') from None


def infer_schema(path,format,*,explicit_data_read=False,sample_bytes=65536):
    """Explicit bounded sampling returns schema + warning, never sampled rows."""
    import pyarrow as pa
    import pyarrow.csv as pc
    import pyarrow.json as pj
    import pyarrow.parquet as pq
    if format=='parquet':return pq.read_schema(path),'structural_parquet_metadata'
    if not explicit_data_read:raise ConnectorError('write_forbidden')
    if not 1<=sample_bytes<=65536:raise ConnectorError('resource_limit')
    with open(path,'rb') as stream:sample=stream.read(sample_bytes)
    return infer_sample(sample,format,explicit_data_read=explicit_data_read)


def infer_sample(sample,format,*,explicit_data_read=False):
    import pyarrow as pa
    import pyarrow.csv as pc
    import pyarrow.json as pj
    if not explicit_data_read:raise ConnectorError('write_forbidden')
    if type(sample) is not bytes or len(sample)>65536:raise ConnectorError('resource_limit')
    # Drop a possibly incomplete final record. CSV with multiline quoted values
    # can fail inference; caller supplies an explicit schema in that case.
    sample=sample[:sample.rfind(b'\n')+1]
    try:
        if format=='csv':schema=pc.read_csv(pa.BufferReader(sample)).schema
        elif format=='jsonl':schema=pj.read_json(pa.BufferReader(sample)).schema
        else:raise ConnectorError('unsupported_operation')
        return schema,'sampled_schema_may_not_describe_entire_dataset'
    except ConnectorError:raise
    except Exception:raise ConnectorError('conversion_error') from None
