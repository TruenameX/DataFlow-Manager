"""Pure storage-boundary rules; no source database or mock integration claims."""
from copy import deepcopy
from datetime import datetime,timezone
from uuid import uuid4
import json
import pytest

from dataflow_manager.pipelines.bindings import excerpt, BindingRepository
from dataflow_manager.pipelines.exports import export_pipeline,compare_versions
from dataflow_manager.pipelines.service import layout_value,text_values,EMPTY
from dataflow_manager.services.sources import ServiceError
from dataflow_manager.db.models import Pipeline,PipelineVersion


def obj():
    return {'schema':'Схема','name':'Quoted "Name','kind':'table',
        'columns':[{'ordinal':1,'name':'id','data_type':'numeric(12,2)','nullable':False,
                    'default':'private-definition','comment':'private-comment','identity':'','generated':''}],
        'constraints':[{'name':'PK','type':'p','column_names':['id'],'validated':True,'deferrable':False}],
        'definition':'private-ddl','comment':'private-comment'}


def binding():
    return excerpt(uuid4(),datetime(2026,1,1,tzinfo=timezone.utc),uuid4(),0,obj())


def test_structural_excerpt_excludes_confidential_catalog_text():
    value=binding()
    assert value['columns'][0]=={'id':'c1','name':'id','data_type':'numeric(12,2)','nullable':False,
                                'has_default':True,'identity':'','generated':''}
    assert value['unique_keys']==[{'name':'PK','columns':['c1'],'validated':True,'deferrable':False}]
    assert 'private' not in json.dumps(value)
    assert value['name']=='Quoted "Name'
    assert len(value['constraints_fingerprint'])==64
    changed=obj();changed['constraints'][0]['definition']='different target constraint'
    assert excerpt(uuid4(),datetime(2026,1,1,tzinfo=timezone.utc),uuid4(),0,changed)['constraints_fingerprint']!=value['constraints_fingerprint']


def test_exact_server_stored_excerpt_survives_retention_but_changes_are_resolved(monkeypatch):
    saved=binding();definition={'nodes':[{'id':'src','type':'Source','config':{'binding':saved}}]}
    class NoDatabase:
        def _run(self,callback):
            raise AssertionError('No database access for exact retained excerpt')
    repo=BindingRepository(NoDatabase())
    assert repo.canonicalize(definition,deepcopy(definition))==definition
    calls=[]
    monkeypatch.setattr(repo,'resolve',lambda *args:calls.append(args) or saved)
    changed=deepcopy(definition);changed['nodes'][0]['config']['binding']['name']='forged'
    assert repo.canonicalize(changed,definition)==definition
    assert len(calls)==1


def test_import_erases_unmapped_identities_and_resolves_only_explicit_binding(monkeypatch):
    saved=binding();definition={'nodes':[{'id':'src','type':'Source','config':{'binding':saved}}]}
    repo=BindingRepository(None)
    assert repo.canonicalize(definition,imported=True)['nodes'][0]['config']['binding'] is None
    calls=[]
    monkeypatch.setattr(repo,'resolve',lambda *args:calls.append(args) or saved)
    refs=[{'node_id':'src',**{k:saved[k] for k in ('source_id','snapshot_id','object_index')}}]
    assert repo.canonicalize(definition,imported=True,remaps=refs)==definition
    assert len(calls)==1


@pytest.mark.parametrize('layout',[{'nodes':{'missing':{'x':0}}},{'viewport':{'x':0,'y':0,'zoom':0}},
    {'nodes':{'n':{'x':float('nan')}}},{'nodes':{'n':{'password':'no'}}},{'grid':'true'}])
def test_layout_is_separate_bounded_and_numeric(layout):
    with pytest.raises(ServiceError):
        layout_value(layout,{'nodes':[{'id':'n'}]})


def test_ui_layout_defaults_and_names():
    assert layout_value(None,EMPTY)['viewport']['zoom']==1
    assert text_values('Поток','Описание')==('Поток','Описание')
    for name in ('',' x','a\n','postgresql://secret','a'*256):
        with pytest.raises(ServiceError):text_values(name,'')


def test_exports_escape_untrusted_text_and_graph_comparison_ignores_layout():
    value={'name':'<script>','description':'[link](javascript:bad)',
        'definition':{'format_version':1,'nodes':[{'id':'a','type':'Source','label':'<script>alert(1)</script>','config':{}}],'edges':[]},'layout':{}}
    svg,mime,_=export_pipeline(value,'svg')
    assert mime=='image/svg+xml' and '<script>' not in svg and '&lt;script&gt;' in svg
    md,_,_=export_pipeline(value,'markdown')
    assert '<script>' not in md
    exported=json.loads(export_pipeline(value,'json')[0]);assert exported['definition']==value['definition']
    a={**value,'number':1};b={**value,'number':2,'layout':{'viewport':{'x':5}}}
    comparison=compare_versions(a,b)
    assert comparison['items'][0]['status']=='unchanged' and comparison['layout_changed']


def test_storage_has_no_source_snapshot_foreign_keys():
    assert not list(Pipeline.__table__.foreign_keys)
    assert {str(f.column) for f in PipelineVersion.__table__.foreign_keys}=={'pipelines.id'}
