"""Independent regressions for shared v052 code (not the reviewer's adapter)."""
import asyncio
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from dataflow_manager.connectors.datasets import DataType,TypeKind
from dataflow_manager.connectors.metadata import relational_object
from dataflow_manager.execution.controller import ExecutionController


def test_oracle_materialized_view_keeps_native_dataset_kind_and_identity():
    source=uuid4()
    metadata={'connector_id':'oracle','schema':'SYNTHETIC','name':'MV','kind':'materialized_view',
        'columns':[{'name':'ID','position':1,'native_type':'NUMBER(9,0)','universal_type':DataType(TypeKind.INT,'NUMBER(9,0)',bits=32),
            'nullable':True,'has_default':False,'identity':'','generated':''}],
        'unique_keys':[],'indexes':[],'foreign_keys':[],'checks':[],'native_metadata':{}}
    obj=relational_object(source,metadata)
    assert obj['kind']=='materialized_view'
    assert obj['path']==[['schema','SYNTHETIC'],['materialized_view','MV']]
    assert relational_object(source,deepcopy(metadata))['dataset_id']==obj['dataset_id']
    assert relational_object(source,{**metadata,'kind':'view'})['dataset_id']!=obj['dataset_id']


@pytest.mark.parametrize('connector',['oracle','mssql','mysql','mariadb'])
@pytest.mark.parametrize('state,count',[('COMMITTED',2),('COMMITTED',None),('ROLLED_BACK',None)])
def test_native_transaction_attestation_reconciles_effects(connector,state,count):
    async def scenario():
        identifier=uuid4();row=SimpleNamespace(state='IN_DOUBT',metrics={})
        values=[{'node_id':'target','state':'IN_DOUBT','rows_committed':None,
            'effects':{'strategy':'transactional_commit','acknowledged_rows':0,'unknown':True,'partial':False,
                'created_objects':[],'published_objects':[],'cleanup_confirmed':None,'pending_uploads':[]}}]
        class Repository:
            def db(self,query):
                return query(SimpleNamespace(scalar=lambda sql,params:params["pid"]==10001))
            def get(self,*_,**__):return row
            def targets(self,*_):return deepcopy(values)
            def target_update(self,_id,node,updated):
                assert node=='target';values[0].update(deepcopy(updated))
            def event(self,*_,**__):pass
            def update(self,_id,**updated):
                for k,v in updated.items():setattr(row,k,v)
                return {'state':row.state}
        repository=Repository();owner=object.__new__(ExecutionController)
        owner.lock=asyncio.Lock();owner.lease=SimpleNamespace(check=lambda:None,pid=10001);owner.current=None
        owner.root=Path('/tmp');owner.wake=asyncio.Event();owner.blocked=True
        spec={'physical_plan':{'targets':[{'node_id':'target','binding':{'connector_id':connector}}]}}
        async def db(method,*_,**__):
            if callable(method):return method(repository)
            if method=='active':return [] if row.state!='IN_DOUBT' else [{'id':str(identifier),'state':row.state,'cleanup_confirmed':True,'worker_pid':None,'worker_nonce':None}]
            if method=='specification':return spec
            raise AssertionError(method)
        owner.db=db
        await owner.resolve(identifier,str(identifier),[{'node_id':'target','state':state,'rows_committed':count}],True)
        effect=values[0]['effects']
        assert effect['unknown'] is False and effect['cleanup_confirmed'] is True
        assert effect['acknowledged_rows']==(count if state=='COMMITTED' else 0)
        assert values[0]['verification']=='operator_attestation'
        assert values[0]['state']==state
        assert not owner.blocked
    asyncio.run(scenario())
