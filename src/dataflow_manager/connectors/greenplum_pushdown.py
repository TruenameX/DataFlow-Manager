"""Trusted AST-only Greenplum7 pushdown using the existing expression compiler.

Virtual legacy source bindings are local compiler inputs only. Persisted Dataset
identity, attribute IDs, history and plans are never rewritten. Text expressions
inherit explicit C collation, matching the binary UTF8 comparison/group ordering
profile; unproved functions/types/casts fall back to the existing local runtime.
"""
from copy import deepcopy
from .sdk import ConnectorError
from dataflow_manager.pipelines.compiler import sql_preview,_alias,quote_identifier
from dataflow_manager.pipelines.definition import parse_definition,BINDING_KEYS,COLUMN_KEYS
from dataflow_manager.pipelines.types import parse_type
from dataflow_manager.execution.profile import check_node

_ALLOWED={'Source','Filter','Select','Cast','Join','Aggregate','Sort','Distinct','Union','Mapping'}
_FUNCTIONS={'ABS','COALESCE','DATE_ADD_DAYS','DATE_DIFF_DAYS','EXTRACT_YEAR'}


def _expression(value):
    if isinstance(value,dict):
        if value.get('kind')=='call' and value.get('name') not in _FUNCTIONS:raise ConnectorError('unsupported_operation')
        for item in value.values():_expression(item)
    elif isinstance(value,list):
        for item in value:_expression(item)


def compile_fragment(definition,validation,node_id,*,mapping_casts=False):
    try:
        graph=parse_definition(definition)
        if not validation['structural_valid']:raise ConnectorError('unsupported_operation')
        nodes={n['id']:n for n in graph['nodes']}
        if node_id not in nodes:raise ConnectorError('unsupported_operation')
        ancestors={node_id};pending=[node_id]
        while pending:
            ident=pending.pop()
            for edge in graph['edges']:
                if edge['target']==ident and edge['source'] not in ancestors:
                    ancestors.add(edge['source']);pending.append(edge['source'])
        sources=[nodes[n] for n in ancestors if nodes[n]['type']=='Source']
        if not sources or len({n['config']['binding']['source_id'] for n in sources})!=1:raise ConnectorError('unsupported_operation')
        virtual=deepcopy(graph);replacements=[]
        for n in virtual['nodes']:
            if n['id'] not in ancestors:continue
            if n['type'] not in _ALLOWED:raise ConnectorError('unsupported_operation')
            _expression(n['config'])
            inputs={e['target_port']:validation['schemas'][e['source']] for e in graph['edges'] if e['target']==n['id']}
            # Reuse the conservative, tested exact scalar/cast profile. In
            # particular decimal arithmetic, narrowing and AVG are not assumed.
            check_node(n,inputs,validation['schemas'][n['id']],local=True)
            if n['type']=='Source':
                b=n['config']['binding']
                if b.get('connector_id')!='greenplum' or b.get('format_version')!=2:raise ConnectorError('unsupported_operation')
                path=dict(b['path']);schema=path['schema'];attrs=validation['schemas'][n['id']]
                projection=', '.join(quote_identifier(a['name'])+' AS '+quote_identifier(_alias(a['id'])) for a in attrs)
                collated=', '.join(quote_identifier(a['name'])+(' COLLATE "C"' if parse_type(a['data_type']).base in {'text','character varying'} else '')+' AS '+quote_identifier(_alias(a['id'])) for a in attrs)
                suffix=' FROM '+quote_identifier(schema)+'.'+quote_identifier(b['name'])
                replacements.append(('SELECT '+projection+suffix,'SELECT '+collated+suffix))
                # Legacy definition validation accepts cN column identities;
                # these placeholders are irrelevant to compilation, whose
                # supplied validated schemas retain the real f_* attributes.
                ids={c['id']:'c'+str(i+1) for i,c in enumerate(b['columns'])}
                v={k:deepcopy(v) for k,v in b.items() if k in BINDING_KEYS}
                v['schema']=schema;v['columns']=[{**{k:v for k,v in c.items() if k in COLUMN_KEYS},'id':ids[c['id']]} for c in b['columns']]
                v['unique_keys']=[{**k,'columns':[ids[c] for c in k['columns']]} for k in b['unique_keys']]
                n['config']['binding']=v
        compiled=sql_preview(virtual,validation,mapping_casts=mapping_casts)
        fragment=next((f for f in compiled['fragments'] if f['node_id']==node_id),None)
        if fragment is None:raise ConnectorError('unsupported_operation')
        result=deepcopy(fragment)
        for old,new in replacements:result['sql']=result['sql'].replace(old,new)
        result['dialect']='greenplum';result['proof_profile']='gp7_exact_scalar_C_collation_v1'
        return result
    except ConnectorError:raise
    except (ValueError,TypeError,KeyError,StopIteration):raise ConnectorError('unsupported_operation') from None
