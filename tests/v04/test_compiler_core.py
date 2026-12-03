from copy import deepcopy
from dataflow_manager.pipelines import parse_definition,validate_definition,sql_preview
from .test_domain_core import graph,edge


def test_identifiers_and_literals_are_separate_and_select_only():
    g=graph();g['nodes'].insert(1,{'id':'f','type':'Filter','config':{'condition':{'kind':'binary','op':'=','left':{'kind':'attribute','id':'s:c2'},'right':{'kind':'literal','data_type':'text','value':"'; DROP TABLE important; --"}}}});g['edges']=[edge('s','f'),edge('f','m'),edge('m','t')]
    v=validate_definition(g);assert v['structural_valid'],v
    p=sql_preview(g,v);assert not p['executed'];assert any('"odd"" schema"."Таблица"' in f['sql'] for f in p['fragments'])
    for f in p['fragments']:
        assert 'DROP TABLE' not in f['sql'];assert f['sql'].startswith('WITH ');assert not any(k in f['sql'] for k in ('INSERT ','UPDATE ','DELETE ','TRUNCATE ','CREATE '))
    assert any("'; DROP TABLE important; --" in f['parameters'].values() for f in p['fragments'])
    assert all(f['node_id']!='t' for f in p['fragments'])


def test_invalid_no_preview_and_no_mutation():
    g=graph();before=deepcopy(g);assert sql_preview(g,validate_definition(g))==sql_preview(g,validate_definition(g));assert g==before
    g['nodes'][1]['config']['fields'][0]['expression']=None
    assert sql_preview(g,validate_definition(g))['fragments']==[]
