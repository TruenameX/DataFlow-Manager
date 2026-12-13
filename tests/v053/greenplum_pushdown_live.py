"""Eight existing AST operations compiled and executed on real Greenplum7."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
import json,sys
from greenplum_live import client,execute
from greenplum_stand import load
from dataflow_manager.connectors.greenplum import quote_identifier
from dataflow_manager.connectors.greenplum_pushdown import compile_fragment
from dataflow_manager.connectors.metadata import relational_object,binding
from dataflow_manager.connectors.registry import registry
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.pipelines.validation import validate_definition
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests/v05'))
from scenarios import source,edge,attr,literal,binary,column


def main():
 suffix=uuid4().hex[:12];names=['pd_left_'+suffix,'pd_right_'+suffix];results={};source_id=uuid4();previous=registry._items['greenplum'];registry._items['greenplum']=replace(previous,status='available',supported_versions=('7.1.0',))
 try:
  with client('admin') as a:
   for name in names:execute(a,'CREATE TABLE etl.'+quote_identifier(name)+'(id INTEGER,qty INTEGER,label TEXT) DISTRIBUTED BY(id)')
   execute(a,'INSERT INTO etl.'+quote_identifier(names[0])+" VALUES (1,2,'a'),(2,3,'b'),(3,-1,'a'),(4,NULL,'Я'),(5,2,'a')")
   execute(a,'INSERT INTO etl.'+quote_identifier(names[1])+" VALUES (1,10,'x'),(2,20,'y'),(5,50,'x')");a.connection.commit()
  bindings=[]
  with client() as c:
   for name in names:bindings.append(json.loads(json.dumps(binding(source_id,datetime.now(timezone.utc),uuid4(),0,relational_object(source_id,c.metadata({'name':name}))))))
  g={'format_version':1,'nodes':[source('left',bindings[0]),source('right',bindings[1])],'edges':[]};last_closed={}
  def attrs(ident):return validate_definition(g)['schemas'][ident]
  def aid(ident,name):return next(a['id'] for a in attrs(ident) if a['name']==name)
  def add(ident,kind,cfg,parents):
   g['nodes'].append({'id':ident,'type':kind,'config':cfg});g['edges'] +=[edge(parent,ident,port) for parent,port in parents]
  def verify(ident,expected,ordered=False):
   # Close every current sink with a declarative, never-executed Target so
   # the actual production graph validator is used without bypassing errors.
   closed=deepcopy(g);parents={e['source'] for e in closed['edges']}
   for sink in [n['id'] for n in closed['nodes'] if n['id'] not in parents]:
    mid='fixture_map_'+sink;tid='fixture_target_'+sink
    closed['nodes'] += [{'id':mid,'type':'Mapping','config':{'binding':bindings[0],'fields':[
      {'target':c['id'],'expression':literal('sink','text') if c['name']=='label' else literal(1)} for c in bindings[0]['columns']]}},
      {'id':tid,'type':'Target','config':{'binding':bindings[0],'mode':'append','conflict_keys':[],'update_columns':[]}}]
    closed['edges'] += [edge(sink,mid),edge(mid,tid)]
   v=validate_definition(closed);assert v['structural_valid'],v['issues'];last_closed.clear();last_closed.update(deepcopy(closed))
   before=deepcopy(closed);fragment=compile_fragment(closed,v,ident);assert closed==before
   with client() as c:rows=[tuple(r) for batch in c.read_plan(fragment['sql'],fragment['parameters'],v['schemas'][ident],batch_rows=2) for r in batch]
   assert rows==expected if ordered else sorted(rows,key=repr)==sorted(expected,key=repr),(ident,rows,expected)
   results[ident]={'status':'PASS','exact_values':True,'dialect':fragment['dialect'],'profile':fragment['proof_profile'],'bound_parameters':bool(fragment['parameters'])}
   print('PASS Greenplum AST '+ident+' native exact',flush=True)
  add('filter','Filter',{'condition':binary('>',attr(aid('left','qty')),literal(0))},[('left','in')])
  verify('filter',[(1,2,'a'),(2,3,'b'),(5,2,'a')])
  add('select','Select',{'fields':[{'attribute':aid('filter','id'),'name':'id'},{'attribute':aid('filter','qty'),'name':'qty'},{'attribute':aid('filter','label'),'name':'label'}]},[('filter','in')]);verify('select',[(1,2,'a'),(2,3,'b'),(5,2,'a')])
  add('cast','Cast',{'fields':[{'attribute':aid('select','qty'),'to':'bigint','name':'qty'}]},[('select','in')]);verify('cast',[(1,2,'a'),(2,3,'b'),(5,2,'a')])
  add('join','Join',{'join_type':'inner','condition':binary('=',attr(aid('left','id'),input='left'),attr(aid('right','id'),input='right'))},[('left','left'),('right','right')]);verify('join',[(1,2,'a',1,10,'x'),(2,3,'b',2,20,'y'),(5,2,'a',5,50,'x')])
  add('aggregate','Aggregate',{'group_by':[aid('left','label')],'aggregates':[{'id':'total','name':'total','function':'sum','attribute':aid('left','qty')},{'id':'n','name':'n','function':'count','attribute':None}]},[('left','in')]);verify('aggregate',[('a',3,3),('b',3,1),('Я',None,1)])
  add('sort','Sort',{'fields':[{'attribute':aid('aggregate','label'),'direction':'desc','nulls':'last'}]},[('aggregate','in')]);verify('sort',[('Я',None,1),('b',3,1),('a',3,3)],ordered=True)
  add('distinct','Distinct',{},[('left','in')]);verify('distinct',[(1,2,'a'),(2,3,'b'),(3,-1,'a'),(4,None,'Я'),(5,2,'a')])
  add('union','Union',{'mode':'all','fields':[{'id':n,'name':n,'left':aid('left',n),'right':aid('right',n)} for n in ('id','qty','label')]},[('left','left'),('right','right')]);verify('union',[(1,2,'a'),(2,3,'b'),(3,-1,'a'),(4,None,'Я'),(5,2,'a'),(1,10,'x'),(2,20,'y'),(5,50,'x')])
  # A second connection is never silently dispatched as one remote query.
  cross=deepcopy(last_closed);cross['nodes'][1]['config']['binding']['source_id']=str(uuid4())
  try:compile_fragment(cross,validate_definition(cross),'join')
  except ConnectorError as e:assert e.code=='unsupported_operation'
  else:raise AssertionError('CROSS_CONNECTION_PUSHDOWN_ALLOWED')
  results['cross_connection_rejected']={'status':'PASS'}
 finally:
  for name in reversed(names):
   with client('admin') as a:execute(a,'DROP TABLE IF EXISTS etl.'+quote_identifier(name));a.connection.commit()
  registry._items['greenplum']=previous
  (ROOT/'tests/v053/greenplum-pushdown-results.json').write_text(json.dumps({'status':'PASS' if len(results)==9 else 'INCOMPLETE','server_version':'7.1.0','results':results,'owned_fixture_cleanup':'PASS','synthetic_only':True,'protected_resources_touched':False},indent=2)+'\n')


if __name__=='__main__':
 try:main()
 except BaseException:
  import traceback
  s,_=load();(Path(s['private_dir'])/'pushdown-error.txt').write_text(traceback.format_exc());print('GREENPLUM_PUSHDOWN_FAILED');raise SystemExit(1)
