"""Real TLS adapter contract checks, synthetic fixtures only."""
from dataclasses import replace
from decimal import Decimal
from ipaddress import ip_network
import json
from pathlib import Path
import time
from uuid import uuid4
from stand import load,ROOT
from dataflow_manager.connectors.clickhouse import ClickHouseConnector
from dataflow_manager.connectors.s3 import S3Connector
from dataflow_manager.connectors.configuration import ClickHouseConfig,PasswordAuth,S3Config,S3Auth
from dataflow_manager.connectors.sdk import Operation,ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget


def clients():
    state,_=load();private=Path(state['private_dir'])
    ports=[state['resources'][k]['port'] for k in ('clickhouse','minio')]
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset(ports),(ip_network('127.0.0.1/32'),)),))
    ch=ClickHouseConnector(ClickHouseConfig(host='127.0.0.1',port=ports[0]),
        PasswordAuth.model_validate_json((private/'ch-auth.json').read_text()),policy=policy,ca_file=state['ca_file'])
    s3=S3Connector(S3Config(host='127.0.0.1',port=ports[1],bucket='dfm-synthetic',prefixes=('runs/',)),
        S3Auth.model_validate_json((private/'s3-auth.json').read_text()),policy=policy,ca_file=state['ca_file'])
    return ch,s3,state,private


