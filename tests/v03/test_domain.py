import json
import pytest
from dataflow_manager.metadata.domain import compare_objects, compare_snapshots, export, ddl, csv_cell


def obj(**kwargs):
    return {'schema':'a','name':'T','kind':'table','columns':[{'name':'x','ordinal':1,'data_type':'integer','nullable':False}],**kwargs}


def snapshot(objects, **kwargs):
    return {'scope':['a'],'completeness':'visible_only','objects':objects,**kwargs}


def test_comparison_preserves_order_and_marks_absence_unknown():
    left = obj()
    right = obj(columns=[{'name':'y','ordinal':1,'data_type':'text'}])
    assert compare_objects(left,right)=={'status':'modified','changed_fields':['columns']}
    assert compare_objects(left,left)['status']=='unchanged'
    assert compare_snapshots(snapshot([left]),snapshot([]))[0]['status']=='unknown'
    assert compare_snapshots(snapshot([left]),snapshot([],completeness='complete'))[0]['status']=='removed'
    assert compare_snapshots(snapshot([]),snapshot([left]))[0]['status']=='unknown'
    assert compare_snapshots(snapshot([],completeness='complete'),snapshot([left]))[0]['status']=='added'
    assert compare_snapshots(snapshot([left]),snapshot([],scope=['b'],completeness='complete'))[0]['status']=='unknown'


@pytest.mark.parametrize('value',['=1+1','+cmd','-x','@SUM(A1)','  =1','\tplain','\rplain','\nplain'])
def test_formula_injection(value):
    assert csv_cell(value).startswith("'")


def test_exports_sensitive_opt_in_and_markdown_html_escape():
    value = snapshot([obj(comment='secret',definition='secret',columns=[{'name':'=CMD()','comment':'secret','default':'secret','data_type':'<script>','ordinal':1}])])
    data,_ = export(value,'json')
    assert 'secret' not in data
    sensitive,_ = export(value,'json',True)
    assert 'secret' in sensitive
    csv,_ = export(value,'csv')
    assert "'=CMD()" in csv
    markdown,_ = export(value,'markdown')
    assert '<script>' not in markdown and '&lt;script&gt;' in markdown
    assert value['objects'][0]['comment']=='secret'


def test_generated_ddl_quotes_original_names_and_labels_provenance():
    text = ddl(obj(schema='A"B',name='Mixed Name'))
    assert 'Generated' in text and 'incomplete' in text
    assert 'CREATE TABLE "A""B"."Mixed Name"' in text
    assert '"x" integer NOT NULL' in text


def test_scoped_absence_proof_and_partial_attributes():
    a=snapshot([obj()])
    b=snapshot([],absence_proof=[{'schema':'a','kind':'table'}])
    assert compare_snapshots(a,b)[0]['status']=='removed'
    assert compare_snapshots(b,a)[0]['status']=='added'
    partial=obj(columns_complete=False)
    assert compare_objects(partial,obj())['status']=='unknown'
    assert compare_snapshots(a,snapshot([],absence_proof=[{'schema':'a','kind':'view'}]))[0]['status']=='unknown'
