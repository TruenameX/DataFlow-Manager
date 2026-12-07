"""Known Join/Union/aggregate/identifier results on isolated real PostgreSQL."""
import asyncio
from decimal import Decimal
import sys
from live_support import Harness,require
from scenarios import source,edge,column,attr,literal,binary,append_target
from dataflow_manager.pipelines.validation import validate_definition
from dataflow_manager.execution.domain import ExecutionError


async def main():
    h=Harness('relations');await h.start()
    async def exact(label,g,dst,query,expected,strategy='auto'):
        result=await h.run(g,strategy=strategy)
        h.report[label]={k:result[k] for k in ('state','error_code','metrics')};h.save()
        require(result['state']=='SUCCEEDED',label+'_RUN')
        require(h.rows(dst,query)==expected,label+'_EXACT_RESULT');h.passed(label,rows=len(expected))
    try:
        a=h.fixture(h.pg14,['CREATE TABLE etl.data(a integer,b integer,v text)',"INSERT INTO etl.data VALUES(1,1,'L11'),(1,2,'L12'),(2,1,'L21'),(NULL,1,'LN')"])
        b=h.fixture(h.pg18,['CREATE TABLE etl.data(a integer,b integer,v text)',"INSERT INTO etl.data VALUES(1,1,'R11'),(1,3,'R13'),(3,1,'R31'),(NULL,1,'RN')"])
        expected={'inner':[('L11','R11')],'left':[('L11','R11'),('L12',None),('L21',None),('LN',None)],
            'right':[('L11','R11'),(None,'R13'),(None,'R31'),(None,'RN')],
            'full':[('L11','R11'),('L12',None),('L21',None),('LN',None),(None,'R13'),(None,'R31'),(None,'RN')]}
        for kind in ('inner','left','right','full'):
            dst=h.fixture(h.pg18,['CREATE TABLE etl.data(l text,r text)'],write=True)
            left=a['bindings']['data'];right=b['bindings']['data']
            conditions=[binary('=',attr('l:'+column(left,k),input='left'),attr('r:'+column(right,k),input='right')) for k in ('a','b')]
            g={'format_version':1,'nodes':[source('l',left),source('r',right),{'id':'j','type':'Join','config':{'join_type':kind,'condition':binary('and',*conditions)}}],
                'edges':[edge('l','j','left'),edge('r','j','right')]}
            attrs=validate_definition(g)['schemas']['j'];lv=next(c['id'] for c in attrs if c['input_port']=='left' and c['input_id']=='l:'+column(left,'v'))
            rv=next(c['id'] for c in attrs if c['input_port']=='right' and c['input_id']=='r:'+column(right,'v'))
            append_target(g,'j',dst['bindings']['data'],{'l':attr(lv),'r':attr(rv)})
            await exact('cross_source_composite_'+kind,g,dst,'SELECT l,r FROM etl.data ORDER BY l NULLS LAST,r NULLS LAST',expected[kind])

        left=h.fixture(h.pg14,['CREATE TABLE etl.data(v integer)','INSERT INTO etl.data VALUES(1),(1),(NULL)'])
        right=h.fixture(h.pg18,['CREATE TABLE etl.data(v integer)','INSERT INTO etl.data VALUES(1),(2),(NULL)'])
        for mode,expected in [('all',[(1,),(1,),(1,),(2,),(None,),(None,)]),('distinct',[(1,),(2,),(None,)])]:
            dst=h.fixture(h.pg18,['CREATE TABLE etl.data(v integer)'],write=True)
            g={'format_version':1,'nodes':[source('l',left['bindings']['data']),source('r',right['bindings']['data']),
                {'id':'u','type':'Union','config':{'mode':mode,'fields':[{'id':'v','name':'v','left':'l:'+column(left['bindings']['data'],'v'),'right':'r:'+column(right['bindings']['data'],'v')}]}}],
                'edges':[edge('l','u','left'),edge('r','u','right')]}
            append_target(g,'u',dst['bindings']['data'],{'v':attr('u:v')})
            await exact('cross_source_union_'+mode,g,dst,'SELECT v FROM etl.data ORDER BY v NULLS LAST',expected)

        for stand in (h.pg14,h.pg18):
            data=h.fixture(stand,['CREATE TABLE etl.data(n numeric(12,2))','INSERT INTO etl.data VALUES(1.25),(2.50),(NULL)'])
            for strategy in ('postgres','local'):
                functions=['count','sum','min','max']+(['avg'] if strategy=='postgres' else [])
                dst=h.fixture(h.pg18,['CREATE TABLE etl.data('+','.join('"'+fn+'" '+('bigint' if fn=='count' else 'numeric') for fn in functions)+')'],write=True)
                b=data['bindings']['data'];g={'format_version':1,'nodes':[source('s',b),{'id':'agg','type':'Aggregate','config':{'group_by':[],
                    'aggregates':[{'id':fn,'name':fn,'function':fn,'attribute':'s:'+column(b,'n')} for fn in functions]}}],'edges':[edge('s','agg')]}
                append_target(g,'agg',dst['bindings']['data'],{fn:attr('agg:'+fn) for fn in functions})
                values={'count':2,'sum':Decimal('3.75'),'min':Decimal('1.25'),'max':Decimal('2.50'),'avg':Decimal('1.875')}
                await exact(f'pg{stand.version}_{strategy}_decimal_aggregates',g,dst,'SELECT * FROM etl.data',[tuple(values[fn] for fn in functions)],strategy)

        quoted='Weird" 表';key='Key " Ω';value='Value 字'
        data=h.fixture(h.pg14,['CREATE TABLE etl."Weird"" 表"("Key "" Ω" integer,"Value 字" text)',"INSERT INTO etl.\"Weird\"\" 表\" VALUES(1,'safe'),(2,'quoted')"])
        dst=h.fixture(h.pg18,['CREATE TABLE etl."Weird"" 表"("Key "" Ω" integer,"Value 字" text,CONSTRAINT "pk "" Ω" PRIMARY KEY("Key "" Ω"))'],write=True)
        from faults import simple
        g=simple(data['bindings'][quoted],dst['bindings'][quoted]);t=next(n for n in g['nodes'] if n['type']=='Target')
        t['config'].update(mode='upsert',conflict_keys=[column(dst['bindings'][quoted],key)],update_columns=[column(dst['bindings'][quoted],value)])
        await exact('quoted_unicode_identifiers_upsert',g,dst,'SELECT "Key "" Ω","Value 字" FROM etl."Weird"" 表" ORDER BY "Key "" Ω"',[(1,'safe'),(2,'quoted')])
        print('PASS Join4/Union2/aggregates PG14+18/quoted Unicode actual execution')
    finally:await h.close()


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('RELATIONS_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
