from copy import deepcopy
import pytest
import duckdb
from dataflow_manager.execution.planner import physical_plan,local_query,table,public_plan
from dataflow_manager.execution.domain import ExecutionError


def binding():
    return {'source_id':'11111111-1111-4111-8111-111111111111','source_revision':'2026-12-03T00:00:00.000000Z',
        'snapshot_id':'22222222-2222-4222-8222-222222222222','object_index':0,'schema':'quoted" schema','name':'Table',
        'kind':'table','columns':[{'id':'c1','name':'id','data_type':'integer','nullable':False,'has_default':False,'identity':'','generated':''},
        {'id':'c2','name':'title','data_type':'text','nullable':True,'has_default':False,'identity':'','generated':''}],
        'unique_keys':[{'name':'pk','columns':['c1'],'validated':True,'deferrable':False}],'has_checks':False}


def graph():
    b=binding()
    return {'format_version':1,'nodes':[{'id':'s','type':'Source','config':{'binding':b,'columns':['c1','c2']}},
        {'id':'m','type':'Mapping','config':{'binding':deepcopy(b),'fields':[{'target':'c1','expression':{'kind':'attribute','id':'s:c1'}},{'target':'c2','expression':{'kind':'attribute','id':'s:c2'}}]}},
        {'id':'t','type':'Target','config':{'binding':deepcopy(b),'mode':'append'}}],
        'edges':[edge('s','m'),edge('m','t')]}


def edge(a,b,port='in'):return {'id':a+'_'+b+port,'source':a,'source_port':'out','target':b,'target_port':port}


def test_pushdown_uses_real_plan_and_never_implicit_mapping_narrow_cast():
    g=graph()
    for n in g['nodes'][1:]:n['config']['binding']['columns'][1]['data_type']='varchar(3)'
    p=physical_plan(g)
    assert p==physical_plan(deepcopy(g)) and p['strategy']=='postgres'
    assert len(p['stages'])==1 and p['stages'][0]['nodes']==['s','m']
    assert 'character varying(3)' not in p['stages'][0]['sql']
    assert 'sql' not in public_plan(p)['stages'][0]
    bad={'format_version':2}
    with pytest.raises(ExecutionError):physical_plan(g,bad)


def test_cross_source_join_is_local_and_preserves_port_identity():
    g=graph();b=binding();b['source_id']='33333333-3333-4333-8333-333333333333'
    g['nodes'].insert(1,{'id':'r','type':'Source','config':{'binding':b,'columns':['c1']}})
    g['nodes'].insert(2,{'id':'j','type':'Join','config':{'join_type':'left','condition':{'kind':'binary','op':'=',
        'left':{'kind':'attribute','input':'left','id':'s:c1'},'right':{'kind':'attribute','input':'right','id':'r:c1'}}}})
    g['edges']=[edge('s','j','left'),edge('r','j','right'),edge('j','m'),edge('m','t')]
    from dataflow_manager.pipelines.validation import validate_definition
    attrs=validate_definition(g)['schemas']['j']
    g['nodes'][3]['config']['fields'][0]['expression']['id']=attrs[0]['id']
    g['nodes'][3]['config']['fields'][1]['expression']['id']=attrs[1]['id']
    p=physical_plan(g)
    assert p['strategy']=='local'
    query,params=local_query(g,p,'j')
    assert ' LEFT JOIN ' in query and '%(' not in query


def test_local_sql_runs_with_external_access_disabled_and_bound_literals():
    g=graph();g['nodes'].insert(1,{'id':'f','type':'Filter','config':{'condition':{'kind':'binary','op':'>','left':{'kind':'attribute','id':'s:c1'},'right':{'kind':'literal','data_type':'integer','value':1}}}})
    g['edges']=[edge('s','f'),edge('f','m'),edge('m','t')]
    p=physical_plan(g,strategy='local');query,params=local_query(g,p,'f')
    from dataflow_manager.pipelines.compiler import _alias
    c=duckdb.connect(config={'enable_external_access':'false','autoload_known_extensions':'false','autoinstall_known_extensions':'false'})
    try:
        c.execute('SET lock_configuration = true')
        c.execute(f'CREATE TABLE "{table("s")}" ("{_alias("s:c1")}" INTEGER,"{_alias("s:c2")}" VARCHAR)')
        c.executemany(f'INSERT INTO "{table("s")}" VALUES (?,?)',[(1,None),(2,'safe'),(3,'quoted\' value')])
        assert c.execute(query,params).fetchall()==[(2,'safe'),(3,"quoted' value")]
        with pytest.raises(duckdb.Error):c.execute("SELECT * FROM read_csv('/etc/passwd')")
        with pytest.raises(duckdb.Error):c.execute('SET enable_external_access = true')
    finally:c.close()


def test_local_decimal_arithmetic_and_average_fail_before_execution():
    g=graph();g['nodes'].insert(1,{'id':'a','type':'Transform','config':{'fields':[{'id':'x','name':'computed','expression':{'kind':'binary','op':'/',
        'left':{'kind':'literal','data_type':'numeric','value':'1.1'},'right':{'kind':'literal','data_type':'numeric','value':'3.0'}}}]}})
    g['edges']=[edge('s','a'),edge('a','m'),edge('m','t')]
    with pytest.raises(ExecutionError) as e:physical_plan(g,strategy='local')
    assert e.value.code=='unsupported_profile'
    assert physical_plan(g)['strategy']=='postgres'
