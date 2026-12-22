"""Iceberg v2 Source. Metadata is untrusted. Only the local transport opens files."""
from datetime import datetime, timezone
from hashlib import sha256
import re
from uuid import UUID

from .datasets import DatasetIdentity
from .file_dataset import require
from .iceberg_io import LocalFileIO, decode
from .metadata import fingerprint
from .sdk import ConnectorError

TYPES = {'long':'bigint','int':'integer','date':'date','string':'text','boolean':'boolean'}
PROFILE = 'local-iceberg-v2/1'


def driver():
    try:
        import pyiceberg
        from pyiceberg.table.metadata import TableMetadataUtil
        require(pyiceberg.__version__ == '0.12.0', 'driver_unavailable')
        return TableMetadataUtil
    except ImportError:
        raise ConnectorError('driver_unavailable') from None


def columns(schema):
    fields = schema['fields']
    require(0 < len(fields) <= 128 and len({c['name'] for c in fields}) == len(fields))
    require(len({c['id'] for c in fields}) == len(fields))
    result = []
    for pos, c in enumerate(fields, 1):
        field = c['id']
        require(type(field) is int and 0 < field < 2**31 and type(c['required']) is bool)
        require(0 < len(c['name']) <= 255 and c['name'].isprintable())
        native = c['type']
        require(type(native) is str and not {'initial-default','write-default'} & c.keys(), 'unsupported_operation')
        dtype = TYPES.get(native)
        if match := re.fullmatch(r'decimal\((\d+),\s*(\d+)\)', native):
            precision, scale = map(int, match.groups())
            require(1 <= precision <= 38 and 0 <= scale <= min(precision,12), 'unsupported_operation')
            dtype = f'numeric({precision},{scale})'
        require(dtype, 'unsupported_operation')
        result.append(dict(id='f_'+sha256(str(field).encode()).hexdigest()[:24], name=c['name'],
                           ordinal=pos, native_type=native, data_type=dtype, nullable=not c['required'],
                           has_default=False, identity='', generated=''))
    return result


def timestamp_ms(value):
    require(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,3})?Z', value))
    dt = datetime.fromisoformat(value) - datetime(1970,1,1,tzinfo=timezone.utc)
    return dt.days * 86400000 + dt.seconds * 1000 + dt.microseconds // 1000


def resolve(raw, model, requested, utc):
    snapshots = raw.get('snapshots', [])
    require(len(snapshots) <= 250 and not (requested and utc))
    ids = set()
    sequences = {}
    require(type(raw.get('last-sequence-number')) is int)
    require(raw.get('current-snapshot-id') is None or type(raw.get('current-snapshot-id')) is int)
    for item in snapshots:
        sid = item['snapshot-id']
        require(type(sid) is int and 0 < sid < 2**63 and sid not in ids)
        ids.add(sid)
        require(type(item['sequence-number']) is int and 0 <= item['sequence-number'] <= raw['last-sequence-number'] < 2**63)
        require(type(item['timestamp-ms']) is int and 0 <= item['timestamp-ms'] < 253402300800000)
        parent = item.get('parent-snapshot-id')
        require(parent is None or type(parent) is int and 0 < parent < 2**63 and parent != sid)
        require(type(item.get('schema-id')) is int and 0 <= item['schema-id'] < 2**31, 'unsupported_operation')
        sequences[sid] = item['sequence-number']
    for item in snapshots:
        parent = item.get('parent-snapshot-id')
        if parent in sequences:
            require(sequences[parent] < item['sequence-number'])
    require(set(raw.get('refs',{})) <= {'main'}, 'unsupported_operation')
    current = model.current_snapshot_id
    require(current in ids or (current is None and not ids))
    if 'main' in raw.get('refs', {}):
        main = raw['refs']['main']
        require(main['type']=='branch' and main['snapshot-id']==current)
    sid = current
    if requested:
        require(re.fullmatch('[1-9][0-9]{0,18}', requested))
        sid = int(requested)
    if utc:
        at = timestamp_ms(utc)
        log = raw.get('snapshot-log', [])
        require(log and log[-1]['snapshot-id']==current, 'schema_drift')
        previous = -1
        sid = None
        for record in log:
            when = record['timestamp-ms']
            require(type(when) is int and previous < when < 2**53 and type(record['snapshot-id']) is int)
            previous = when
            if when <= at:
                sid = record['snapshot-id']
        require(sid is not None, 'schema_drift')
    if sid is None:
        return None
    require(sid in ids, 'schema_drift')
    snapshot = model.snapshot_by_id(sid)
    require(snapshot is not None and snapshot.schema_id is not None, 'unsupported_operation')
    return snapshot


