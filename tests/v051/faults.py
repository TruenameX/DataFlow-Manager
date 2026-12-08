"""Real write uncertainty, multipart cancellation and precise object comparisons."""
from hashlib import sha256
import json
import os
from uuid import uuid4
from live_adapters import clients
from stand import ROOT
from dataflow_manager.connectors.sdk import Operation,ConnectorError


def main():
    ch,s3,state,private=clients();suffix=uuid4().hex;results={}
    try:
        table='uncertain_'+suffix
        ch.client.command('CREATE TABLE '+table+' (id Int32) ENGINE=MergeTree ORDER BY id')
        original=ch.client.insert;calls=[]
        def lost(*a,**kw):
            calls.append(1);result=original(*a,**kw)
            if len(calls)==2:raise ConnectionResetError()
            return result
        ch.client.insert=lost
        effect=ch.write_batches(table,('id',),[[(11,)],[(22,)]],Operation(mode='append',write_granted=True,confirmed=True,privileges=frozenset({'insert'})))
        ch.client.insert=original
        assert effect.unknown and effect.acknowledged_rows==1 and effect.partial and len(calls)==2
        assert sorted(tuple(r) for b in ch.read_batches(table,('id',)) for r in b)==[(11,),(22,)]
        results['clickhouse_lost_actual_insert_response_no_retry_exact_rows']='PASS'
        local=private/('multipart_'+suffix);local.write_bytes(os.urandom(10*1024**2))
        op=Operation(mode='create',format='parquet',write_granted=True,confirmed=True,privileges=frozenset({'put_object'}),conditional_create_verified=True)
        key='runs/'+suffix+'/multipart.bin';journal=[]
        s3.upload_journal=lambda k,u,p:journal.append((k,u,p))
        published=s3.put_new(key,local,op)
        downloaded=private/('multipart_read_'+suffix);s3.download(key,downloaded)
        assert sha256(local.read_bytes()).digest()==sha256(downloaded.read_bytes()).digest()
        assert [p for _,_,p in journal]==['intent','created','completed']
        results['multipart_upload_exact_bytes_and_journal']='PASS'
        cancelled='runs/'+suffix+'/cancelled.bin';count=[0]
        def cancel():
            count[0]+=1
            if count[0]>=3:raise RuntimeError('synthetic_cancel')
        try:s3.put_new(cancelled,local,op,cancel=cancel)
        except RuntimeError:pass
        else:raise AssertionError('CANCEL_EXPECTED')
        assert not s3.uploads
        uploads=s3._call('list_multipart_uploads',Prefix=cancelled)
        assert not uploads.get('Uploads')
        results['multipart_cancellation_aborts_owned_upload']='PASS'
        # A lost completion response must never produce a second completion or upload.
        original=s3._call;complete=[];unknownkey='runs/'+suffix+'/unknown.bin'
        def lost_completion(method,**kw):
            result=original(method,**kw)
            if method=='complete_multipart_upload':complete.append(1);raise ConnectorError('connection_error')
            return result
        s3._call=lost_completion
        try:s3.put_new(unknownkey,local,op)
        except ConnectorError as error:assert error.code=='unknown_write_result'
        else:raise AssertionError('UNKNOWN_EXPECTED')
        s3._call=original
        assert len(complete)==1 and s3.metadata(unknownkey)['size']==local.stat().st_size
        # Completion succeeded, but abort sees NoSuchUpload: keep conservative
        # cleanup status until explicit journal-key recovery verifies no upload.
        s3.recover_uploads([unknownkey]);s3.uploads.clear()
        results['multipart_lost_completion_unknown_no_retry']='PASS'
        local.unlink();downloaded.unlink()
        (ROOT/'tests/v051/fault-results.json').write_text(json.dumps({'results':results,'synthetic_only':True,'protected_resources_touched':False},indent=2)+'\n')
        print('PASS real uncertain inserts / multipart / cancellation / exact object bytes')
    finally:ch.close();s3.close()


if __name__=='__main__':main()
