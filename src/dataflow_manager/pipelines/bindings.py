"""Server-owned structural excerpts from saved catalogs. No outbound connections."""
from copy import deepcopy
from hashlib import sha256
import json
from datetime import timezone
from uuid import UUID

from sqlalchemy import select, text

from dataflow_manager.db.models import DataSource, MetadataSnapshot
from dataflow_manager.services.sources import ServiceError


def timestamp(value):
    return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


def excerpt(source_id, revision, snapshot_id, index, obj):
    """Allowlist only structure. Never include SQL, comments, or credentials."""
    if obj.get('connector_id') in ('clickhouse','s3','local_fs','sftp','hdfs','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks'):
        from dataflow_manager.connectors.metadata import binding
        return binding(source_id,revision,snapshot_id,index,obj)
    columns = [{'id': f"c{c['ordinal']}", 'name': c['name'], 'data_type': c['data_type'],
                'nullable': c['nullable'], 'has_default': c.get('default') is not None,
                'identity': c.get('identity', ''), 'generated': c.get('generated', '')}
               for c in obj.get('columns', [])]
    if len(columns) > 1600 or obj.get('kind') not in ('table','partitioned_table','view','materialized_view'):
        raise ServiceError('binding_unavailable')
    ids = {c['name']: c['id'] for c in columns}
    keys = []
    for key in obj.get('constraints', []):
        names = key.get('column_names', [])
        if key.get('type') in ('p','u') and names and all(n in ids for n in names):
            keys.append({'name': key['name'], 'columns': [ids[n] for n in names],
                         'validated': key.get('validated', False), 'deferrable': key.get('deferrable', False)})
    return {'source_id':str(source_id), 'source_revision':timestamp(revision),
            'snapshot_id':str(snapshot_id), 'object_index':index,
            'schema':obj['schema'], 'name':obj['name'], 'kind':obj['kind'],
            'columns':columns, 'unique_keys':keys,
            'has_checks':any(c.get('type') in ('c','f','x') for c in obj.get('constraints', [])),
            'constraints_fingerprint':sha256(json.dumps(
                {'constraints':obj.get('constraints',[]),'indexes':obj.get('indexes',[])},
                ensure_ascii=True,sort_keys=True,separators=(',',':')).encode()).hexdigest()}


def structural(binding):
    if binding.get('format_version')==2:
        return {k:binding.get(k) for k in ('connector_id','dataset_id','path','kind','columns','structure_digest','format','storage_model','native_engine')}
    return {k: binding.get(k) for k in ('schema','name','kind','columns','unique_keys','has_checks','constraints_fingerprint')}


def issue(node, code, message, severity='ERROR'):
    return {'severity':severity, 'code':code, 'message':message, 'node_id':node}


