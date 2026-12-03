"""Catalog repository in the existing caller-owned UoW."""
from uuid import uuid4
from datetime import timezone

from sqlalchemy import select, func, text, delete
from sqlalchemy.orm import defer

from dataflow_manager.db.models import DataSource, MetadataSnapshot
from dataflow_manager.services.sources import ServiceError


def summary(item, revision):
    return {'id':str(item.id),'source_id':str(item.source_id),
            'source_revision':item.source_revision.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ'),
            'collected_at':item.collected_at.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ'),
            'server_version':item.server_version,'format_version':item.format_version,
            'scope':item.scope,'completeness':item.completeness,
            'stale':item.source_revision != revision}


class MetadataRepository:
    def __init__(self, source_repo):
        self.repo = source_repo

    def publish(self, source_id, revision, payload):
        source = self.repo._get_for_update(source_id)
        if source is None:
            raise ServiceError('source_not_found')
        if source.updated_at != revision:
            raise ServiceError('metadata_conflict')
        def save(session):
            count = session.scalar(select(func.count()).select_from(MetadataSnapshot).where(MetadataSnapshot.source_id==source_id))
            if count>=20:
                # Raised outside repository DB exception wrapper by checking below.
                return None
            item = MetadataSnapshot(id=uuid4(),source_id=source_id,source_revision=revision,
                server_version=payload['server_version'],format_version=1,
                scope=payload['scope'],completeness=payload['completeness'],payload=payload)
            session.add(item)
            session.flush()
            return summary(item, source.updated_at)
        result = self.repo._run(save)
        if result is None:
            raise ServiceError('retention_limit')
        return result

    def history(self, source_id):
        source = self.repo.get(source_id)
        if source is None:
            raise ServiceError('source_not_found')
        return self.repo._run(lambda session: [summary(i,source.updated_at) for i in session.scalars(
            select(MetadataSnapshot).options(defer(MetadataSnapshot.payload)).where(MetadataSnapshot.source_id==source_id)
            .order_by(MetadataSnapshot.collected_at.desc(),MetadataSnapshot.id.desc()).limit(20))])

    def get(self, identifier, *, full=False):
        def read(session):
            statement = select(MetadataSnapshot).where(MetadataSnapshot.id==identifier)
            if not full:
                statement = statement.options(defer(MetadataSnapshot.payload))
            item = session.scalar(statement)
            if item is None:
                return None
            source = session.get(DataSource,item.source_id)
            if source is None:
                return None
            value = summary(item,source.updated_at)
            if full:
                value['payload'] = item.payload
            return value
        result = self.repo._run(read)
        if result is None:
            raise ServiceError('snapshot_not_found')
        return result

    def objects(self, identifier, *, offset=0, limit=100, schema=None, kind=None, name=None, search=''):
        self.get(identifier)
        # JSON array ordinality supplies stable per-snapshot object IDs. Projection
        # avoids sending definitions/comments on a tree page unless explicitly opened.
        query = text('''SELECT (o.ordinality-1)::integer AS id,
            o.value->>'schema' AS schema, o.value->>'name' AS name, o.value->>'kind' AS kind
            FROM public.metadata_snapshots s,
            LATERAL jsonb_array_elements(s.payload->'objects') WITH ORDINALITY AS o(value,ordinality)
            WHERE s.id=:id AND (CAST(:schema AS text) IS NULL OR o.value->>'schema'=:schema)
            AND (CAST(:kind AS text) IS NULL OR o.value->>'kind'=:kind)
            AND (CAST(:name AS text) IS NULL OR o.value->>'name'=:name)
            AND (:search='' OR EXISTS (SELECT 1 FROM
                jsonb_path_query(o.value, '$.** ? (@.type() == "string")') AS leaf(value)
                WHERE strpos(lower(leaf.value #>> '{}'),lower(:search))>0))
            ORDER BY o.ordinality LIMIT :limit OFFSET :offset''')
        return self.repo._run(lambda session: [dict(row) for row in session.execute(query,
            {'id':identifier,'schema':schema,'kind':kind,'name':name,'search':search,'offset':offset,'limit':limit}).mappings()])

    def object(self, identifier, index):
        self.get(identifier)
        result = self.repo._run(lambda session: session.scalar(select(MetadataSnapshot.payload['objects'][index])
            .where(MetadataSnapshot.id==identifier)))
        if result is None:
            raise ServiceError('snapshot_not_found')
        return result

    def delete(self, identifier):
        self.get(identifier)
        self.repo._run(lambda session: session.execute(delete(MetadataSnapshot).where(MetadataSnapshot.id==identifier)))
        return True

    def search(self, search, *, source_id=None, kind=None, offset=0):
        query = text('''WITH current_snapshots AS (
            SELECT DISTINCT ON (s.source_id) s.id,s.source_id,s.payload,d.name AS source_name
            FROM public.metadata_snapshots s JOIN public.data_sources d ON d.id=s.source_id
            WHERE (CAST(:source AS uuid) IS NULL OR s.source_id=CAST(:source AS uuid))
            ORDER BY s.source_id,s.collected_at DESC,s.id DESC
        ), hits AS (
            SELECT s.id AS snapshot,s.source_id,s.source_name,NULL::integer AS object,
                '' AS schema,s.source_name AS name,'source' AS kind
            FROM current_snapshots s WHERE strpos(lower(s.source_name),lower(:search))>0
            UNION ALL
            SELECT s.id,s.source_id,s.source_name,NULL::integer,n.value,n.value,'schema'
            FROM current_snapshots s,LATERAL jsonb_array_elements_text(s.payload->'scope') n(value)
            WHERE strpos(lower(n.value),lower(:search))>0
            UNION ALL
            SELECT s.id,s.source_id,s.source_name,(o.ordinality-1)::integer,
                o.value->>'schema',o.value->>'name',o.value->>'kind'
            FROM current_snapshots s,
                LATERAL jsonb_array_elements(s.payload->'objects') WITH ORDINALITY o(value,ordinality)
            WHERE EXISTS (SELECT 1 FROM jsonb_path_query(o.value,'$.** ? (@.type() == "string")') leaf(value)
                WHERE strpos(lower(leaf.value #>> '{}'),lower(:search))>0)
        ) SELECT * FROM hits WHERE (CAST(:kind AS text) IS NULL OR kind=:kind)
            ORDER BY source_name,schema,name,kind LIMIT 100 OFFSET :offset''')
        return self.repo._run(lambda session:[dict(row) for row in session.execute(query,
            {'source':source_id,'kind':kind,'search':search,'offset':offset}).mappings()])
