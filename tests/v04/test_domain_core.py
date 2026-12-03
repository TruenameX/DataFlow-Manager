from copy import deepcopy
import pytest
from dataflow_manager.pipelines import *
from dataflow_manager.pipelines.types import compatibility


def binding(source='11111111-1111-4111-8111-111111111111'):
    return {'source_id':source,'source_revision':'2026-12-03T00:00:00+00:00','snapshot_id':'22222222-2222-4222-8222-222222222222','object_index':0,'schema':'odd" schema','name':'Таблица','kind':'table','columns':[{'id':'c1','name':'ID','data_type':'integer','nullable':False,'has_default':False,'identity':'','generated':''},{'id':'c2','name':'name','data_type':'text','nullable':True,'has_default':False,'identity':'','generated':''}],'unique_keys':[{'name':'pk','columns':['c1'],'validated':True,'deferrable':False}],'has_checks':False}


def graph():
    b=binding()
    return {'format_version':1,'nodes':[{'id':'s','type':'Source','config':{'binding':b,'columns':['c1','c2']}},{'id':'m','type':'Mapping','config':{'binding':deepcopy(b),'fields':[{'target':'c1','expression':{'kind':'attribute','id':'s:c1'}},{'target':'c2','expression':{'kind':'attribute','id':'s:c2'}}]}},{'id':'t','type':'Target','config':{'binding':deepcopy(b),'mode':'append'}}],'edges':[edge('s','m'),edge('m','t')]}


def edge(s,t,port='in'):return {'id':s+'_'+t+'_'+port,'source':s,'source_port':'out','target':t,'target_port':port}

def errors(v):return {i['code'] for i in v['issues'] if i['severity']=='ERROR'}


def test_registry_and_empty_draft():
    assert len(registry_data())==13
    assert not validate_definition({'format_version':1,'nodes':[],'edges':[]})['structural_valid']
    for r in registry_data():parse_definition({'format_version':1,'nodes':[{'id':'n','type':r['type'],'config':{}}],'edges':[]})


def test_valid_structural_pipeline_plan_determinism():
    g=graph();v=validate_definition(g)
    assert v['structural_valid'],v
    assert v['state']=='REVIEW_REQUIRED' # target constraints require real values later
    p=logical_plan(g,v);assert p==logical_plan(deepcopy(g),validate_definition(g));assert p['ready']
    assert 'layout' not in str(p) and not p['execution_supported']


@pytest.mark.parametrize('extra',[{'password':'x'},{'sql':'SELECT 1'},{'wat':1}])
def test_strict_unknown_fields(extra):
    g=graph();g['nodes'][0]['config'].update(extra)
    with pytest.raises(DefinitionError):parse_definition(g)


def test_limits_duplicate_keys_and_expression_depth():
    with pytest.raises(DefinitionError):parse_definition('{"format_version":1,"format_version":1,"nodes":[],"edges":[]}')
    g=graph();g['nodes'][0]['config']['binding']['name']='postgresql://user:secret@host/db'
    with pytest.raises(DefinitionError):parse_definition(g)
    g=graph();e={'kind':'literal','data_type':'integer','value':1}
    for _ in range(18):e={'kind':'unary','op':'neg','arg':e}
    g['nodes'][1]['config']['fields'][0]['expression']=e
    with pytest.raises(DefinitionError):parse_definition(g)


def test_cycle_and_missing_attribute():
    g=graph();g['edges'].append(edge('m','m'))
    assert 'GRAPH_CYCLE' in errors(validate_definition(g))
    g=graph();g['nodes'][1]['config']['fields'][0]['expression']['id']='missing'
    assert 'ATTRIBUTE_MISSING' in errors(validate_definition(g))


def test_mapping_generated_required_and_upsert():
    g=graph();g['nodes'][-1]['config'].update(mode='upsert',conflict_keys=['c1'],update_columns=['c2'])
    assert validate_definition(g)['structural_valid']
    g['nodes'][-1]['config']['conflict_keys']=['c2']
    assert 'UPSERT_KEY_INVALID' in errors(validate_definition(g))
    g=graph();g['nodes'][1]['config']['fields']=[]
    assert 'TARGET_REQUIRED_UNMAPPED' in errors(validate_definition(g))


@pytest.mark.parametrize('a,b,result',[('smallint','integer','guaranteed'),('integer','smallint','risk'),('numeric(12,2)','numeric(8,2)','risk'),('text','varchar(20)','risk'),('timestamp with time zone','timestamp without time zone','risk'),('uuid','integer','impossible'),('real','double precision','guaranteed')])
def test_types(a,b,result):assert compatibility(a,b)['compatibility']==result


