"""Worker-only connector construction from an encrypted configuration snapshot."""
import json
from ipaddress import ip_network
from dataflow_manager.security.crypto import CryptoService
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget
from .configuration import CONFIGURATIONS,AUTHENTICATION
from .sdk import ConnectorError
from .registry import registry


def open_connector(source,payload):
    ident=source['connector_id']
    if registry.get(ident).status != 'available':
        raise ConnectorError('unsupported_operation')
    config=CONFIGURATIONS[ident,source['connector_config_version']].model_validate_json(json.dumps(source['configuration']))
    secret=CryptoService(payload['fernet_key']).decrypt(source['token'])
    auth=AUTHENTICATION[ident].model_validate_json(secret)
    policy=NetworkPolicy(tuple(NetworkTarget(p['host'],frozenset(p['ports']),tuple(ip_network(n,strict=True) for n in p['cidrs'])) for p in payload['policy']))
    kwargs={'policy':policy,'ca_file':payload['ca_file']}
    if ident=='local_fs':
        from .local_fs import LocalStorage
        return LocalStorage(config)
    if ident=='sftp':
        from .sftp import SFTPStorage
        return SFTPStorage(config,auth,**kwargs)
    if ident=='hdfs':
        from .hdfs import HDFSStorage
        return HDFSStorage(config,auth,**kwargs)
    if ident=='clickhouse':
        from .clickhouse import ClickHouseConnector
        return ClickHouseConnector(config,auth,**kwargs)
    if ident=='s3':
        from .s3 import S3Connector
        return S3Connector(config,auth,**kwargs)
    if ident in ('mysql','mariadb'):
        from .mysql import MySQLConnector,MariaDBConnector
        return (MySQLConnector if ident=='mysql' else MariaDBConnector)(config,auth,**kwargs)
    if ident=='oracle':
        from .oracle import OracleConnector
        return OracleConnector(config,auth,**kwargs)
    if ident=='mssql':
        from .mssql import SQLServerConnector
        return SQLServerConnector(config,auth,**kwargs)
    if ident=='greenplum':
        from .greenplum import GreenplumConnector
        return GreenplumConnector(config,auth,**kwargs)
    if ident=='teradata':
        from .teradata import TeradataConnector
        return TeradataConnector(config,auth,**kwargs)
    if ident=='vertica':
        from .vertica import VerticaConnector
        return VerticaConnector(config,auth,**kwargs)
    if ident=='starrocks':
        from .starrocks import StarRocksConnector
        return StarRocksConnector(config,auth,**kwargs)
    raise ConnectorError('unsupported_operation')
