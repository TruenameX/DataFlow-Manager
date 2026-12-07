"""Known independent expected values, both engines on real PG14 and PG18."""
import asyncio
from datetime import date,datetime,timezone
from decimal import Decimal
import sys
from live_support import Harness,require
from scenarios import source,edge,column,attr,literal,binary,call,append_target
from dataflow_manager.execution.domain import ExecutionError

DDL='''CREATE TABLE etl.data(id integer PRIMARY KEY,n numeric(12,2),flag boolean,s text,d date,ts timestamptz)'''
INPUT=[DDL,"""INSERT INTO etl.data VALUES
 (1,1.25,TRUE,' aB ','2026-01-02','2026-01-01 01:00:00+03'),
 (2,-2.50,FALSE,NULL,'2026-01-03','2026-01-02 03:04:05.123456+03'),
 (3,NULL,NULL,'',NULL,NULL),
 (-3,0.10,TRUE,E'\\tX\\t','2026-01-04','2026-01-04 00:00:00+00')"""]
TARGET='''CREATE TABLE etl.result(id integer PRIMARY KEY,co numeric(12,2),ni numeric(12,2),up text,lo text,tr text,
 cat text,sub text,rnd numeric(12,2),ab numeric(12,2),len integer,add_day date,diff integer,yr integer,
 and_null boolean,not_flag boolean,is_null boolean,choice text,quotient integer,ts timestamptz)'''
EXPECTED=[
 (-3,Decimal('.10'),Decimal('.10'),'\tX\t','\tx\t','\tX\t','\tX\t-', 'X\t',Decimal('.10'),Decimal('.10'),3,date(2026,1,6),3,2026,None,False,False,'yes',-1,datetime(2026,1,4,tzinfo=timezone.utc)),
 (1,Decimal('1.25'),None,' AB ',' ab ','aB',' aB -','aB',Decimal('1.30'),Decimal('1.25'),4,date(2026,1,4),1,2025,None,False,False,'yes',0,datetime(2025,12,31,22,tzinfo=timezone.utc)),
 (2,Decimal('-2.50'),Decimal('-2.50'),None,None,None,'-',None,Decimal('-2.50'),Decimal('2.50'),None,date(2026,1,5),2,2026,False,True,False,'no',1,datetime(2026,1,2,0,4,5,123456,tzinfo=timezone.utc)),
 (3,Decimal('0'),None,'','','','-','',None,None,0,None,None,None,None,None,True,'no',1,None),
]


def graph(binding,target):
    a=lambda name:attr('s:'+column(binding,name))
    expressions={
        'id':a('id'),'co':call('COALESCE',a('n'),literal('0','numeric(12,2)')),
        'ni':call('NULLIF',a('n'),literal('1.25','numeric(12,2)')),
        'up':call('UPPER',a('s')),'lo':call('LOWER',a('s')),'tr':call('TRIM',a('s')),
        'cat':call('CONCAT',a('s'),literal('-','text')),'sub':call('SUBSTRING',a('s'),literal(2),literal(2)),
        'rnd':call('ROUND',a('n'),literal(1)),'ab':call('ABS',a('n')),'len':call('LENGTH',a('s')),
        'add_day':call('DATE_ADD_DAYS',a('d'),literal(2)),'diff':call('DATE_DIFF_DAYS',a('d'),literal('2026-01-01','date')),
        'yr':call('EXTRACT_YEAR',a('ts')),'and_null':binary('and',a('flag'),literal(None,'boolean')),
        'not_flag':{'kind':'unary','op':'not','arg':a('flag')},'is_null':{'kind':'unary','op':'is_null','arg':a('n')},
        'choice':{'kind':'case','cases':[{'when':a('flag'),'then':literal('yes','text')}],'else':literal('no','text')},
        'quotient':binary('/',a('id'),literal(2)),'ts':a('ts')}
    g={'format_version':1,'nodes':[source('s',binding)],'edges':[]}
    return append_target(g,'s',target,expressions)


async def main():
    h=Harness('semantics');await h.start()
    try:
        for stand in (h.pg14,h.pg18):
            data=h.fixture(stand,INPUT)
            for strategy in ('postgres','local'):
                target=h.fixture(h.pg18,[TARGET],write=True)
                result=await h.run(graph(data['bindings']['data'],target['bindings']['result']),strategy=strategy)
                label=f'pg{stand.version}_{strategy}_known_scalar_semantics'
                h.report[label]={k:result[k] for k in ('state','error_code','metrics')};h.save()
                require(result['state']=='SUCCEEDED',label+'_RUN')
                actual=h.rows(target,'SELECT * FROM etl.result ORDER BY id')
                if actual!=EXPECTED:
                    # Safe differential coordinates only, never actual row data.
                    h.report['mismatches']=[{'row':i,'column':j} for i,(a,b) in enumerate(zip(actual,EXPECTED)) for j,(x,y) in enumerate(zip(a,b)) if x!=y];h.save()
                require(actual==EXPECTED,label+'_EXACT_EXPECTED')
                h.passed(label,rows=4,columns=20,independent_expected_values=True)
            target=h.fixture(h.pg18,['CREATE TABLE etl.result(id integer PRIMARY KEY,label text)'],write=True)
            g={'format_version':1,'nodes':[source('s',data['bindings']['data'])],'edges':[]}
            a=lambda name:attr('s:'+column(data['bindings']['data'],name))
            append_target(g,'s',target['bindings']['result'],{'id':a('id'),'label':call('CONCAT',a('flag'),literal('X','text'))})
            result=await h.run(g,strategy='postgres')
            require(result['state']=='SUCCEEDED','BOOLEAN_CONCAT_NATIVE')
            require(h.rows(target,'SELECT id,label FROM etl.result ORDER BY id')==[(-3,'tX'),(1,'tX'),(2,'fX'),(3,'X')],'BOOLEAN_CONCAT_EXACT')
            try:await h.run(g,strategy='local')
            except ExecutionError as error:require(error.code=='unsupported_profile','BOOLEAN_CONCAT_FAIL_CLOSED')
            else:raise RuntimeError('BOOLEAN_CONCAT_LOCAL_NOT_REJECTED')
            h.passed(f'pg{stand.version}_boolean_concat_native_and_local_rejected',rows=4)
        print('PASS PG14/18 PostgreSQL/local NULL decimal timezone string date integer semantics')
    finally:await h.close()


if __name__=='__main__':
    try:asyncio.run(main())
    except Exception as error:
        print('SEMANTICS_FAILED '+(str(error) if isinstance(error,RuntimeError) else type(error).__name__),file=sys.stderr);sys.exit(1)
