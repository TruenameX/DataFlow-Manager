"""Strict safe, bounded logical definitions. Incompleteness is a validator concern."""
from copy import deepcopy
from datetime import datetime
import json
import math
import re
from uuid import UUID

from .registry import REGISTRY, FIELD_KEYS, FUNCTIONS

MAX_BYTES=2*1024*1024
MAX_NODES=200
MAX_EDGES=400
MAX_ATTRIBUTES=1600
_ID=re.compile(r'^[A-Za-z0-9_-]{1,80}$')
_SECRET=re.compile(r'(?i)(?:postgres(?:ql)?://|[a-z][a-z0-9+.-]*://[^/\s:]+:[^/\s@]+@|-----BEGIN [^-]*PRIVATE KEY|gAAAA[A-Za-z0-9_-]{70,})')
_FORBIDDEN={'password','password_encrypted','ciphertext','fernet_key','dsn','connection_string','access_token','secret','sql'}
BINDING_KEYS={'source_id','source_revision','snapshot_id','object_index','schema','name','kind','columns','unique_keys','has_checks'}
BINDING_REQUIRED_KEYS=frozenset(BINDING_KEYS)
BINDING_KEYS=BINDING_KEYS|{'constraints_fingerprint'}
CROSS_BINDING_KEYS=(BINDING_KEYS-{'schema'})|{'format_version','connector_id','dataset_id','path','file_spec','structure_digest','format','storage_model','native_engine'}
COLUMN_KEYS={'id','name','data_type','nullable','has_default','identity','generated'}
COLUMN_OPTIONAL_KEYS={'native_type','universal_type','ordinal','nullability_known'}
KEY_KEYS={'name','columns','validated','deferrable'}


class DefinitionError(ValueError):
    def __init__(self,code='invalid_definition'):
        self.code=code
        super().__init__(code)


def _bad():raise DefinitionError()
def _keys(value,allowed):
    if type(value) is not dict or not value.keys()<=allowed:_bad()
def _string(value,limit=4096):
    if type(value) is not str or len(value.encode('utf-8'))>limit:_bad()
def _strings(value,limit=MAX_ATTRIBUTES):
    if type(value) is not list or len(value)>limit or any(type(v) is not str for v in value):_bad()
def _uuid(value):
    _string(value,36)
    try:
        uid=UUID(value)
        if uid.version!=4 or str(uid)!=value:_bad()
    except (ValueError,TypeError,AttributeError):_bad()


def _walk(value):
    stack=[(value,0)];count=0
    while stack:
        item,depth=stack.pop();count+=1
        if count>100000 or depth>40:raise DefinitionError('definition_limit')
        if type(item) is dict:
            for k,v in item.items():
                if type(k) is not str:_bad()
                if k.casefold() in _FORBIDDEN:raise DefinitionError('unsafe_definition')
                stack.append((v,depth+1))
        elif type(item) is list:stack.extend((v,depth+1) for v in item)
        elif type(item) is str:
            if len(item.encode('utf-8'))>16384:raise DefinitionError('definition_limit')
            if _SECRET.search(item):raise DefinitionError('unsafe_definition')
        elif item is not None and type(item) not in (int,float,bool):_bad()
        elif type(item) is float and not math.isfinite(item):_bad()


