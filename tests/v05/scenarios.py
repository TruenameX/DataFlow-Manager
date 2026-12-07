"""Real PG14/18 exact-result scenarios, including every registry component."""
import asyncio
from copy import deepcopy
from decimal import Decimal
import sys

from live_support import Harness,require
from dataflow_manager.pipelines.validation import validate_definition


def edge(a,b,port='in'):
    return {'id':a+'_'+b+'_'+port,'source':a,'source_port':'out','target':b,'target_port':port}


def attr(identifier,**extra):return {'kind':'attribute','id':identifier,**extra}
def literal(value,type='integer'):return {'kind':'literal','value':value,'data_type':type}
def binary(op,left,right):return {'kind':'binary','op':op,'left':left,'right':right}
def call(name,*args):return {'kind':'call','name':name,'args':list(args)}
def column(binding,name):return next(c['id'] for c in binding['columns'] if c['name']==name)
def source(ident,binding):return {'id':ident,'type':'Source','config':{'binding':binding,'columns':[c['id'] for c in binding['columns']]}}


def append_target(graph,parent,binding,expressions,*,mode='append',keys=(),updates=()):
    graph['nodes'] += [
        {'id':'mapping','type':'Mapping','config':{'binding':binding,'fields':[{'target':column(binding,k),'expression':v} for k,v in expressions.items()]}},
        {'id':'target','type':'Target','config':{'binding':binding,'mode':mode,'conflict_keys':[column(binding,k) for k in keys],'update_columns':[column(binding,k) for k in updates]}}]
    graph['edges'] += [edge(parent,'mapping'),edge('mapping','target')]
    return graph


def all_nodes(left,right,target):
    g={'format_version':1,'nodes':[source('left',left),source('right',right)],'edges':[]}
    def add(ident,kind,cfg,parents):
        g['nodes'].append({'id':ident,'type':kind,'config':cfg})
        for parent,port in parents:g['edges'].append(edge(parent,ident,port))
    def named(node,name):return next(a['id'] for a in validate_definition(g)['schemas'][node] if a['name']==name)
    l=lambda name:'left:'+column(left,name)
    r=lambda name:'right:'+column(right,name)
    add('join','Join',{'join_type':'inner','condition':binary('=',attr(l('id'),input='left'),attr(r('id'),input='right'))},[('left','left'),('right','right')])
    qty=named('join','qty');category=named('join','category')
    add('filter','Filter',{'condition':binary('>',attr(qty),literal(0))},[('join','in')])
    add('select','Select',{'fields':[{'attribute':qty,'name':'qty'},{'attribute':category,'name':'category'}]},[('filter','in')])
    add('transform','Transform',{'fields':[{'id':'twice','name':'twice','expression':binary('*',attr(qty),literal(2))}]},[('select','in')])
    add('cast','Cast',{'fields':[{'attribute':qty,'to':'bigint','name':'qty'}]},[('transform','in')])
    add('constant','Constant',{'fields':[{'id':'tag','name':'tag','data_type':'text','value':'ok'}]},[('cast','in')])
    fields=[{'id':name,'name':name,'left':named('constant',name),'right':named('constant',name)} for name in ('category','twice','tag')]
    add('union','Union',{'mode':'all','fields':fields},[('constant','left'),('constant','right')])
    add('aggregate','Aggregate',{'group_by':['union:category'],'aggregates':[{'id':'total','name':'total','function':'sum','attribute':'union:twice'},
        {'id':'n','name':'n','function':'count','attribute':None}]},[('union','in')])
    add('sort','Sort',{'fields':[{'attribute':'aggregate:total','direction':'desc','nulls':'last'}]},[('aggregate','in')])
    add('distinct','Distinct',{},[('sort','in')])
    return append_target(g,'distinct',target,{'category':attr('union:category'),'total':attr('aggregate:total'),'n':attr('aggregate:n')})


INPUT=["CREATE TABLE etl.a(id integer PRIMARY KEY,qty integer,grp text)",
    "INSERT INTO etl.a VALUES(1,2,'a'),(2,3,'b'),(3,-1,'a'),(4,NULL,'c'),(5,2,'a')",
    'CREATE TABLE etl.b(id integer PRIMARY KEY,category text NOT NULL)',"INSERT INTO etl.b VALUES(1,'x'),(2,'y'),(5,'x')"]


async def main():
    h=Harness();await h.start()
    try:
        p14=h.fixture(h.pg14,INPUT)
        p18=h.fixture(h.pg18,INPUT)
        target=h.fixture(h.pg18,['CREATE TABLE etl.result(category text PRIMARY KEY,total bigint,n bigint)'],write=True)
        expected=[('x',16,4),('y',12,2)]
        for label,left,right,strategy in [('cross_source_pg14_pg18',p14['bindings']['a'],p18['bindings']['b'],'auto'),
            ('pg14_pushdown',p14['bindings']['a'],p14['bindings']['b'],'auto'),
            ('pg18_pushdown',p18['bindings']['a'],p18['bindings']['b'],'auto')]:
            g=all_nodes(left,right,target['bindings']['result'])
            # Independent target per run: no clearing or destructive load mode.
            if label!='cross_source_pg14_pg18':
                target=h.fixture(h.pg18,['CREATE TABLE etl.result(category text PRIMARY KEY,total bigint,n bigint)'],write=True)
                g=all_nodes(left,right,target['bindings']['result'])
            result=await h.run(g,strategy=strategy)
            h.report[label]={k:result[k] for k in ('state','error_code','metrics')};h.save()
            require(result['state']=='SUCCEEDED',label+'_RUN')
            actual=h.rows(target,'SELECT category,total,n FROM etl.result ORDER BY category')
            require(actual==expected,label+'_EXACT_RESULT')
            require(result['metrics']['rows_committed']==2,label+'_METRICS')
            h.passed(label,component_types=13,expected_rows=2,exact_result_verified=True)
        print('PASS all13components cross-source PG14/18 and both PostgreSQL pushdown strategies')
    finally:await h.close()


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('SCENARIOS_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