def test_join_lineage_outer_nullability_and_cross_source():
    g=graph();g['nodes'].insert(1,{'id':'r','type':'Source','config':{'binding':binding('33333333-3333-4333-8333-333333333333'),'columns':['c1']}});g['nodes'].insert(2,{'id':'j','type':'Join','config':{'join_type':'left','condition':{'kind':'binary','op':'=','left':{'kind':'attribute','input':'left','id':'s:c1'},'right':{'kind':'attribute','input':'right','id':'r:c1'}}}})
    g['edges']=[edge('s','j','left'),edge('r','j','right'),edge('j','m'),edge('m','t')]
    first=validate_definition(g);attrs=first['schemas']['j'];assert len(attrs)==3 and attrs[-1]['nullable'];assert attrs[-1]['name']=='right.ID';assert len(attrs[-1]['id'])<120
    g['nodes'][3]['config']['fields'][0]['expression']['id']=attrs[0]['id'];g['nodes'][3]['config']['fields'][1]['expression']['id']=attrs[1]['id']
    v=validate_definition(g);assert v['structural_valid'],v
    preview=sql_preview(g,v);assert all(len(f['source_ids'])==1 for f in preview['fragments']);assert any(o['node_id']=='j' for o in preview['logical_operations'])


def test_all_unary_nodes_propagate():
    configs=[('Filter',{'condition':{'kind':'literal','data_type':'boolean','value':True}}),('Select',{'fields':[{'attribute':'s:c1','name':'renamed'},{'attribute':'s:c2'}]}),('Transform',{'fields':[{'id':'x','name':'extra','expression':{'kind':'literal','data_type':'integer','value':2}}]}),('Cast',{'fields':[{'attribute':'s:c1','to':'bigint'}]}),('Constant',{'fields':[{'id':'x','name':'extra','data_type':'text','value':'hello'}]}),('Sort',{'fields':[{'attribute':'s:c1','direction':'asc','nulls':'last'}]}),('Distinct',{})]
    for typ,config in configs:
        g=graph();g['nodes'].insert(1,{'id':'n','type':typ,'config':config});g['edges']=[edge('s','n'),edge('n','m'),edge('m','t')]
        v=validate_definition(g);assert v['structural_valid'],(typ,v)
        preview=sql_preview(g,v);assert any(f['node_id']=='n' for f in preview['fragments']),(typ,preview)


def test_aggregate_and_union():
    g=graph();g['nodes'].insert(1,{'id':'a','type':'Aggregate','config':{'group_by':['s:c2'],'aggregates':[{'id':'count','name':'count','function':'count'},{'id':'sum','name':'sum','function':'sum','attribute':'s:c1'}]}});g['edges']=[edge('s','a'),edge('a','m'),edge('m','t')]
    v=validate_definition(g);assert [a['data_type'] for a in v['schemas']['a']]==['text','bigint','bigint']
    g=graph();g['nodes'].insert(1,{'id':'u','type':'Union','config':{'mode':'distinct','fields':[{'id':'id','name':'ID','left':'s:c1','right':'s:c1'},{'id':'nm','name':'name','left':'s:c2','right':'s:c2'}]}});g['edges']=[edge('s','u','left'),edge('s','u','right'),edge('u','m'),edge('m','t')];g['nodes'][2]['config']['fields'][0]['expression']['id']='u:id';g['nodes'][2]['config']['fields'][1]['expression']['id']='u:nm'
    v=validate_definition(g);assert v['structural_valid'],v;assert any(' UNION ' in f['sql'] for f in sql_preview(g,v)['fragments'])


def test_derived_attribute_amplification_is_bounded():
    b=binding();b['columns']=[{**b['columns'][0],'id':'c'+str(i),'name':'column'+str(i)} for i in range(1,1601)]
    nodes=[{'id':'s','type':'Source','config':{'binding':b,'columns':[c['id'] for c in b['columns']]}}];edges=[];previous='s'
    for i in range(23):
        n='d'+str(i);nodes.append({'id':n,'type':'Distinct'});edges.append(edge(previous,n));previous=n
    v=validate_definition({'format_version':1,'nodes':nodes,'edges':edges})
    assert 'OUTPUT_COMPLEXITY_LIMIT' in errors(v)
    assert sum(map(len,v['schemas'].values()))<=32000


def test_numeric_expression_mapping_retains_precision_runtime_requirement():
    g=graph()
    for node in g['nodes']:node['config']['binding']['columns'][0]['data_type']='numeric(5,2)'
    operand={'kind':'attribute','id':'s:c1'}
    g['nodes'].insert(1,{'id':'n','type':'Transform','config':{'fields':[{'id':'sum','name':'sum','expression':{'kind':'binary','op':'+','left':operand,'right':operand}}]}})
    g['edges']=[edge('s','n'),edge('n','m'),edge('m','t')]
    g['nodes'][2]['config']['fields'][0]['expression']={'kind':'attribute','id':'n:sum'}
    v=validate_definition(g)
    assert v['structural_valid'],v
    assert next(a for a in v['schemas']['n'] if a['id']=='n:sum')['data_type']=='numeric'
    assert {'node_id':'m','code':'NUMERIC_PRECISION_SCALE'} in v['runtime_checks']
    assert any(i['node_id']=='m' and i['code']=='NUMERIC_PRECISION_SCALE' and i['severity']=='WARNING' for i in v['issues'])
    assert {'node_id':'m','code':'NUMERIC_PRECISION_SCALE'} in logical_plan(g,v)['runtime_checks']
