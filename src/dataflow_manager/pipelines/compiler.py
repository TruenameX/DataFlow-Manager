"""Read-only PostgreSQL preview. Fixed grammar, quoted identifiers, bound values."""
from hashlib import sha256
from .definition import parse_definition
from .types import parse_type


class Unsupported(ValueError):pass

def quote_identifier(value):return '"'+value.replace('"','""')+'"'
def _alias(ident):return 'a_'+sha256(ident.encode()).hexdigest()[:20]
def _cte(ident):return 'n_'+sha256(ident.encode()).hexdigest()[:20]

def _type(value):
    t=parse_type(value)
    if not t.known:raise Unsupported('CUSTOM_TYPE_CAST')
    base=t.base
    if base in ('character','character varying') and t.length is not None:return base+'('+str(t.length)+')'
    if base=='numeric' and t.precision is not None:return 'numeric('+str(t.precision)+','+str(t.scale)+')'
    if base.startswith(('timestamp','time ')) and t.precision is not None:
        a,_,b=base.partition(' ');return a+'('+str(t.precision)+') '+b
    return base


def sql_preview(definition,validation,*,mapping_casts=True,local_types=False):
    graph=parse_definition(definition);result={'format_version':1,'fragments':[],'logical_operations':[],'limitations':['Read-only preview; never executed.','Cross-connection operations remain logical; no FDW or dblink.','Ordering is explicit only in a terminal Sort preview.'],'executed':False}
    if not validation['structural_valid']:result['limitations'].append('Invalid definition has no compiled preview.');return result
    source_nodes=[n for n in graph['nodes'] if n['type']=='Source']
    if not local_types and source_nodes and all(n['config']['binding'].get('connector_id')=='greenplum' for n in source_nodes):
        from dataflow_manager.connectors.greenplum_pushdown import compile_fragment
        from dataflow_manager.connectors.sdk import ConnectorError
        by_id={n['id']:n for n in graph['nodes']}
        for ident in validation['order']:
            if by_id[ident]['type']=='Target':continue
            try:result['fragments'].append(compile_fragment(graph,validation,ident,mapping_casts=mapping_casts))
            except ConnectorError:result['logical_operations'].append({'node_id':ident,'type':by_id[ident]['type'],'reason':'Outside verified Greenplum exact scalar/C-collation profile; local runtime or rejection required.'})
        return result
    nodes={n['id']:n for n in graph['nodes']};schemas=validation['schemas'];compiled={};sources={};params={};ancestors={};preview_bytes=0
    for ident in validation['order']:
        node=nodes[ident];kind=node['type'];cfg=node['config'];edges=sorted((e for e in graph['edges'] if e['target']==ident),key=lambda e:e['target_port']);parents={e['target_port']:e['source'] for e in edges};counter=[0];localparams={}
        def expression(e):
            k=e['kind']
            if k=='attribute':
                p=e.get('input','in');prefix={'in':'i','left':'l','right':'r'}.get(p)
                if p not in parents:raise Unsupported('EXPRESSION_INPUT')
                return prefix+'.'+quote_identifier(_alias(e['id']))
            if k=='literal':
                counter[0]+=1;key='p_'+sha256(ident.encode()).hexdigest()[:12]+'_'+str(counter[0]);value=e['value']
                if local_types and value is not None and parse_type(e['data_type']).base=='timestamp with time zone':
                    from datetime import datetime,timezone
                    value=datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(timezone.utc).replace(tzinfo=None)
                localparams[key]=value;return 'CAST(%('+key+')s AS '+type_name(e['data_type'],e['value'])+')'
            if k=='cast':return 'CAST('+expression(e['arg'])+' AS '+type_name(e['to'])+')'
            if k=='binary':return '('+expression(e['left'])+' '+{'and':'AND','or':'OR','!=':'<>','/':'//' if local_types else '/'}.get(e['op'],e['op'])+' '+expression(e['right'])+')'
            if k=='unary':
                a=expression(e['arg']);op=e['op'];return '('+a+' '+('IS NULL' if op=='is_null' else 'IS NOT NULL')+')' if op in ('is_null','is_not_null') else '('+('NOT ' if op=='not' else '-')+a+')'
            if k=='case':return '(CASE '+''.join('WHEN '+expression(c['when'])+' THEN '+expression(c['then'])+' ' for c in e['cases'])+('ELSE '+expression(e['else'])+' ' if e.get('else') else '')+'END)'
            args=[expression(a) for a in e['args']];name=e['name']
            if name=='DATE_ADD_DAYS':return '('+args[0]+' + CAST('+args[1]+' AS integer))'
            if name=='DATE_DIFF_DAYS':return '('+args[0]+' - '+args[1]+')'
            if name=='EXTRACT_YEAR':return 'CAST(EXTRACT(YEAR FROM '+args[0]+') AS integer)'
            if local_types and name=='TRIM':return "TRIM("+args[0]+", ' ')"
            return name+'('+', '.join(args)+')'
        def type_name(value,literal=None):
            if not local_types:return _type(value)
            # Execution's physical classifier rejects unsupported combinations
            # before this compiler. Defaults keep the v04 preview contract intact.
            from dataflow_manager.execution.profile import local_type
            return local_type(value,literal)
        def col(a,p='i'):return p+'.'+quote_identifier(_alias(a['id']))
        def projection(values):return ', '.join(v+' AS '+quote_identifier(_alias(a['id'])) for a,v in values)
        try:
            if kind=='Target':
                result['logical_operations'].append({'node_id':ident,'type':kind,'reason':'Declarative target intent; no DML generated.'});continue
            sourceids={cfg['binding']['source_id']} if kind=='Source' else set().union(*(sources.get(p,set()) for p in parents.values()))
            if len(sourceids)!=1 or any(p not in compiled for p in parents.values()):raise Unsupported('CROSS_SOURCE_OR_LOGICAL_INPUT')
            attrs=schemas[ident];up=schemas[parents['in']] if 'in' in parents else [];fromsql=' FROM '+quote_identifier(_cte(parents['in']))+' AS i' if 'in' in parents else '';values=[(a,col(a)) for a in attrs];suffix=''
            if kind=='Source':
                if cfg['binding'].get('format_version')==2:
                    b=cfg['binding']
                    if b['connector_id']=='clickhouse' and 1<=len(attrs)<=128:
                        from dataflow_manager.connectors.clickhouse import projection
                        query=projection(dict(b['path'])['database'],b['name'],tuple(a['name'] for a in attrs))
                        result['fragments'].append({'node_id':ident,'source_ids':sorted(sourceids),'sql':query,'parameters':{},'dialect':'clickhouse'})
                        sources[ident]=sourceids
                        # Only this proven projection is compiled. Downstream
                        # transforms remain local; no PG SQL is transplanted.
                        continue
                    if b['connector_id'] in {'oracle','mssql','mysql','mariadb','greenplum','teradata','vertica','starrocks'} and 1<=len(attrs)<=128:
                        from dataflow_manager.connectors.dialects import projection
                        query=projection(b,tuple(a['name'] for a in attrs))
                        result['fragments'].append({'node_id':ident,'source_ids':sorted(sourceids),'sql':query,'parameters':{},'dialect':b['connector_id']})
                        sources[ident]=sourceids
                        continue
                    raise Unsupported('CONNECTOR_DIALECT_REQUIRED')
                b=cfg['binding'];values=[(a,quote_identifier(a['name'])) for a in attrs];fromsql=' FROM '+quote_identifier(b['schema'])+'.'+quote_identifier(b['name'])
            elif kind=='Filter':suffix=' WHERE '+expression(cfg['condition'])
            elif kind=='Select':values=[(a,col(next(v for v in up if v['id']==f['attribute']))) for a,f in zip(attrs,cfg['fields'])]
            elif kind in ('Transform','Constant','Cast'):
                for f in cfg['fields']:
                    if kind=='Cast':aid=f['attribute'];value='CAST('+col(next(a for a in up if a['id']==aid))+' AS '+type_name(f['to'])+')'
                    else:
                        aid=f.get('replace') or ident+':'+f['id'];value=expression(f['expression']) if kind=='Transform' else expression({'kind':'literal','data_type':f['data_type'],'value':f['value']})
                    values=[(a,value if a['id']==aid else old) for a,old in values]
            elif kind=='Join':
                fromsql=' FROM '+quote_identifier(_cte(parents['left']))+' AS l '+cfg['join_type'].upper()+' JOIN '+quote_identifier(_cte(parents['right']))+' AS r ON '+expression(cfg['condition']);values=[(a,('l' if a['input_port']=='left' else 'r')+'.'+quote_identifier(_alias(a['input_id']))) for a in attrs]
            elif kind=='Union':
                sides=[]
                for p in ('left','right'):
                    sides.append('SELECT '+projection([(a,'CAST('+('l' if p=='left' else 'r')+'.'+quote_identifier(_alias(a[p+'_id']))+' AS '+type_name(a['data_type'])+')') for a in attrs])+' FROM '+quote_identifier(_cte(parents[p]))+' AS '+('l' if p=='left' else 'r'))
                sql=(' UNION ALL ' if cfg['mode']=='all' else ' UNION ').join(sides)
            elif kind=='Aggregate':
                values=[(a,col(a)) for a in attrs[:len(cfg['group_by'])]]
                for a,f in zip(attrs[len(cfg['group_by']):],cfg['aggregates']):values.append((a,f['function'].upper()+'('+(col(next(v for v in up if v['id']==f['attribute'])) if f.get('attribute') else '*')+')'))
                if cfg['group_by']:suffix=' GROUP BY '+', '.join(col(next(a for a in up if a['id']==i)) for i in cfg['group_by'])
            elif kind=='Sort':suffix=' ORDER BY '+', '.join(col(next(a for a in attrs if a['id']==f['attribute']))+' '+f['direction'].upper()+' NULLS '+f['nulls'].upper() for f in cfg['fields'])
            elif kind=='Mapping':values=[(a,'CAST('+expression(f['expression'])+' AS '+type_name(a['data_type'])+')' if mapping_casts else expression(f['expression'])) for a,f in zip(attrs,cfg['fields'])]
            if kind!='Union':sql='SELECT '+('DISTINCT ' if kind=='Distinct' else '')+projection(values)+fromsql+suffix
            compiled[ident]=sql;sources[ident]=sourceids;params[ident]=localparams;ancestors[ident]=set(parents.values()).union(*(ancestors.get(p,set()) for p in parents.values()))
            ordered=[i for i in validation['order'] if i in ancestors[ident] or i==ident];bindings={k:v for i in ordered for k,v in params[i].items()};preview='WITH '+',\n'.join(quote_identifier(_cte(i))+' AS ('+compiled[i]+')' for i in ordered)+'\nSELECT * FROM '+quote_identifier(_cte(ident))
            if kind=='Sort':preview+=' ORDER BY '+', '.join(quote_identifier(_alias(f['attribute']))+' '+f['direction'].upper()+' NULLS '+f['nulls'].upper() for f in cfg['fields'])
            preview_bytes+=len(preview.encode('utf-8'))
            if preview_bytes>2*1024*1024:
                result['logical_operations'].append({'node_id':ident,'type':kind,'reason':'SQL preview size limit; retained as a logical operation.'});continue
            result['fragments'].append({'node_id':ident,'source_ids':sorted(sourceids),'sql':preview,'parameters':bindings})
        except (Unsupported,KeyError,StopIteration) as error:
            sources[ident]=set().union(*(sources.get(p,set()) for p in parents.values()));result['logical_operations'].append({'node_id':ident,'type':kind,'reason':str(error) if isinstance(error,Unsupported) else 'Unsupported structural configuration.'})
    return result
