"""Bounded DAG and component validation, independent of persistence or connections."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import heapq
from .definition import parse_definition, BINDING_REQUIRED_KEYS, COLUMN_KEYS, MAX_ATTRIBUTES
from .registry import REGISTRY
from .expressions import infer_expression, ExpressionError
from .types import common_type, compatibility, parse_type, NUMERIC, INT_BITS, literal_type


def validate_definition(definition,binding_issues=None):
    graph=parse_definition(definition);issues=[];runtime=[];schemas={};nodes={};incoming={};outgoing={}
    def issue(code,n=None,severity='ERROR',attribute=None,port=None):
        item={'severity':severity,'code':code,'message':code.replace('_',' ').capitalize()}
        if n:item['node_id']=n
        if attribute:item['attribute']=attribute
        if port:item['port']=port
        issues.append(item)
    def check(code,n):
        item={'code':code,'node_id':n}
        if item not in runtime:runtime.append(item)
        issue(code,n,'WARNING')
    for node in graph['nodes']:
        n=node['id']
        if n in nodes:issue('NODE_ID_DUPLICATE',n);continue
        nodes[n]=node;incoming[n]={};outgoing[n]=[]
    seen=set();valid_edges=[]
    for e in graph['edges']:
        if e['id'] in seen:issue('EDGE_ID_DUPLICATE');continue
        seen.add(e['id']);s=e['source'];t=e['target']
        if s not in nodes or t not in nodes:issue('EDGE_NODE_MISSING');continue
        if e['source_port'] not in REGISTRY[nodes[s]['type']]['outputs'] or e['target_port'] not in REGISTRY[nodes[t]['type']]['inputs']:issue('PORT_INVALID',t);continue
        incoming[t].setdefault(e['target_port'],[]).append(e);outgoing[s].append(e);valid_edges.append(e)
    indegree={n:0 for n in nodes}
    for e in valid_edges:indegree[e['target']]+=1
    heap=[n for n in nodes if indegree[n]==0];heapq.heapify(heap);order=[]
    while heap:
        n=heapq.heappop(heap);order.append(n)
        for e in outgoing[n]:
            indegree[e['target']]-=1
            if indegree[e['target']]==0:heapq.heappush(heap,e['target'])
    for n in nodes:
        if n not in order:issue('GRAPH_CYCLE',n)
        for port in REGISTRY[nodes[n]['type']]['inputs']:
            if len(incoming[n].get(port,[]))!=1:issue('INPUT_REQUIRED' if not incoming[n].get(port) else 'INPUT_MULTIPLE',n,port=port)
    if not any(n['type']=='Source' for n in nodes.values()):issue('SOURCE_REQUIRED')
    if not any(n['type']=='Target' for n in nodes.values()):issue('TARGET_REQUIRED')
    reaches=set(n for n in nodes if nodes[n]['type']=='Target');stack=list(reaches)
    while stack:
        n=stack.pop()
        for edges in incoming[n].values():
            for e in edges:
                if e['source'] not in reaches:reaches.add(e['source']);stack.append(e['source'])
    for n in nodes:
        if n not in reaches:issue('TARGET_UNREACHABLE',n)
    def binding(c,n,target=False):
        b=c.get('binding')
        required=BINDING_REQUIRED_KEYS-{'schema'} if b and b.get('format_version')==2 else BINDING_REQUIRED_KEYS
        if not b or not required<=b.keys():issue('BINDING_REQUIRED',n);return None
        kinds=('table','partitioned_table','view','materialized_view')
        if b.get('connector_id') in ('s3','local_fs','sftp','hdfs'):kinds=('object','files','partitioned_dataset')
        elif target:kinds=('table','partitioned_table')
        if 'file_spec' in b:kinds=('files',) if target else ('object','partitioned_dataset')
        if b['kind'] not in kinds:issue('BINDING_KIND',n)
        cols=b['columns']
        if not cols or any(not COLUMN_KEYS<=a.keys() for a in cols) or len({a.get('id') for a in cols})!=len(cols):issue('BINDING_COLUMNS_INVALID',n);return None
        return b
    def find(attrs,ident,n):
        a=next((a for a in attrs if a['id']==ident),None)
        if a is None:issue('ATTRIBUTE_MISSING',n,attribute=ident if isinstance(ident,str) else None)
        return a
    def expr(e,scopes,n):
        checks=[]
        try:result=infer_expression(e,scopes,checks)
        except ExpressionError as error:issue(error.code,n);return None
        for code in checks:check(code,n)
        return result
    def compatible(a,b,n):
        result=compatibility(a['data_type'],b['data_type'],source_nullable=a['nullable'],target_nullable=b['nullable'])
        if result['compatibility']=='impossible':issue('TYPE_INCOMPATIBLE',n,attribute=b.get('id'))
        else:
            for code in result['checks']:check(code,n)
    for n in order:
        node=nodes[n];kind=node['type'];c=node['config']
        for field_key in ('id','replace','attribute'):
            if kind not in ('Transform','Constant','Cast','Union','Aggregate'):continue
            entries=c.get('fields',c.get('aggregates',[]));identifiers=[f[field_key] for f in entries if f.get(field_key)]
            if field_key=='attribute' and kind not in ('Cast',):continue
            if len(identifiers)!=len(set(identifiers)):issue('FIELD_DUPLICATE',n)
        scopes={p:schemas.get(es[0]['source'],[]) if len(es)==1 else [] for p,es in incoming[n].items()};attrs=deepcopy(scopes.get('in',[]));result=attrs
        if kind=='Source':
            b=binding(c,n);result=[]
            if b:
                if not c['columns']:issue('SOURCE_COLUMNS_REQUIRED',n)
                for cid in c['columns']:
                    col=next((a for a in b['columns'] if a['id']==cid),None)
                    if not col:issue('ATTRIBUTE_MISSING',n,attribute=cid);continue
                    result.append({**deepcopy(col),'id':n+':'+cid,'source_column_id':cid})
        elif kind=='Filter':
            a=expr(c['condition'],scopes,n)
            if a and parse_type(a['data_type']).base!='boolean':issue('BOOLEAN_REQUIRED',n)
        elif kind=='Select':
            result=[]
            if not c['fields']:issue('FIELDS_REQUIRED',n)
            for f in c['fields']:
                a=find(attrs,f.get('attribute'),n)
                if a:result.append({**a,'name':f.get('name') or a['name']})
        elif kind in ('Transform','Constant'):
            if not c['fields']:issue('FIELDS_REQUIRED',n)
            for f in c['fields']:
                if not f.get('id') or not f.get('name'):issue('FIELD_INCOMPLETE',n);continue
                if kind=='Constant':
                    if not literal_type(f.get('data_type'),f.get('value')) or 'value' not in f:issue('LITERAL_INVALID',n);continue
                    a={'data_type':f['data_type'],'nullable':f['value'] is None}
                else:a=expr(f.get('expression'),scopes,n)
                if a:
                    replacement=f.get('replace')
                    if replacement:
                        old=find(result,replacement,n)
                        if old:
                            result=[{**a,'id':replacement,'name':f['name']} if x['id']==replacement else x for x in result]
                            continue
                    result.append({**a,'id':replacement or n+':'+f['id'],'name':f['name']})
        elif kind=='Cast':
            if not c['fields']:issue('FIELDS_REQUIRED',n)
            for f in c['fields']:
                a=find(result,f.get('attribute'),n)
                if not a:continue
                if not f.get('to'):issue('FIELD_INCOMPLETE',n);continue
                if not parse_type(f['to']).known:issue('CAST_TYPE_UNSUPPORTED',n);continue
                b={**a,'data_type':f['to']};compatible(a,b,n);a.update(data_type=f['to'],name=f.get('name') or a['name'])
        elif kind=='Join':
            result=[];a=expr(c['condition'],scopes,n)
            if a and parse_type(a['data_type']).base!='boolean':issue('BOOLEAN_REQUIRED',n)
            names=Counter(a['name'] for p in ('left','right') for a in scopes.get(p,[]))
            for p in ('left','right'):
                for a in scopes.get(p,[]):
                    result.append({**a,'id':n+':'+p+':'+sha256(a['id'].encode()).hexdigest()[:20],'input_id':a['id'],'input_port':p,'name':p+'.'+a['name'] if names[a['name']]>1 else a['name'],'nullable':a['nullable'] or c['join_type']=='full' or c['join_type']=='left' and p=='right' or c['join_type']=='right' and p=='left'})
        elif kind=='Union':
            result=[]
            if c['mode'] not in ('all','distinct'):issue('UNION_MODE_INVALID',n)
            if not c['fields']:issue('FIELDS_REQUIRED',n)
            used={'left':set(),'right':set()}
            for f in c['fields']:
                left=find(scopes.get('left',[]),f.get('left'),n);right=find(scopes.get('right',[]),f.get('right'),n)
                if not f.get('id') or not f.get('name'):issue('FIELD_INCOMPLETE',n);continue
                if left and right:
                    t=common_type([left['data_type'],right['data_type']])
                    if not t:issue('UNION_TYPE_INCOMPATIBLE',n);continue
                    if c['mode']=='distinct' and (not parse_type(t).known or parse_type(t).base=='json'):issue('DISTINCT_TYPE_UNSUPPORTED',n)
                    for p,a in (('left',left),('right',right)):
                        if a['id'] in used[p]:issue('UNION_MAPPING_DUPLICATE',n)
                        used[p].add(a['id']);compatible(a,{'data_type':t,'nullable':True},n)
                    result.append({'id':n+':'+f['id'],'name':f['name'],'data_type':t,'nullable':left['nullable'] or right['nullable'],'left_id':left['id'],'right_id':right['id']})
        elif kind=='Aggregate':
            result=[]
            for ident in c['group_by']:
                a=find(attrs,ident,n)
                if a:result.append(a)
            if not c['aggregates'] and not c['group_by']:issue('AGGREGATE_REQUIRED',n)
            for f in c['aggregates']:
                fn=f.get('function');a=find(attrs,f.get('attribute'),n) if f.get('attribute') else None
                if fn not in ('count','sum','avg','min','max') or not f.get('id') or not f.get('name'):issue('AGGREGATE_INVALID',n);continue
                if fn!='count' and a is None:issue('ATTRIBUTE_MISSING',n);continue
                t='bigint' if fn=='count' else a['data_type']
                if fn in ('min','max') and (not parse_type(t).known or parse_type(t).base in ('boolean','json','jsonb','bytea','uuid')):issue('AGGREGATE_TYPE',n);continue
                if fn in ('sum','avg'):
                    base=parse_type(t).base
                    if base not in NUMERIC:issue('AGGREGATE_TYPE',n);continue
                    t=('bigint' if base in ('smallint','integer') else 'numeric' if base in ('bigint','numeric') else base) if fn=='sum' else ('numeric' if base in set(INT_BITS)|{'numeric'} else 'double precision')
                    check('AGGREGATE_OVERFLOW',n)
                result.append({'id':n+':'+f['id'],'name':f['name'],'data_type':t,'nullable':fn!='count'})
        elif kind=='Sort':
            if not c['fields']:issue('FIELDS_REQUIRED',n)
            for f in c['fields']:
                a=find(attrs,f.get('attribute'),n)
                if a and (not parse_type(a['data_type']).known or parse_type(a['data_type']).base in ('json','jsonb')):issue('SORT_TYPE_UNSUPPORTED',n)
                if f.get('direction') not in ('asc','desc') or f.get('nulls') not in ('first','last'):issue('SORT_INVALID',n)
        elif kind=='Distinct':
            if any(not parse_type(a['data_type']).known or parse_type(a['data_type']).base=='json' for a in attrs):issue('DISTINCT_TYPE_UNSUPPORTED',n)
        elif kind=='Mapping':
            b=binding(c,n,True);result=[];mapped=set()
            if not c['fields']:issue('FIELDS_REQUIRED',n)
            if b:
                for f in c['fields']:
                    col=next((a for a in b['columns'] if a['id']==f.get('target')),None)
                    if not col:issue('TARGET_ATTRIBUTE_MISSING',n);continue
                    if col['id'] in mapped:issue('TARGET_MAPPING_DUPLICATE',n)
                    mapped.add(col['id'])
                    if col['generated'] or col['identity']=='a':issue('TARGET_GENERATED_READONLY',n)
                    a=expr(f.get('expression'),scopes,n)
                    if a:compatible(a,col,n);result.append({**deepcopy(col),'id':n+':'+col['id'],'target_column_id':col['id']})
                for col in b['columns']:
                    if not col['nullable'] and not col['has_default'] and not col['identity'] and not col['generated'] and col['id'] not in mapped:issue('TARGET_REQUIRED_UNMAPPED',n,attribute=col['id'])
        elif kind=='Target':
            b=binding(c,n,True);parents=incoming[n].get('in',[]);parent=nodes[parents[0]['source']] if len(parents)==1 else None
            pb=parent['config'].get('binding') if parent else None
            if not parent or parent['type']!='Mapping' or pb!=b:issue('TARGET_MAPPING_REQUIRED',n)
            modes=('create',) if b and b.get('connector_id') in ('s3','local_fs','sftp','hdfs') else ('append',) if b and b.get('connector_id')=='clickhouse' else ('append','upsert')
            if c['mode'] not in modes:issue('TARGET_MODE_REQUIRED',n)
            if b:
                check('TARGET_CONSTRAINTS_RUNTIME',n)
                mapped={a.get('target_column_id') for a in attrs};columns={a['id']:a for a in b['columns']}
                if c['mode']=='upsert':
                    keys=c['conflict_keys'];updates=c['update_columns']
                    if not keys or len(set(keys))!=len(keys) or not any(k.get('validated') and not k.get('deferrable') and set(k.get('columns',[]))==set(keys) for k in b['unique_keys']):issue('UPSERT_KEY_INVALID',n)
                    if any(k not in mapped or columns.get(k,{}).get('nullable',True) for k in keys):issue('UPSERT_KEY_NULLABLE_OR_UNMAPPED',n)
                    if not updates or len(set(updates))!=len(updates) or any(k not in mapped or k in keys or columns.get(k,{}).get('generated') for k in updates):issue('UPSERT_UPDATE_INVALID',n)
                    check('UPSERT_INCOMING_UNIQUENESS',n)
        if len(result)>MAX_ATTRIBUTES:issue('OUTPUT_LIMIT',n);result=result[:MAX_ATTRIBUTES]
        if len({a['id'] for a in result})!=len(result):issue('ATTRIBUTE_ID_DUPLICATE',n)
        if len({a['name'] for a in result})!=len(result):issue('ATTRIBUTE_NAME_DUPLICATE',n)
        if sum(len(values) for values in schemas.values())+len(result)>32000:
            issue('OUTPUT_COMPLEXITY_LIMIT',n);result=[]
        schemas[n]=result
    for item in binding_issues or []:
        safe={k:item[k] for k in ('severity','code','message','node_id','port','attribute') if k in item};issues.append(safe)
    # Stable deduplication keeps deterministic evidence for repeated expression checks.
    unique=[]
    for item in issues:
        if item not in unique:unique.append(item)
    errors=any(i['severity']=='ERROR' for i in unique)
    return {'state':'INVALID' if errors else 'REVIEW_REQUIRED' if any(i['severity']=='WARNING' for i in unique) else 'VALID','structural_valid':not errors,'issues':unique,'schemas':schemas,'runtime_checks':runtime,'order':order}