def active_files(io, snapshot, specs):
    if snapshot is None:
        return None, []
    listing = io.relative(snapshot.manifest_list, 'metadata')
    header, manifests = io.avro(listing)
    require(int(header['snapshot-id']) == snapshot.snapshot_id and
            int(header['sequence-number']) == snapshot.sequence_number)
    summary = []
    for manifest in manifests:
        require(manifest['content'] == 0 and not manifest.get('key_metadata'), 'unsupported_operation')
        spec = manifest['partition_spec_id']
        require(type(spec) is int and type(manifest['content']) is int)
        require(spec in specs and 0 <= manifest['sequence_number'] <= snapshot.sequence_number)
        path = io.relative(manifest['manifest_path'], 'metadata')
        header, entries = io.avro(path)
        require(manifest['manifest_length']==io.controls[path][0]['size'])
        require(header.get('content')=='data' and int(header['partition-spec-id'])==spec, 'unsupported_operation')
        require(decode(header['partition-spec'])==specs[spec]['fields'])
        counts = [0,0,0]
        for entry in entries:
            status = entry['status']
            require(type(status) is int and status in (0,1,2))
            counts[status] += 1
            if status == 2:
                continue
            data = entry['data_file']
            require(type(data['content']) is int and data['content']==0 and data['file_format']=='PARQUET' and not data.get('key_metadata')
                    and not data.get('equality_ids'), 'unsupported_operation')
            require(len(data['partition'])==len(specs[spec]['fields']))
            io.add(io.relative(data['file_path'], 'data'), data['file_size_in_bytes'], data['record_count'], spec)
        for actual, name in zip(counts, ('existing','added','deleted')):
            require(manifest[name+'_files_count']==actual)
        summary.append(dict(path=path,spec_id=spec,existing=counts[0],added=counts[1],deleted=counts[2]))
    return listing, summary


