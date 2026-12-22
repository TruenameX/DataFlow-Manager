"""Versioned connections over the existing source identity and Fernet storage."""
import json
from uuid import uuid4
from sqlalchemy import select, func
from pydantic import ValidationError
from dataflow_manager.db.models import DataSource,MetadataSnapshot
from dataflow_manager.services.sources import SourceService, ServiceError
from dataflow_manager.pipelines.bindings import timestamp
from .configuration import CONFIGURATIONS, AUTHENTICATION
from .registry import registry
from .sdk import ConnectorError


def public(source):
    config = source.public_config
    if source.connector_id == 'postgresql':
        config={'host':source.host,'port':source.port,'database':source.database_name}
    return {'source_id':str(source.id),'connector_id':source.connector_id,
        'connector_config_version':source.connector_config_version,'name':source.name,'description':source.description,
        'configuration':config,'authentication_method':source.authentication_method,
        'revision':timestamp(source.updated_at),'read_enabled':source.read_enabled,
        'write_default':'deny','created_at':timestamp(source.created_at)}


class ConnectionService(SourceService):
    def worker_snapshot(self,identifier):
        def read(repo):
            def action(session):
                row=session.get(DataSource,identifier)
                if row is None:return None
                if registry.get(row.connector_id).status != 'available':
                    raise ConnectorError('unsupported_operation')
                return {'id':str(row.id),'connector_id':row.connector_id,'connector_config_version':row.connector_config_version,
                    'configuration':row.public_config,'token':row.password_encrypted,'revision':timestamp(row.updated_at),
                    'read_enabled':row.read_enabled}
            return repo._run(action)
        value=self._run(read)
        if value is None:raise ServiceError('source_not_found')
        return value

    def publish_metadata(self,identifier,revision,payload):
        from datetime import datetime
        def save(repo):
            source=repo._run(lambda s:s.scalar(select(DataSource).where(DataSource.id==identifier).with_for_update()))
            if source is None:raise ServiceError('source_not_found')
            if timestamp(source.updated_at)!=revision:raise ServiceError('metadata_conflict')
            count=repo._run(lambda s:s.scalar(select(func.count()).select_from(MetadataSnapshot).where(MetadataSnapshot.source_id==identifier)))
            if count>=20:raise ServiceError('retention_limit')
            def insert(session):
                item=MetadataSnapshot(id=uuid4(),source_id=identifier,source_revision=source.updated_at,
                    server_version=0,native_system_version=str(payload['server_version']),format_version=2,scope=payload['scope'],
                    completeness=payload['completeness'],payload=payload)
                session.add(item);session.flush()
                return {'id':str(item.id),'source_id':str(identifier),'source_revision':revision,'payload':payload}
            return repo._run(insert)
        return self._run(save,write=True)

    def snapshots(self,identifier):
        self.get_connection(identifier)
        return self._run(lambda repo:repo._run(lambda s:[{'id':str(r.id),'source_id':str(r.source_id),
            'source_revision':timestamp(r.source_revision),'collected_at':timestamp(r.collected_at),'format_version':r.format_version,
            'scope':r.scope,'completeness':r.completeness} for r in s.scalars(select(MetadataSnapshot).where(
                MetadataSnapshot.source_id==identifier).order_by(MetadataSnapshot.collected_at.desc()).limit(20))]))

    def snapshot(self,identifier):
        value=self._run(lambda repo:repo._run(lambda s:{'id':str(row.id),'source_id':str(row.source_id),
            'source_revision':timestamp(row.source_revision),'format_version':row.format_version,'payload':row.payload}
            if (row:=s.get(MetadataSnapshot,identifier)) else None))
        if value is None:raise ServiceError('snapshot_not_found')
        return value

    def partition_inventory(self, identifier, index):
        from .partition_catalog import Inventory

        def read(session):
            row = session.execute(select(MetadataSnapshot, DataSource.updated_at, DataSource.read_enabled)
                                  .join(DataSource, MetadataSnapshot.source_id == DataSource.id)
                                  .where(MetadataSnapshot.id == identifier, DataSource.connector_id == 'hdfs',
                                         MetadataSnapshot.format_version == 2)).first()
            if row is None:
                return None
            snap, revision, enabled = row
            return dict(id=str(snap.id), source_id=str(snap.source_id), source_revision=timestamp(snap.source_revision),
                        format_version=snap.format_version, collected_at=timestamp(snap.collected_at),
                        stale=not enabled or revision != snap.source_revision, payload=snap.payload,
                        completeness=snap.completeness, scope=snap.scope)
        snapshot = self._run(lambda repo: repo._run(read))
        if snapshot is None:
            raise ServiceError('snapshot_not_found')
        try:
            if (snapshot['payload']['completeness'] != snapshot['completeness']
                    or snapshot['payload']['scope'] != snapshot['scope']):
                raise ValueError
            return Inventory.load(snapshot, index)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
            raise ConnectorError('invalid_configuration') from None

    def partition_catalog(self, identifier, index, previous):
        from .partition_catalog import catalog
        current = self.partition_inventory(identifier, index)
        prior = self.partition_inventory(previous, index) if previous else None
        return catalog(current, prior)

    def partition_selection(self, identifier, index, ids):
        from uuid import UUID
        from .worker import bounded_json
        inventory = self.partition_inventory(identifier, index)
        snapshot = inventory.snapshot
        if snapshot['stale']:
            raise ServiceError('metadata_conflict')
        payload = inventory.selection(ids)
        try:
            bounded_json(payload, 8 * 1024**2)
        except ValueError:
            raise ServiceError('payload_too_large') from None
        value = self.publish_metadata(UUID(snapshot['source_id']), snapshot['source_revision'], payload)
        return dict(id=value['id'], source_id=value['source_id'], object_index=0)

    def list_connections(self):
        return self._run(lambda repo: repo._run(lambda session:[public(s) for s in session.scalars(select(DataSource).order_by(DataSource.created_at,DataSource.id))]))

    def get_connection(self,identifier):
        value=self._run(lambda repo:repo._run(lambda session: public(s) if (s:=session.get(DataSource,identifier)) else None))
        if value is None:raise ServiceError('source_not_found')
        return value

    def create_connection(self,values):
        ident=values['connector_id'];version=values['connector_config_version']
        descriptor=registry.get(ident)
        if not descriptor.driver_available:raise ConnectorError('driver_unavailable')
        if descriptor.status!='available':raise ConnectorError('unsupported_operation')
        try:
            config=CONFIGURATIONS[ident,version].model_validate_json(json.dumps(values['configuration']))
            auth=AUTHENTICATION[ident].model_validate(values['credentials'])
            if values['authentication_method'] not in descriptor.authentication:raise ValueError
            if ident=='local_fs':
                from .local_fs import LocalStorage
                with LocalStorage(config) as storage:storage.check()
            if ident=='sftp' and (auth.private_key is not None)!=(values['authentication_method']=='private_key'):raise ValueError
            if ident=='s3' and ((auth.session_token is not None)!=(values['authentication_method']=='session_token')):raise ValueError
        except (ValidationError,ValueError,KeyError):raise ConnectorError('invalid_configuration') from None
        if ident=='postgresql':
            token=self._encrypted(auth.password.get_secret_value())
            def create_pg(repo):
                row=repo.create(name=values['name'],host=config.host,port=config.port,database_name=config.database,
                    username=auth.username.get_secret_value(),password_encrypted=token)
                row.description=values['description'];row.read_enabled=values['read_enabled']
                repo._run(lambda s:s.flush())
                return public(row)
            return self._run(create_pg,write=True)
        secrets={k:v.get_secret_value() for k,v in auth if v is not None}
        token=self._encrypted(json.dumps(secrets,separators=(',',':')))
        def create(repo):
            def insert(session):
                item=DataSource(id=uuid4(),name=values['name'],description=values['description'],connector_id=ident,
                    connector_config_version=version,public_config=config.model_dump(mode='json'),
                    authentication_method=values['authentication_method'],read_enabled=values['read_enabled'],password_encrypted=token)
                session.add(item);session.flush();return public(item)
            return repo._run(insert)
        return self._run(create,write=True)

    def delete_connection(self,identifier,revision):
        def delete(repo):
            item=repo._run(lambda session:session.scalars(select(DataSource).where(DataSource.id==identifier).with_for_update()).first())
            if item is None:raise ServiceError('source_not_found')
            if timestamp(item.updated_at)!=revision:raise ServiceError('metadata_conflict')
            def action(session):
                session.delete(item);session.flush();return True
            return repo._run(action)
        return self._run(delete,write=True)

    def update_connection(self,identifier,values):
        # Connector identity is immutable; changing systems requires a new
        # connection. A revision change invalidates all existing write grants.
        current=self.get_connection(identifier);ident=current['connector_id']
        if ident=='postgresql' or registry.get(ident).status!='available':raise ConnectorError('unsupported_operation')
        try:
            config=CONFIGURATIONS[ident,1].model_validate_json(json.dumps(values['configuration']))
            auth=AUTHENTICATION[ident].model_validate(values['credentials']) if values['credentials'] is not None else None
            method=values['authentication_method']
            if method not in registry.get(ident).authentication:raise ValueError
            if ident=='local_fs':
                from .local_fs import LocalStorage
                with LocalStorage(config) as storage:storage.check()
            if ident in ('sftp','hdfs','s3') and auth is None and config.model_dump(mode='json')!=current['configuration']:raise ValueError
            if ident=='sftp' and auth is not None and (auth.private_key is not None)!=(method=='private_key'):raise ValueError
            if method!=current['authentication_method'] and auth is None:raise ValueError
            if ident=='s3' and auth is not None and (auth.session_token is not None)!=(method=='session_token'):raise ValueError
        except (ValidationError,ValueError,KeyError):raise ConnectorError('invalid_configuration') from None
        token=self._encrypted(json.dumps({k:v.get_secret_value() for k,v in auth if v is not None})) if auth is not None else None
        def update(repo):
            row=repo._run(lambda s:s.scalar(select(DataSource).where(DataSource.id==identifier).with_for_update()))
            if row is None:raise ServiceError('source_not_found')
            if timestamp(row.updated_at)!=values['revision']:raise ServiceError('metadata_conflict')
            row.name=values['name'];row.description=values['description'];row.public_config=config.model_dump(mode='json')
            row.authentication_method=method;row.read_enabled=values['read_enabled'];row.updated_at=func.clock_timestamp()
            if token is not None:row.password_encrypted=token
            repo._run(lambda s:s.flush());return public(row)
        return self._run(update,write=True)

    def lake_catalog(self, identifier):
        """One bounded summary per table, with explicit registrations only."""
        from importlib.util import find_spec
        source = self.get_connection(identifier)
        if source['connector_id'] != 'local_fs' or not source['read_enabled']:
            raise ServiceError('operation_unavailable')
        def read(repo):
            rows = repo._run(lambda s: list(s.scalars(select(MetadataSnapshot).where(
                MetadataSnapshot.source_id == identifier, MetadataSnapshot.native_system_version == 'Iceberg v2'
            ).order_by(MetadataSnapshot.collected_at, MetadataSnapshot.id).limit(20))))
            tables = {}
            for row in rows:
                obj = row.payload['objects'][0]
                view = obj['native_metadata']['iceberg']
                if view['action'] != 'register':
                    continue
                pin = view['pin']
                key = pin['table_uuid']
                at = timestamp(row.collected_at)
                tables[key] = dict(id=str(row.id), name=obj['name'], namespace=view['namespace'],
                                   table_uuid=key, metadata=pin['metadata'], format_version=2, current=view['current'],
                                   registered=tables.get(key,{}).get('registered',at), refreshed=at,
                                   stale=timestamp(row.source_revision)!=source['revision'])
            return list(tables.values())
        return dict(source_id=str(identifier),driver=find_spec('pyiceberg') is not None,
                    tables=self._run(read))