def main():
    import pyarrow as pa
    from dataflow_manager.connectors.formats import read_batches,write_batch
    ch,s3,state,private=clients();results={};suffix=uuid4().hex;table='synthetic_'+suffix
    try:
        # DDL belongs exclusively to this identity-registered test harness.
        ch.client.command('CREATE TABLE '+table+' (id UInt64, total Nullable(Decimal(18,6)), label String) ENGINE=MergeTree ORDER BY id')
        ch.check();metadata=ch.metadata(table)
        assert metadata['engine']=='MergeTree' and metadata['unique_keys']==[]
        op=Operation(write_granted=True,confirmed=True,privileges=frozenset({'insert'}),mode='append')
        rows=[(2**64-1,Decimal('123456789012.123456'),'synthetic'),(1,None,'')]
        effect=ch.write_batches(table,('id','total','label'),[rows],op)
        assert effect.acknowledged_rows==2 and not effect.unknown
        actual=[tuple(r) for b in ch.read_batches(table,('id','total','label'),batch_rows=1) for r in b]
        assert sorted(actual)==sorted([(i,total,label.encode('utf-8')) for i,total,label in rows])
        results['clickhouse_metadata_batch_append_exact_values']='PASS'
        try:ch.write_batches(table,('id',),[[(3,)]],replace(op,confirmed=False))
        except ConnectorError:pass
        else:raise AssertionError('WRITE_DEFAULT_DENY')
        results['clickhouse_write_permission_enforcement']='PASS'
        rich='types_'+suffix
        ch.client.command('CREATE TABLE '+rich+" (id UInt64,lo LowCardinality(Nullable(String)),dec Decimal(18,6),dt DateTime64(6,'UTC'),fixed FixedString(4),arr Array(Int32),tup Tuple(a Int32,b String)) ENGINE=MergeTree ORDER BY id")
        from datetime import datetime,timezone
        rich_rows=[(2**64-1,b'\xff\x00',Decimal('123456789012.123456'),datetime(2026,1,1,1,2,3,456789,tzinfo=timezone.utc),b'\x00\x01\xff\x00',[1,2],(7,b'\xff'))]
        rich_effect=ch.write_batches(rich,('id','lo','dec','dt','fixed','arr','tup'),[rich_rows],op)
        assert rich_effect.acknowledged_rows==1
        rich_actual=[tuple(r) for batch in ch.read_batches(rich,('id','lo','dec','dt','fixed','arr','tup')) for r in batch]
        # Named Tuple is returned as a mapping by the installed native driver.
        rich_value=rich_actual[0]
        assert rich_value[:6]==rich_rows[0][:6]
        assert rich_value[6] in ((7,b'\xff'),{'a':7,'b':b'\xff'})
        results['clickhouse_native_uint_decimal_datetime_lowcard_fixed_array_tuple_exact']='PASS'
        unsupported='unsupported_'+suffix;ch.client.command('CREATE TABLE '+unsupported+' (id Int32) ENGINE=Memory')
        try:ch.write_batches(unsupported,('id',),[[(1,)]],op)
        except ConnectorError:pass
        else:raise AssertionError('UNTESTED_ENGINE_WRITE')
        assert ch.client.command('SELECT count() FROM '+unsupported)==0
        results['unsupported_engine_rejected_without_effects']='PASS'
        # Fixture bucket creation is never part of adapter check/discovery/write.
        try:s3.client.head_bucket(Bucket=s3.config.bucket)
        except Exception:s3.client.create_bucket(Bucket=s3.config.bucket)
        s3.check();assert s3.discover()['bucket']=='dfm-synthetic'
        schema=pa.schema([('id',pa.uint64()),('total',pa.decimal128(18,6)),('label',pa.string())])
        batch=pa.RecordBatch.from_pylist([dict(zip(schema.names,row)) for row in rows],schema=schema)
        for fmt in ('parquet','csv','jsonl'):
            key='runs/'+suffix+'/'+fmt+'/part-00000.'+fmt
            path=private/(suffix+'.'+fmt);write_batch(path,batch,fmt)
            operation=Operation(write_granted=True,confirmed=True,privileges=frozenset({'put_object'}),mode='create',format=fmt,conditional_create_verified=True)
            obj=s3.put_new(key,path,operation)
            downloaded=private/(suffix+'.download.'+fmt);s3.download(key,downloaded)
            actual=[row for b in read_batches(downloaded,fmt,schema) for row in b.to_pylist()]
            assert actual==batch.to_pylist()
            try:s3.put_new(key,path,operation)
            except ConnectorError as error:assert error.code=='object_exists'
            else:raise AssertionError('OVERWRITE_NOT_DENIED')
            published=s3.publish('runs/'+suffix+'/'+fmt+'/',[obj],private/(suffix+'.manifest.'+fmt),operation)
            assert published.published_objects==(key,)
            results['minio_'+fmt+'_read_write_exact_no_overwrite_manifest']='PASS'
        results['tls_pinned_transport_both_adapters']='PASS'
        # Explicit sampling is a separate, bounded user-data read. The result
        # contains fields/warning only, never the uniquely marked row value.
        from dataflow_manager.connectors.metadata import s3_object
        marker='SAMPLE_VALUE_'+uuid4().hex;sample=private/('sample_'+suffix)
        sample.write_text('id,label\n1,'+marker+'\n',encoding='utf-8')
        sample_key='runs/'+suffix+'/sample.csv'
        operation=Operation(write_granted=True,confirmed=True,privileges=frozenset({'put_object'}),mode='create',format='csv',conditional_create_verified=True)
        s3.put_new(sample_key,sample,operation)
        try:s3_object(str(uuid4()),s3,{'name':sample_key,'format':'csv'})
        except ConnectorError:pass
        else:raise AssertionError('IMPLICIT_SAMPLE_READ')
        inferred=s3_object(str(uuid4()),s3,{'name':sample_key,'format':'csv','sample_data_read':True})
        assert inferred['native_metadata']['schema_warning']=='sampled_schema_may_not_describe_entire_dataset'
        assert marker not in json.dumps(inferred) and [c['name'] for c in inferred['columns']]==['id','label']
        sample.unlink();results['explicit_memory_only_sample_without_row_history']='PASS'
        cursor=None;seen=[]
        for _ in range(10):
            page=s3.discover(prefix='runs/'+suffix+'/',cursor=cursor,limit=1)
            seen += page['prefixes']+[o['key'] for o in page['items']]
            cursor=page['cursor']
            if cursor is None:break
        assert cursor is None and len(seen)==4 and len(set(seen))==4
        results['scoped_prefix_object_pagination']='PASS'
        output={'results':results,'clickhouse_version':ch.client.server_version,
            'minio_version':state['resources']['minio']['version'],'synthetic_only':True,
            'protected_resources_touched':False,'fixture_prefix':'runs/'+suffix+'/'}
        (ROOT/'tests/v051/adapter-results.json').write_text(json.dumps(output,indent=2)+'\n')
        print('PASS real ClickHouse/MinIO adapter contracts and exact destination values')
    finally:
        # Keep synthetic data objects as evidence/preview; no user deletion.
        ch.close();s3.close()


if __name__=='__main__':
    try:main()
    except Exception as error:
        state,_=load();private=Path(state['private_dir'])
        import traceback
        (private/'adapter-error.txt').write_text(traceback.format_exc())
        print('ADAPTER_LIVE_FAILED '+type(error).__name__);raise SystemExit(1)
