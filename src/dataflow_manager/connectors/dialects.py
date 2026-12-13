"""Pure, projection-only relational SQL preview. No driver import or SQL input."""
from .sdk import ConnectorError

def quote(ident,name):
    if type(name) is not str or not name or len(name.encode())>512 or any(ord(c)<32 or ord(c)==127 for c in name):
        raise ConnectorError('invalid_configuration')
    if ident in {'mysql','mariadb','starrocks'}:return '`'+name.replace('`','``')+'`'
    if ident=='mssql':return '['+name.replace(']',']]')+']'
    if ident in {'oracle','greenplum','vertica','teradata'}:return '"'+name.replace('"','""')+'"'
    raise ConnectorError('unsupported_operation')

def projection(binding,fields):
    ident=binding['connector_id'];path=dict(binding['path'])
    if not fields or len(fields)>128:raise ConnectorError('unsupported_operation')
    namespace=([path['schema']] if ident in {'oracle','greenplum','vertica'} else [path['database'],path['schema']] if ident=='mssql' else [path['database']])
    native={c['name']:c.get('native_type','').upper() for c in binding['columns']}
    expressions=[('SYS_EXTRACT_UTC('+quote(ident,n)+') AS '+quote(ident,n))
        if ident=='oracle' and native.get(n,'').startswith('TIMESTAMP') and 'TIME ZONE' in native[n]
        else quote(ident,n) for n in fields]
    return 'SELECT '+', '.join(expressions)+' FROM '+'.'.join(quote(ident,n) for n in [*namespace,binding['name']])
