"""Safe reproducible all-component example from real repository bindings."""
from copy import deepcopy
from v02.browser_harness import require


def create_sample(request, bindings, name):
    a=bindings['Orders:orders'];b=bindings['Customers:customers'];target=bindings['Orders:totals']
    nodes=[];edges=[]
    def node(id,type,config):
        nodes.append({'id':id,'type':type,'label':id+' · '+type,'config':config})
    def edge(source,target,port='in'):
        edges.append({'id':source+'_'+target+'_'+port,'source':source,'source_port':'out','target':target,'target_port':port})
    def attr(id,input=None):return {'kind':'attribute','id':id,**({'input':input} if input else {})}
    def literal(type,value):return {'kind':'literal','data_type':type,'value':value}
    node('orders','Source',{'binding':a,'columns':['c1','c2','c3','c4']})
    node('customers','Source',{'binding':b,'columns':['c1','c2']})
    node('positive','Filter',{'condition':{'kind':'binary','op':'>','left':attr('orders:c3'),'right':literal('numeric','0')}})
    node('computed','Transform',{'fields':[{'id':'fee','name':'fee','expression':{'kind':'binary','op':'*','left':attr('orders:c3'),'right':literal('numeric','0.05')}}]})
    node('cast','Cast',{'fields':[{'attribute':'orders:c3','to':'numeric(18,2)'}]})
    node('tag','Constant',{'fields':[{'id':'origin','name':'origin','data_type':'text','value':'Sales'}]})
    node('project','Select',{'fields':[{'attribute':'orders:c2'},{'attribute':'orders:c3'},{'attribute':'orders:c4'}]})
    node('join','Join',{'join_type':'left','condition':{'kind':'binary','op':'=','left':attr('orders:c2','left'),'right':attr('customers:c1','right')}})
    for source,dest in [('orders','positive'),('positive','computed'),('computed','cast'),('cast','tag'),('tag','project')]:edge(source,dest)
    edge('project','join','left');edge('customers','join','right')
    code,p=request('POST','/api/v1/pipelines',{'name':name});require(code==201,'PIPELINE_CREATE')
    definition={'format_version':1,'nodes':nodes,'edges':edges}
    code,validation=request('POST',f'/api/v1/pipelines/{p["id"]}/validate',{'definition':definition});require(code==200,'STAGED_VALIDATE')
    joined={c['input_id']:c['id'] for c in validation['schemas']['join'] if c['input_port']=='left'}
    node('union','Union',{'mode':'all','fields':[
        {'id':'customer','name':'customer_id','left':joined['orders:c2'],'right':'orders:c2'},
        {'id':'amount','name':'amount','left':joined['orders:c3'],'right':'orders:c3'},
        {'id':'region','name':'region','left':joined['orders:c4'],'right':'orders:c4'}]})
    edge('join','union','left');edge('orders','union','right')
    node('aggregate','Aggregate',{'group_by':['union:customer','union:region'],'aggregates':[
        {'id':'total','name':'total','function':'sum','attribute':'union:amount'},
        {'id':'count','name':'count','function':'count'}]})
    node('sort','Sort',{'fields':[{'attribute':'union:customer','direction':'asc','nulls':'last'}]})
    node('distinct','Distinct',{})
    node('mapping','Mapping',{'binding':target,'fields':[
        {'target':'c1','expression':attr('union:customer')},
        {'target':'c2','expression':{'kind':'cast','to':'numeric(18,2)','arg':attr('aggregate:total')}},
        {'target':'c3','expression':attr('aggregate:count')},
        {'target':'c4','expression':attr('union:region')}]})
    node('target','Target',{'binding':target,'mode':'upsert','conflict_keys':['c1'],'update_columns':['c2','c3','c4']})
    for s,t in [('union','aggregate'),('aggregate','sort'),('sort','distinct'),('distinct','mapping'),('mapping','target')]:edge(s,t)
    layout={'nodes':{n['id']:{'x':(i%5)*330,'y':(i//5)*270} for i,n in enumerate(nodes)},'viewport':{'x':0,'y':0,'zoom':.5},'grid':True,'snap_to_grid':True}
    code,p=request('PATCH',f'/api/v1/pipelines/{p["id"]}',{'expected_revision':p['revision'],'definition':definition,'layout':layout})
    require(code==200,'PIPELINE_SAVE')
    if not p['validation']['structural_valid']:
        # Codes only: no metadata expressions, names or raw server diagnostics.
        codes=','.join(i['code'] for i in p['validation']['issues'] if i['severity']=='ERROR')
        raise RuntimeError('SAMPLE_INVALID_'+codes)
    code,version=request('POST',f'/api/v1/pipelines/{p["id"]}/versions',{'expected_revision':p['revision']});require(code==201,'VERSION_SAVE')
    code,plan=request('GET',f'/api/v1/pipelines/{p["id"]}/versions/1/plan');require(code==200 and not plan['execution_supported'],'LOGICAL_PLAN')
    code,preview=request('GET',f'/api/v1/pipelines/{p["id"]}/versions/1/preview');require(code==200 and preview['executed'] is False,'SQL_PREVIEW')
    require(all(len(f['source_ids'])<=1 for f in preview['fragments']),'CROSS_SOURCE_FRAGMENTS')
    code,p=request('GET',f'/api/v1/pipelines/{p["id"]}');require(code==200,'PIPELINE_GET')
    return deepcopy(p)