def _binding(value):
    if value is None:return
    generic=type(value) is dict and value.get('format_version')==2
    _keys(value,CROSS_BINDING_KEYS if generic else BINDING_KEYS)
    if generic:
        if value.get('connector_id') not in ('clickhouse','s3','local_fs','sftp','hdfs','oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks'):_bad()
        if not re.fullmatch(r'ds_[0-9a-f]{64}',value.get('dataset_id','')):_bad()
        if not re.fullmatch(r'[0-9a-f]{64}',value.get('structure_digest','')):_bad()
        path=value.get('path')
        if type(path) is not list or not 1<=len(path)<=8:_bad()
        for component in path:
            if type(component) is not list or len(component)!=2:_bad()
            for part in component:_string(part,1024)
        if value['connector_id'] in ('s3','local_fs','sftp','hdfs') and any(c[0]=='schema' for c in path):_bad()
        if 'format' in value and value['format'] not in ('parquet','csv','jsonl','avro','orc','xlsx','json'):_bad()
        if 'file_spec' in value:
            from dataflow_manager.connectors.file_dataset import validate_spec
            try:validate_spec(value['file_spec'],value['format'],value['connector_id'])
            except Exception:_bad()
        for native_fact in ('storage_model','native_engine'):
            if native_fact in value:
                if value['connector_id'] not in {'greenplum','teradata','vertica','starrocks'}:_bad()
                if value[native_fact] is not None:_string(value[native_fact],128)
    if 'constraints_fingerprint' in value and (type(value['constraints_fingerprint']) is not str or not re.fullmatch(r'[0-9a-f]{64}',value['constraints_fingerprint'])):_bad()
    for key in ('source_id','snapshot_id'):
        if key in value:_uuid(value[key])
    if 'source_revision' in value:
        _string(value['source_revision'],64)
        try:
            if datetime.fromisoformat(value['source_revision'].replace('Z','+00:00')).tzinfo is None:_bad()
        except (ValueError,TypeError):_bad()
    if 'object_index' in value and (type(value['object_index']) is not int or not 0<=value['object_index']<5000):_bad()
    for key in ('schema','name','kind'):
        if key in value:_string(value[key],255)
    if 'has_checks' in value and type(value['has_checks']) is not bool:_bad()
    if 'columns' in value:
        cols=value['columns']
        if type(cols) is not list or len(cols)>MAX_ATTRIBUTES:_bad()
        for col in cols:
            _keys(col,COLUMN_KEYS|COLUMN_OPTIONAL_KEYS if generic else COLUMN_KEYS)
            for key in ('id','name','data_type','identity','generated'):
                if key in col:
                    _string(col[key],512)
                    if key=='id' and not re.fullmatch(r'(?:c[1-9][0-9]{0,4}|f_[0-9a-f]{24})' if generic else r'c[1-9][0-9]{0,4}',col[key]):_bad()
            for key in ('nullable','has_default','nullability_known'):
                if key in col and type(col[key]) is not bool:_bad()
    if 'unique_keys' in value:
        if type(value['unique_keys']) is not list or len(value['unique_keys'])>MAX_ATTRIBUTES:_bad()
        for key in value['unique_keys']:
            _keys(key,KEY_KEYS)
            if 'name' in key:_string(key['name'],255)
            if 'columns' in key:_strings(key['columns'])
            for flag in ('validated','deferrable'):
                if flag in key and type(key[flag]) is not bool:_bad()


_EXPR_KEYS={
 'attribute':{'kind','id','input'},'literal':{'kind','data_type','value'},
 'binary':{'kind','op','left','right'},'unary':{'kind','op','arg'},
 'call':{'kind','name','args'},'case':{'kind','cases','else'},'cast':{'kind','to','arg'},
}
BINARY_OPS={'+','-','*','/','%','=','!=','<','<=','>','>=','and','or'}
UNARY_OPS={'not','is_null','is_not_null','neg'}


def _expr(value,counter,depth=0,local=None):
    if value is None:return
    if local is None:local=[0]
    local[0]+=1;counter[0]+=1
    if depth>16 or local[0]>128 or counter[0]>4000:raise DefinitionError('definition_limit')
    if type(value) is not dict or value.get('kind') not in _EXPR_KEYS:_bad()
    kind=value['kind'];_keys(value,_EXPR_KEYS[kind])
    if kind=='attribute':
        if 'id' in value:_string(value['id'],512)
        if value.get('input','in') not in ('in','left','right'):_bad()
    elif kind=='literal':
        if 'data_type' in value:_string(value['data_type'],255)
        if 'value' in value and type(value['value']) in (dict,list):_bad()
    elif kind=='binary':
        if value.get('op') not in BINARY_OPS:_bad()
        for key in ('left','right'):_expr(value.get(key),counter,depth+1,local)
    elif kind=='unary':
        if value.get('op') not in UNARY_OPS:_bad()
        _expr(value.get('arg'),counter,depth+1,local)
    elif kind=='cast':
        if 'to' in value:_string(value['to'],255)
        _expr(value.get('arg'),counter,depth+1,local)
    elif kind=='call':
        if value.get('name') not in FUNCTIONS:_bad()
        args=value.get('args',[])
        if type(args) is not list or len(args)>16:_bad()
        for arg in args:_expr(arg,counter,depth+1,local)
    elif kind=='case':
        cases=value.get('cases',[])
        if type(cases) is not list or len(cases)>16:_bad()
        for case in cases:
            _keys(case,{'when','then'})
            for key in ('when','then'):_expr(case.get(key),counter,depth+1,local)
        _expr(value.get('else'),counter,depth+1,local)


