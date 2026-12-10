"""Deterministic physical strategy over the real v04 logical contract."""
from copy import deepcopy
from uuid import UUID
import re

from dataflow_manager.pipelines.definition import parse_definition
from dataflow_manager.pipelines.validation import validate_definition
from dataflow_manager.pipelines.planning import logical_plan
from dataflow_manager.pipelines.compiler import sql_preview,_alias,quote_identifier
from .domain import ExecutionError,Limits
from .profile import check_node,local_type


def physical_plan(definition,logical=None,*,limits=None,strategy='auto'):
    graph=parse_definition(definition);v=validate_definition(graph)
    if not v['structural_valid']:raise ExecutionError('invalid_version')
    actual=logical_plan(graph,v)
    if logical is not None and logical!=actual:raise ExecutionError('invalid_version')
    if strategy not in ('auto','local','postgres'):raise ExecutionError('invalid_request')
    if len(graph['nodes'])>64 or any(len(a)>128 for a in v['schemas'].values()):raise ExecutionError('unsupported_profile')
    if any(n['type']=='Source' and not n['config']['columns'] for n in graph['nodes']):raise ExecutionError('unsupported_profile')
    node={n['id']:n for n in graph['nodes']};targets=[n for n in graph['nodes'] if n['type']=='Target']
    if not 1<=len(targets)<=4:raise ExecutionError('unsupported_profile')
    sources=sorted({n['config']['binding']['source_id'] for n in graph['nodes'] if n['type']=='Source'})
    if len(sources)>4:raise ExecutionError('unsupported_profile')
    parents={ident:{e['target_port']:e['source'] for e in graph['edges'] if e['target']==ident} for ident in node}
    mappings=sorted({parents[t['id']]['in'] for t in targets})
    universal=any(n['config'].get('binding',{}).get('format_version')==2 for n in graph['nodes'] if n['config'].get('binding'))
    relational=any(n['config'].get('binding',{}).get('connector_id') in {'oracle','mssql','mysql','mariadb'} for n in graph['nodes'])
    pg= not universal and len(sources)==1 and len(mappings)==1 and strategy!='local'
    if strategy=='postgres' and not pg:raise ExecutionError('unsupported_profile')
    for ident in v['order']:
        n=node[ident]
        binding=n['config'].get('binding')
        if binding and binding.get('format_version')==2:
            from dataflow_manager.connectors.registry import registry
            from dataflow_manager.connectors.sdk import Capability,Operation
            descriptor=registry.get(binding['connector_id'])
            if not descriptor.driver_available:raise ExecutionError('unsupported_profile')
            if n['type']=='Source':
                decision=descriptor.capability(Capability.BATCH_READ,Operation(dataset_kind=binding['kind'],format=binding.get('format')))
                if not decision.supported:raise ExecutionError('unsupported_profile')
        if n['type']!='Target':check_node(n,{p:v['schemas'][sid] for p,sid in parents[ident].items()},v['schemas'][ident],local=not pg)
        if relational and n['type']=='Mapping':
            from dataflow_manager.connectors.metadata import check_mapping_conversion
            incoming={a['id']:a for a in v['schemas'][parents[ident]['in']]}
            output={a['id']:a for a in n['config']['binding']['columns']}
            for field in n['config']['fields']:
                expression=field['expression']
                if expression.get('kind')=='attribute':
                    check_mapping_conversion(incoming[expression['id']],output[field['target']])
    target_values=[]
    for t in targets:
        cfg=t['config'];b=cfg['binding'];mapping=parents[t['id']]['in']
        target_values.append({'node_id':t['id'],'mapping_node':mapping,'binding':deepcopy(b),'mode':cfg['mode'],
            'conflict_keys':deepcopy(cfg.get('conflict_keys',[])),'update_columns':deepcopy(cfg.get('update_columns',[])),
            'fields':deepcopy(node[mapping]['config']['fields'])})
        if b.get('format_version')==2:
            if b['connector_id']=='clickhouse' and cfg['mode']!='append' or b['connector_id']=='s3' and cfg['mode']!='create':
                raise ExecutionError('unsupported_profile')
            target_values[-1]['publication_strategy']=('batch_acknowledgement' if b['connector_id']=='clickhouse' else 'manifest_publication' if b['connector_id']=='s3' else 'transactional_commit')
        if cfg['mode']=='upsert':
            matches=sorted(k['name'] for k in b['unique_keys'] if k['validated'] and not k['deferrable'] and set(k['columns'])==set(cfg['conflict_keys']))
            if not matches:raise ExecutionError('unsupported_profile')
            target_values[-1]['conflict_constraint']=matches[0]
    stages=[]
    if pg:
        previews=sql_preview(graph,v,mapping_casts=False)
        fragment=next((f for f in previews['fragments'] if f['node_id']==mappings[0]),None)
        if fragment is None:raise ExecutionError('unsupported_profile')
        ident=mappings[0];owned=[i for i in v['order'] if node[i]['type']!='Target']
        stages.append({'id':ident,'kind':'postgres_pushdown','nodes':owned,'dependencies':[],
            'source_id':sources[0],'output_schema':deepcopy(v['schemas'][ident]),'sql':fragment['sql'],
            'parameters':fragment['parameters'],'numeric_storage':'exact_decimal_text','metrics_scope':'physical stage rows returned; source scan counts unknown'})
    else:
        for ident in v['order']:
            n=node[ident]
            if n['type']=='Target':continue
            if n['type']=='Source':
                b=n['config']['binding'];attrs=v['schemas'][ident]
                if b.get('format_version')==2:
                    stages.append({'id':ident,'kind':'connector_extract','connector_id':b['connector_id'],'nodes':[ident],
                        'dependencies':[],'source_id':b['source_id'],'output_schema':deepcopy(attrs),'numeric_storage':'decimal','metrics_scope':'rows received'})
                    continue
                sql='SELECT '+', '.join(quote_identifier(a['name'])+' AS '+quote_identifier(_alias(a['id'])) for a in attrs)+' FROM '+quote_identifier(b['schema'])+'.'+quote_identifier(b['name'])
                stages.append({'id':ident,'kind':'postgres_extract','nodes':[ident],'dependencies':[],
                    'source_id':b['source_id'],'output_schema':deepcopy(attrs),'sql':sql,'parameters':{},'numeric_storage':'decimal','metrics_scope':'rows received'})
            else:
                stages.append({'id':ident,'kind':'duckdb','nodes':[ident],'dependencies':sorted(set(parents[ident].values())),
                    'output_schema':deepcopy(v['schemas'][ident]),'numeric_storage':'decimal','metrics_scope':'physical stage output rows'})
    result={'format_version':2 if universal else 1,'runtime':'duckdb-2.0.1/connectors-v1' if universal else 'duckdb-2.0.1/pg14-18-v1','strategy':'postgres' if pg else 'local',
        'stages':stages,'targets':sorted(target_values,key=lambda t:t['node_id']),'limits':Limits.parse(limits).json(),
        'source_ids':sources,'schemas':deepcopy(v['schemas']),'validation':v,
        'checks':['actual_catalog_and_permissions','exact_mapping_before_coercion','write_grants_and_confirmations','per_target_transaction','no_automatic_retry'],
        'snapshot_scope':('per-connector read consistency; ClickHouse/S3 have no PG snapshot guarantee' if universal else 'repeatable-read per registered Source; no distributed snapshot'),
        'commit_scope':('per-connector transaction / batch acknowledgement / manifest publication; no global atomicity' if universal else 'one transaction per Target; independent outcomes; no distributed atomicity')}

    if any(n['config'].get('binding',{}).get('connector_id') in {'oracle','mssql','mysql','mariadb'} for n in graph['nodes']):
        result['unicode_projection']=all(n['type'] in {'Source','Select','Mapping','Target'} and all(f.get('expression',{}).get('kind','attribute')=='attribute' for f in n['config'].get('fields',[])) for n in graph['nodes'])
    return result