def build(storage, params):
    util = driver()
    key = params['metadata']
    io = LocalFileIO(storage, key)
    raw = decode(io.read(key))
    if params.get('registered_hash'):
        require(io.controls[key][1]==params['registered_hash'], 'schema_drift')
    require('table-uuid' in raw and type(raw.get('current-schema-id')) is int)
    require(type(raw['format-version']) is int and raw['format-version']==2 and raw['location']==io.uri, 'unsupported_operation')
    require(not raw.get('encryption-keys') and not any(
        re.search('py-io|file.?io|endpoint|auth|secret|token|password|credential|catalog|^io[.]|^s3[.]|^fs[.]|location-provider',
                  k, re.I) for k in raw.get('properties', {})), 'unsupported_operation')
    require(len(raw['schemas']) <= 64 and len(raw['partition-specs']) <= 64, 'resource_limit')
    schemas = {s['schema-id']:s for s in raw['schemas']}
    specs = {s['spec-id']:s for s in raw['partition-specs']}
    require(len(schemas)==len(raw['schemas']) and len(specs)==len(raw['partition-specs']))
    require(all(type(i) is int and 0 <= i < 2**31 for i in [*schemas,*specs]))
    fields = set()
    history = []
    for s in schemas.values():
        columns(s)
        fields.update(c['id'] for c in s['fields'])
        history.append(dict(id=s['schema-id'],fields=[{k:c[k] for k in ('id','type','name','required')} for c in s['fields']]))
    for spec in specs.values():
        require(len(spec['fields']) <= 8)
        for f in spec['fields']:
            require(f['transform']=='identity' and f['source-id'] in fields, 'unsupported_operation')
            require(set(f)=={'name','source-id','field-id','transform'} and type(f['field-id']) is int
                    and 1000 <= f['field-id'] < 2**31 and f['name'].isprintable())
        require(set(spec)=={'spec-id','fields'})
    require(raw['current-schema-id'] in schemas and raw['default-spec-id'] in specs)
    model = util.parse_obj(raw)
    snapshot = resolve(raw, model, params.get('snapshot'), params.get('utc'))
    schema = schemas[snapshot.schema_id if snapshot else model.current_schema_id]
    # All physical fields must be explainable by a schema at or before this snapshot.
    io.schemas = [frozenset(c['id'] for c in s['fields']) for s in schemas.values()
                  if s['schema-id'] <= schema['schema-id']]
    listing, manifests = active_files(io, snapshot, specs)
    io.verify()
    snapshots = [dict(id=str(s.snapshot_id), parent=str(s.parent_snapshot_id) if s.parent_snapshot_id is not None else None,
                      schema_id=s.schema_id, sequence=str(s.sequence_number), time=s.timestamp_ms,
                      operation=s.summary.operation.value if s.summary else None) for s in model.snapshots]
    pin = dict(profile=PROFILE, metadata=key, table_uuid=str(model.table_uuid),
               snapshot=str(snapshot.snapshot_id) if snapshot else None, schema_id=schema['schema-id'],
               metadata_hash=io.controls[key][1], plan_hash=fingerprint([model.current_schema_id,schema["schema-id"],snapshot.snapshot_id if snapshot else None,io.controls,io.data]),
               files=len(io.data), bytes=io.total)
    if params.get("plan_hash"):
        require(pin["plan_hash"]==params["plan_hash"], "schema_drift")
    if params.get('expected'):
        require(params['expected']==pin, 'schema_drift')
    view = dict(pin=pin, current=str(model.current_snapshot_id) if model.current_snapshot_id else None,
                location=io.folder, format_version=2, snapshots=snapshots, schemas=history,
                specs=list(specs.values()), manifest_list=listing, manifests=manifests,
                declared_rows=str(sum(int(d['rows']) for d in io.data.values())),
                active=[dict(path=k,bytes=d['info']['size'],rows=d['rows'],spec_id=d['spec_id'],
                             identity=fingerprint(d)) for k,d in io.data.items()])
    return io, schema, view


def plan(storage, params):
    try:
        return build(storage, params)
    except ConnectorError:
        raise
    except Exception:
        raise ConnectorError('invalid_configuration') from None


def validate(pin):
    require(set(pin)=={'profile','metadata','table_uuid','snapshot','schema_id','metadata_hash','plan_hash','files','bytes'})
    require(pin['profile']==PROFILE and str(UUID(pin['table_uuid']))==pin['table_uuid'])
    require(pin['snapshot'] is None or re.fullmatch('[1-9][0-9]{0,18}',pin['snapshot']))
    require(all(re.fullmatch('[0-9a-f]{64}',pin[k]) for k in ('metadata_hash','plan_hash')))
    require(all(type(pin[k]) is int and 0<=pin[k]<=limit for k,limit in [('files',250),('bytes',512*1024**2),('schema_id',2**31-1)]))
    from .storage import parts
    parts(pin['metadata'])


def verify(storage, binding, target=False):
    require(not target and binding['connector_id']=='local_fs' and binding['kind']=='object','write_forbidden')
    pin = binding['file_spec']['lakehouse_spec']
    validate(pin)
    io, schema, view = plan(storage, {**pin,'expected':pin})
    require(binding['columns']==columns(schema) and binding['structure_digest']==fingerprint([pin,binding['columns']]),'schema_drift')
    return io, schema, view


