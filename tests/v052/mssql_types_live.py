"""Real SQL Server native semantics beyond the bounded local ETL scalar set."""
from datetime import date,datetime,time,timezone,timedelta
from decimal import Decimal
import json
from pathlib import Path
from uuid import UUID,uuid4
from mssql_live import clients,execute
from mssql_stand import ROOT,load
from dataflow_manager.connectors.sdk import ConnectorError,Operation

def main():
    state,_=load();name='types_'+uuid4().hex[:12];dataset={'schema':'etl','name':name};results={}
    with clients(admin=True,database=state['database']) as owner:
        execute(owner,'CREATE TABLE etl.['+name+'](id int IDENTITY(1,1) PRIMARY KEY, rv rowversion, '+
            'flag bit NOT NULL,tiny tinyint NOT NULL,m money NOT NULL,f32 real NOT NULL,f64 float NOT NULL,'+
            'd date NOT NULL,t time(6) NOT NULL,dt datetime2(6) NOT NULL,dto datetimeoffset(6) NOT NULL,'+
            'u uniqueidentifier NOT NULL,b varbinary(8) NOT NULL,x xml NOT NULL,c nchar(2) NOT NULL,'+
            'computed AS (CONVERT(int,tiny)+1))')
        owner.connection.commit()
    fields=('flag','tiny','m','f32','f64','d','t','dt','dto','u','b','x','c')
    expected=(True,255,Decimal('123.4567'),.5,.125,date(2026,1,1),time(1,2,3,456789),datetime(2026,1,1,1,2,3,456789),
        datetime(2026,1,1,1,2,3,456789,tzinfo=timezone(timedelta(hours=3))),UUID('c3849e1b-7ca0-41f6-a135-cf15b88eaabc'),b'\x00\xff\x01','<a>Я</a>','Яa')
    try:
        with clients() as c:
            meta=c.metadata(dataset);types={x['name']:x for x in meta['columns']}
            assert types['rv']['universal_type'].kind.value=='binary' and types['rv']['universal_type'].length==8 and types['rv']['generated']
            assert types['id']['identity']=='always' and types['computed']['generated']=='stored'
            results['rowversion_binary_identity_computed_catalog']='PASS'
            c.begin_write(dataset,fields,Operation(write_granted=True,confirmed=True,mode='append'));count=c.write_batch([expected]);c.commit()
            assert count==1
            observed=[tuple(row) for batch in c.read_batches(dataset,fields,batch_rows=1) for row in batch]
            assert observed==[expected]
            generated=[tuple(row) for batch in c.read_batches(dataset,('id','rv','computed'),batch_rows=1) for row in batch]
            assert generated[0][0]==1 and isinstance(generated[0][1],bytes) and len(generated[0][1])==8 and generated[0][2]==256
            results['native_bit_uint_money_float_date_time_timestamp_offset_uuid_binary_xml_nchar_exact']='PASS'
            try:c.begin_write(dataset,('id','rv'),Operation(write_granted=True,confirmed=True,mode='append'))
            except ConnectorError as error:assert error.code=='write_forbidden'
            else:raise AssertionError('EXPECTED_GENERATED_WRITE_REJECTION')
            results['identity_rowversion_implicit_write_rejected']='PASS'
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,'ALTER TABLE etl.['+name+'] ADD nanos datetime2(7) NULL')
            execute(owner,"UPDATE etl.["+name+"] SET nanos='2026-01-01T00:00:00.1234567'");owner.connection.commit()
        with clients() as c:
            try:list(c.read_batches(dataset,('nanos',),batch_rows=1))
            except ConnectorError as error:assert error.code=='unsupported_operation'
            else:raise AssertionError('EXPECTED_PRECISION7_REJECTION')
        results['timestamp_precision7_rejected_before_driver_truncation']='PASS'
    finally:
        with clients(admin=True,database=state['database']) as owner:
            execute(owner,'DROP TABLE etl.['+name+']');owner.connection.commit()
    (ROOT/'tests/v052/mssql-types-results.json').write_text(json.dumps({'status':'PASS','server_version':state['server_version'],
        'results':results,'synthetic_only':True,'owned_fixture_dropped':name,'protected_resources_touched':False},indent=2)+'\n')
    print('PASS SQLServer rich native type semantics exact values')

if __name__=='__main__':
    try:main()
    except Exception as error:
        import traceback
        state,_=load();(Path(state['private_dir'])/'types-error.txt').write_text(traceback.format_exc())
        print('MSSQL_TYPES_FAILED '+type(error).__name__);raise SystemExit(1)