def parse_definition(raw):
    try:
        if isinstance(raw,(str,bytes,bytearray)):
            if len(raw.encode() if isinstance(raw,str) else raw)>MAX_BYTES:raise DefinitionError('definition_limit')
            def pairs(items):
                d={}
                for k,v in items:
                    if k in d:_bad()
                    d[k]=v
                return d
            raw=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: _bad())
        _walk(raw)
        if len(json.dumps(raw,ensure_ascii=True,allow_nan=False).encode())>MAX_BYTES:raise DefinitionError('definition_limit')
        _keys(raw,{'format_version','nodes','edges'})
        if type(raw.get('format_version')) is not int or raw['format_version']!=1:_bad()
        nodes=raw.get('nodes');edges=raw.get('edges')
        if type(nodes) is not list or type(edges) is not list:_bad()
        if len(nodes)>MAX_NODES or len(edges)>MAX_EDGES:raise DefinitionError('definition_limit')
        counter=[0];canonical=[]
        for node in nodes:
            _keys(node,{'id','type','label','config'})
            if type(node.get('id')) is not str or not _ID.fullmatch(node['id']) or node.get('type') not in REGISTRY:_bad()
            if 'label' in node:_string(node['label'],255)
            config=node.get('config',{});_keys(config,set(REGISTRY[node['type']]['defaults'])|({'load_method'} if node['type']=='Target' else set()))
            cfg=deepcopy(REGISTRY[node['type']]['defaults']);cfg.update(deepcopy(config))
            for key in ('columns','group_by','conflict_keys','update_columns'):
                if key in cfg:_strings(cfg[key])
            if 'binding' in cfg:_binding(cfg['binding'])
            if 'load_method' in cfg:
                if cfg['load_method'] not in {None,'batch','copy','stream_load'}:_bad()
                if not cfg.get('binding') or cfg['binding'].get('connector_id') not in {'greenplum','teradata','vertica','starrocks'}:_bad()
            if 'condition' in cfg:_expr(cfg['condition'],counter)
            if 'join_type' in cfg and cfg['join_type'] not in ('inner','left','right','full'):_bad()
            if 'mode' in cfg and cfg['mode'] not in (None,'all','distinct','append','upsert','create'):_bad()
            for key in ('fields','aggregates'):
                if key not in cfg:continue
                if type(cfg[key]) is not list or len(cfg[key])>MAX_ATTRIBUTES:_bad()
                for field in cfg[key]:
                    _keys(field,FIELD_KEYS[node['type']])
                    for k,v in field.items():
                        if k=='expression':_expr(v,counter)
                        elif k=='value':
                            if type(v) in (dict,list):_bad()
                        elif v is not None:
                            _string(v,512)
                            if k=='id' and not _ID.fullmatch(v):_bad()
            canonical.append({'id':node['id'],'type':node['type'],'label':node.get('label',node['type']),'config':cfg})
        for edge in edges:
            _keys(edge,{'id','source','source_port','target','target_port'})
            for k in ('id','source','target'):
                if type(edge.get(k)) is not str or not _ID.fullmatch(edge[k]):_bad()
            for k in ('source_port','target_port'):_string(edge.get(k),80)
        return {'format_version':1,'nodes':canonical,'edges':deepcopy(edges)}
    except DefinitionError:raise
    except (ValueError,TypeError,KeyError,RecursionError,OverflowError,UnicodeError):raise DefinitionError() from None