class BindingRepository:
    def __init__(self, repo, *, lock=False):
        self.repo = repo
        self.lock = lock
        self._sources = {}
        self._latest = {}
        self._objects = {}

    def resolve(self, source_id, snapshot_id, object_index):
        def read(session):
            return session.execute(select(MetadataSnapshot.source_id, MetadataSnapshot.source_revision,
                MetadataSnapshot.payload['objects'][object_index]).where(MetadataSnapshot.id == snapshot_id)).first()
        row = self.repo._run(read)
        if row is None or row[0] != source_id or row[2] is None:
            raise ServiceError('binding_unavailable')
        return excerpt(source_id, row[1], snapshot_id, object_index, row[2])

    def canonicalize(self, raw, previous=None, *, imported=False, remaps=()):
        value = deepcopy(raw)
        old = {n['id']:n.get('config',{}).get('binding') for n in (previous or {}).get('nodes',[])}
        mapping = {r['node_id']:r for r in remaps}
        for node in value.get('nodes', []):
            if not isinstance(node, dict) or node.get('type') not in ('Source','Mapping','Target'):
                continue
            config = node.get('config', {})
            if not isinstance(config, dict):
                continue
            binding = config.get('binding')
            if imported:
                ref = mapping.get(node.get('id'))
                if ref is None:
                    config['binding'] = None
                    continue
                binding = ref
            if not binding:
                continue
            if not imported and old.get(node.get('id')) == binding:
                # Exact server-stored excerpt is reproducible after snapshot retention.
                continue
            try:
                source, snapshot = UUID(binding['source_id']), UUID(binding['snapshot_id'])
                index = binding['object_index']
                if (source.version != 4 or snapshot.version != 4 or type(index) is not int
                        or not 0 <= index <= 4999):
                    raise ValueError
            except (KeyError, TypeError, ValueError, AttributeError):
                raise ServiceError('binding_unavailable') from None
            config['binding'] = self.resolve(source, snapshot, index)
        return value

    def current_issues(self, definition):
        results = []
        identifiers = sorted({UUID(n['config']['binding']['source_id']) for n in definition.get('nodes', [])
                              if n.get('config',{}).get('binding')}, key=str)
        missing = [v for v in identifiers if v not in self._sources]
        if missing:
            statement = select(DataSource.id,DataSource.updated_at).where(DataSource.id.in_(missing)).order_by(DataSource.id)
            if self.lock:
                # Prevent a concurrent source PATCH/DELETE between validation and commit.
                statement = statement.with_for_update(read=True)
            rows = self.repo._run(lambda s:list(s.execute(statement)))
            self._sources.update({v:None for v in missing})
            self._sources.update(dict(rows))
        for node in definition.get('nodes', []):
            binding = node.get('config', {}).get('binding')
            if node.get('type') not in ('Source','Mapping','Target') or not binding:
                continue
            source = UUID(binding['source_id'])
            revision = self._sources[source]
            if revision is None:
                results.append(issue(node['id'], 'SOURCE_DELETED', 'Зарегистрированный источник удалён'))
                continue
            if timestamp(revision) != binding['source_revision']:
                results.append(issue(node['id'], 'SOURCE_REVISION_CHANGED', 'Конфигурация источника изменена; требуется явная перепривязка'))
                continue
            if binding.get('format_version')==2:
                # Generic native hierarchies have no SQL schema scope. Compare
                # the latest available dataset with the same stable identity.
                rows=self.repo._run(lambda s:list(s.execute(select(MetadataSnapshot.id,MetadataSnapshot.source_revision,
                    MetadataSnapshot.payload).where(MetadataSnapshot.source_id==source).order_by(MetadataSnapshot.collected_at.desc()).limit(20))))
                found=None
                for sid,rev,payload in rows:
                    found=next(((sid,rev,i,obj) for i,obj in enumerate(payload.get('objects',[])) if obj.get('dataset_id')==binding['dataset_id']),None)
                    if found:break
                if found is None:
                    results.append(issue(node['id'],'SNAPSHOT_RETAINED','Сохранённая структура Dataset; видимость актуального объекта неизвестна','WARNING'))
                elif structural(excerpt(source,found[1],found[0],found[2],found[3]))!=structural(binding):
                    results.append(issue(node['id'],'METADATA_CHANGED','Структура Dataset изменилась; требуется явная перепривязка'))
                continue
            if source not in self._latest:
                # Catalog bounded by metadata collector; read once for every source.
                self._latest[source] = self.repo._run(lambda s:s.execute(select(MetadataSnapshot.id,
                    MetadataSnapshot.source_revision, MetadataSnapshot.scope,
                    MetadataSnapshot.payload['completeness'],MetadataSnapshot.payload['absence_proof'])
                    .where(MetadataSnapshot.source_id==source)
                    .order_by(MetadataSnapshot.collected_at.desc(),MetadataSnapshot.id.desc()).limit(1)).first())
            latest = self._latest[source]
            if latest is None:
                results.append(issue(node['id'], 'SNAPSHOT_RETAINED', 'Используется сохранённая структура; актуальный снимок недоступен', 'WARNING'))
                continue
            if timestamp(latest[1]) != binding['source_revision']:
                results.append(issue(node['id'], 'METADATA_STALE', 'Актуальный снимок относится к другой конфигурации'))
                continue
            if binding['schema'] not in latest[2]:
                results.append(issue(node['id'], 'UNKNOWN_SCOPE', 'Новый снимок не покрывает выбранную схему', 'WARNING'))
                continue
            lookup = (str(latest[0]),binding['schema'],binding['name'],binding['kind'])
            if lookup not in self._objects:
                statement = text('''SELECT (o.ordinality-1)::integer AS object_index,o.value AS object
                    FROM public.metadata_snapshots s,
                    LATERAL jsonb_array_elements(s.payload->'objects') WITH ORDINALITY AS o(value,ordinality)
                    WHERE s.id=:snapshot AND o.value->>'schema'=:schema
                    AND o.value->>'name'=:name AND o.value->>'kind'=:kind LIMIT 2''')
                self._objects[lookup] = self.repo._run(lambda s:list(s.execute(statement,
                    {'snapshot':latest[0],'schema':binding['schema'],'name':binding['name'],'kind':binding['kind']})))
            found = self._objects[lookup]
            if not found:
                proven = {'schema':binding['schema'],'kind':binding['kind']} in (latest[4] or [])
                results.append(issue(node['id'], 'OBJECT_MISSING' if proven else 'UNKNOWN_VISIBILITY',
                    'Объект отсутствует в полном снимке' if proven else 'Наличие объекта не подтверждено доступными метаданными',
                    'ERROR' if proven else 'WARNING'))
                continue
            i,obj = found[0]
            if obj.get('columns_complete') is False:
                results.append(issue(node['id'], 'METADATA_INCOMPLETE', 'Полный состав атрибутов объекта недоступен'))
            current = excerpt(source, latest[1], latest[0], i, obj)
            if structural(current) != structural(binding):
                results.append(issue(node['id'], 'METADATA_CHANGED', 'Структура объекта изменилась; требуется явная перепривязка'))
            elif str(latest[0]) != binding['snapshot_id']:
                results.append(issue(node['id'], 'NEWER_SNAPSHOT_AVAILABLE', 'Доступен новый снимок с той же структурой', 'WARNING'))
            if latest[3] != 'complete':
                results.append(issue(node['id'], 'PARTIAL_METADATA', 'Полнота доступных метаданных ограничена', 'WARNING'))
        return results