def local_query(definition,plan,ident):
    graph=parse_definition(definition);node=next(n for n in graph['nodes'] if n['id']==ident)
    edges=[e for e in graph['edges'] if e['target']==ident]
    parents=sorted({e['source'] for e in edges});schemas=deepcopy(plan['schemas']);stubs=[]
    for parent in parents:
        attrs=schemas[parent]
        for a in attrs:a['name']=_alias(a['id'])
        stubs.append({'id':parent,'type':'Source','config':{'binding':{
            'source_id':'11111111-1111-4111-8111-111111111111','source_revision':'2026-01-01T00:00:00Z',
            'snapshot_id':'22222222-2222-4222-8222-222222222222','object_index':0,'schema':'main','name':table(parent),
            'kind':'table','columns':[],'unique_keys':[],'has_checks':False},'columns':[]}})
    subset={'format_version':1,'nodes':stubs+[deepcopy(node)],'edges':edges}
    validation={'structural_valid':True,'order':parents+[ident],'schemas':schemas}
    value=sql_preview(subset,validation,mapping_casts=False,local_types=True)
    f=next((f for f in value['fragments'] if f['node_id']==ident),None)
    if f is None:raise ExecutionError('unsupported_profile')
    # DuckDB named parameters use $name; names originate solely in the compiler.
    return re.sub(r'%\(([a-z0-9_]+)\)s',r'$\1',f['sql']),f['parameters']


def table(ident):
    from hashlib import sha256
    return 'stage_'+sha256(ident.encode()).hexdigest()[:24]


def public_plan(plan):
    value={k:deepcopy(v) for k,v in plan.items() if k not in ('validation','schemas')}
    for stage in value['stages']:
        stage.pop('sql',None);stage.pop('parameters',None)
    for target in value['targets']:
        target.pop('fields',None)
    return value