def batches(io, schema, check, batch_size, stats=None):
    import pyarrow as pa
    from .formats import _parquet, MAX_BATCH, MAX_RECORD
    from .storage import MAX_TOTAL
    expanded = 0
    from .metadata import file_schema
    expected = file_schema(columns(schema))
    for path, item in io.data.items():
        check()
        with io.storage.stream(path,item['info']) as stream:
            if stats is not None:
                stats['files_read'] += 1
                stats['bytes_read'] += item['info']['size']
            file = _parquet(stream)
            require(file.metadata.num_rows==int(item['rows']) and len(file.schema_arrow)<=128, 'schema_drift')
            ids = {}
            for pos, field in enumerate(file.schema_arrow):
                require(not pa.types.is_nested(field.type), 'unsupported_operation')
                raw = (field.metadata or {}).get(b'PARQUET:field_id',b'')
                require(re.fullmatch(b'[1-9][0-9]{0,9}', raw) and int(raw) not in ids, 'schema_drift')
                ids[int(raw)] = pos
            require(set(ids) in io.schemas, 'schema_drift')
            mapping = []
            for c, target in zip(schema['fields'], expected):
                index = ids.get(c['id'])
                require(index is not None or target.nullable, 'schema_drift')
                if index is not None:
                    typ = file.schema_arrow[index].type
                    require(typ==target.type or (pa.types.is_large_string(typ) and pa.types.is_string(target.type))
                            or (pa.types.is_int32(typ) and pa.types.is_int64(target.type))
                            or (pa.types.is_decimal128(typ) and pa.types.is_decimal128(target.type)
                                and typ.scale==target.type.scale and typ.precision<=target.type.precision), 'schema_drift')
                mapping.append(index)
            for batch in file.iter_batches(batch_size=min(128,batch_size),use_threads=False):
                check()
                batch.validate(full=True)
                expanded += batch.nbytes
                require(expanded <= MAX_TOTAL and batch.nbytes <= MAX_BATCH, 'resource_limit')
                require(all(batch.slice(i,1).nbytes <= MAX_RECORD for i in range(batch.num_rows)), 'resource_limit')
                data = {}
                for index, field in zip(mapping, expected):
                    array = batch.column(index) if index is not None else pa.nulls(batch.num_rows)
                    require(field.nullable or not array.null_count, 'schema_drift')
                    data[field.name] = array.to_pylist()
                yield [dict(zip(data, row)) for row in zip(*data.values())]
    io.verify()


def operation(source, storage, params):
    io, schema, view = plan(storage, params)
    pin = view['pin']
    if params['action']=='inspect':
        return view
    if params['action']=='preview':
        from .worker import bounded_json
        rows = []
        for batch in batches(io,schema,lambda:None,20):
            rows.extend({k:None if v is None else str(v) for k,v in row.items()} for row in batch[:20-len(rows)])
            if len(rows)>=20:
                break
        require(len(bounded_json(rows,65536))<=65536,'resource_limit')
        io.verify()
        return dict(rows=rows,pin=pin)
    cols = columns(schema)
    path = [['iceberg',pin['table_uuid']],['selection',fingerprint(pin)]]
    identity = DatasetIdentity(UUID(str(source['id'])),'local_fs',tuple(map(tuple,path)),'object')
    view.update(namespace=params['namespace'],action=params['action'])
    obj = dict(connector_id='local_fs',dataset_id=identity.id,path=path,name=params['name'],kind='object',
               columns=cols,unique_keys=[],has_checks=False,format='parquet',
               file_spec=dict(lakehouse_spec=pin,options={},partition_filters={}),
               native_metadata=dict(iceberg=view), structure_digest=fingerprint([pin,cols]))
    return dict(format_version=2,server_version='Iceberg v2',scope=[params['namespace']],
                completeness='visible_only',objects=[obj],connector_id='local_fs')
