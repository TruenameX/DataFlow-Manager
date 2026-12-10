"""Independent exact-value native integration for both real relational servers."""
from datetime import date,datetime,timezone
from decimal import Decimal
from ipaddress import ip_network
import json
from pathlib import Path
import socket
import threading
import time
from uuid import uuid4
from mysql_stand import ROOT,load,docker
from dataflow_manager.connectors.configuration import MySQLConfig,MariaDBConfig,PasswordAuth
from dataflow_manager.connectors.mysql import MySQLConnector,MariaDBConnector,quote_identifier
from dataflow_manager.connectors.sdk import ConnectorError,Operation
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget


def client(ident,role='app',*,host='127.0.0.1',policy=None,auth=None,ca_file=None):
    state,_=load();private=Path(state['private_dir']);resource=state['resources'][ident]
    if auth is None:
        value=json.loads((private/ident/('admin-auth.json' if role=='admin' else 'auth.json')).read_text())
        if role=='readonly':value['username']='readonly'
        auth=PasswordAuth.model_validate(value)
    conf=MySQLConfig if ident=='mysql' else MariaDBConfig
    cls=MySQLConnector if ident=='mysql' else MariaDBConnector
    policy=policy or NetworkPolicy((NetworkTarget(host,frozenset({resource['port']}),(ip_network('127.0.0.1/32'),)),))
    return cls(conf(host=host,port=resource['port'],database='synthetic'),auth,policy=policy,ca_file=ca_file or state['ca_file'])


def require(value,name):
    if not value:raise AssertionError(name)


def error_code(call,expected):
    try:call()
    except ConnectorError as error:require(error.code==expected,'ERROR_'+expected+'_'+error.code)
    else:raise AssertionError('EXPECTED_'+expected)


def operation(mode='append'):
    return Operation(write_granted=True,confirmed=True,mode=mode,privileges=frozenset({'insert','update'}))


def main():
    state,_=load();private=Path(state['private_dir']);results={};suffix=uuid4().hex[:16]
    for ident,resource in state['resources'].items():
        info=json.loads(docker('inspect',resource['container_id']))[0]
        require(info['Config']['Labels']['dfm.test.run']==state['run_id'],'STAND_IDENTITY')
        checks={};admin=client(ident,'admin');app=client(ident);tables=[]
        ledger=private/('native_fixture_'+ident+'_'+suffix+'.json')
        def q(sql,parameters=None):
            with admin.client.cursor() as c:c.execute(sql,parameters);return c.fetchall()
        def create(name,definition):
            table='r052_'+suffix+'_'+name;tables.append(table)
            ledger.write_text(json.dumps({'purpose':'v052_native_fixture','connector_id':ident,'namespace':'r052_'+suffix,'tables':tables,'cleanup_confirmed':False}))
            q('CREATE TABLE '+quote_identifier(table)+' '+definition);admin.client.commit();return table
        def rows(table,fields):return [r for batch in app.read_batches({'name':table},fields,batch_rows=2) for r in batch]
        try:
            app.check();checks['tls_check_limited_credentials']='PASS'
            defaults=create('defaults','(id INT NOT NULL PRIMARY KEY,at TIMESTAMP(6) DEFAULT CURRENT_TIMESTAMP(6),computed INT GENERATED ALWAYS AS (id+1) STORED,b16 BIT(16),b5 BIT(5)) ENGINE=InnoDB')
            meta=app.metadata({'name':defaults});cols={c['name']:c for c in meta['columns']}
            require(not cols['at']['generated'] and cols['at']['has_default'] and cols['computed']['generated'],'DEFAULT_VS_COMPUTED')
            at=datetime(2026,1,1,1,2,3,456789,tzinfo=timezone.utc)
            fields=('id','at','b16','b5');values=(1,at,b'\x00\x01',b'\x01')
            app.begin_write({'name':defaults},fields,operation());app.write_batch([values]);app.commit()
            require(rows(defaults,fields)==[values],'EXPLICIT_DEFAULT_TIMESTAMP_AND_EXACT_BIT_BYTES')
            checks['default_expression_not_generated_and_exact_bit_width']='PASS'
            for b16,b5 in [(b'\x01',b'\x01'),(b'\x00\x01',b'')]:
                app.begin_write({'name':defaults},fields,operation())
                error_code(lambda:app.write_batch([(2,at,b16,b5)]),'conversion_error')
                require(app.rollback(),'BIT_WIDTH_ROLLBACK')
            require(rows(defaults,fields)==[values],'BIT_REJECT_NO_EFFECT')
            checks['short_empty_bit_values_rejected_no_padding']='PASS'

            bad=PasswordAuth(username='synthetic',password=uuid4().hex)
            error_code(lambda:client(ident,auth=bad),'authentication_error');checks['authentication_error_closed']='PASS'
            denied=NetworkPolicy(())
            try:client(ident,policy=denied)
            except Exception:pass
            else:raise AssertionError('NETWORK_ALLOWLIST_BYPASS')
            checks['network_policy_deny']='PASS'
            # Test resolver is controlled only here; production code pins the
            # physical socket while TLS verifies the configured DNS identity.
            original=socket.getaddrinfo
            def resolve(host,*args,**kwargs):
                if host in {'storage.test','wrong.test'}:resolved.append(host)
                return original('127.0.0.1' if host in {'storage.test','wrong.test'} else host,*args,**kwargs)
            resolved=[]
            socket.getaddrinfo=resolve
            try:
                named=client(ident,host='storage.test');named.check();named.close()
                require(resolved==['storage.test'],'NO_SECOND_DNS_RESOLUTION')
                error_code(lambda:client(ident,host='wrong.test'),'tls_error')
            finally:socket.getaddrinfo=original
            checks['pinned_dns_identity_and_wrong_hostname']='PASS'
            rich=create('native','''(id BIGINT UNSIGNED NOT NULL PRIMARY KEY, medium MEDIUMINT,
                amount DECIMAL(38,12),txt VARCHAR(80),bin VARBINARY(16),dt DATETIME(6),at TIMESTAMP(6) NULL,
                day DATE,flags BIT(5),choice ENUM('α','β'),nothing VARCHAR(10)) ENGINE=InnoDB''')
            fields=('id','medium','amount','txt','bin','dt','at','day','flags','choice','nothing')
            expected=[(2**64-1,-8388608,Decimal('12345678901234567890123456.123456789012'),'Привет 世界',b'\x00\xff\x80',
                datetime(2026,1,2,3,4,5,123456),datetime(2026,1,2,3,4,5,654321,tzinfo=timezone.utc),date(2026,1,2),b'\x1f','α',None)]
            app.begin_write({'name':rich},fields,operation());app.write_batch(expected);app.commit()
            require(rows(rich,fields)==expected,'NATIVE_EXACT_VALUES');checks['batch_append_uint64_decimal38_unicode_null_binary_temporal_exact']='PASS'
            metadata=app.metadata({'name':rich});require(any(c['native_type'].startswith('decimal(38,12)') for c in metadata['columns']),'NATIVE_PRECISION')
            checks['native_type_metadata_precision_nullable']='PASS'
            escaped=create('quoted`%table','(id INT NOT NULL PRIMARY KEY,`a``%b` VARCHAR(40)) ENGINE=InnoDB')
            app.begin_write({'name':escaped},('id','a`%b'),operation());app.write_batch([(1,'Кавычки')]);app.commit()
            require(rows(escaped,('id','a`%b'))==[(1,'Кавычки')],'QUOTED_IDENTIFIERS');checks['quoted_identifiers']='PASS'
            target=create('upsert','(id INT NOT NULL,part SMALLINT NOT NULL,txt VARCHAR(40),amount DECIMAL(18,6),derived INT GENERATED ALWAYS AS(id+part) STORED,PRIMARY KEY(id,part)) ENGINE=InnoDB')
            tf=('id','part','txt','amount')
            app.begin_write({'name':target},tf,operation());app.write_batch([(1,10,'before',Decimal('1.000001'))]);app.commit()
            app.begin_write({'name':target},tf,operation('upsert'),conflict_keys=('id','part'),update_columns=('txt','amount'))
            app.write_batch([(1,10,'после',None),(2,20,'new',Decimal('-0.000001'))]);app.commit()
            upsert_expected=[(1,10,'после',None),(2,20,'new',Decimal('-0.000001'))]
            require(sorted(rows(target,tf))==upsert_expected,'COMPOSITE_UPSERT_EXACT');checks['composite_upsert_exact_generated_omission']='PASS'
            chunks=list(app.read_batches({'name':target},tf,batch_rows=1))
            require(len(chunks)==2 and all(len(b)==1 for b in chunks),'BOUNDED_BATCH_READ');checks['multiple_bounded_native_batches']='PASS'
            app.begin_write({'name':target},tf,operation('upsert'),conflict_keys=('id','part'))
            app.write_batch([(3,30,'first',None)])
            error_code(lambda:app.write_batch([(3,30,'duplicate',None)]),'duplicate_target_keys')
            require(app.rollback(),'DUPLICATE_ROLLBACK_ACK');require(sorted(rows(target,tf))==upsert_expected,'DUPLICATE_NO_EFFECT')
            checks['duplicate_input_across_batches_full_rollback']='PASS'
            app.begin_write({'name':target},tf,operation())
            error_code(lambda:app.write_batch([(8,8,'x',None)]*10001),'resource_limit')
            require(app.rollback(),'BATCH_CAP_ROLLBACK');require(sorted(rows(target,tf))==upsert_expected,'BATCH_CAP_NO_EFFECT')
            checks['batch_resource_limit_no_effect']='PASS'
            app.begin_write({'name':rich},fields,operation())
            wrong=list(expected[0]);wrong[0]=1;wrong[1]=8388608
            error_code(lambda:app.write_batch([wrong]),'conversion_error');require(app.rollback(),'MEDIUMINT_BOUNDS_ROLLBACK')
            checks['native_mediumint_24bit_no_overflow']='PASS'
            multi=create('multiple_unique','(id INT NOT NULL PRIMARY KEY,other INT NOT NULL UNIQUE) ENGINE=InnoDB')
            error_code(lambda:app.begin_write({'name':multi},('id','other'),operation('upsert'),conflict_keys=('id',)),'unsupported_operation')
            require(rows(multi,('id','other'))==[],'MULTIPLE_UNIQUE_NO_EFFECT');checks['ambiguous_multiple_unique_rejected']='PASS'
            non_tx=create('nontransactional','(id INT NOT NULL PRIMARY KEY) ENGINE=MyISAM')
            error_code(lambda:app.begin_write({'name':non_tx},('id',),operation()),'unsupported_operation')
            require(rows(non_tx,('id',))==[],'NON_TX_NO_EFFECT');checks['non_innodb_write_rejected']='PASS'
            constrained=create('constraints','(id INT NOT NULL PRIMARY KEY,value INT CHECK(value>=0)) ENGINE=InnoDB')
            app.begin_write({'name':constrained},('id','value'),operation());app.write_batch([(1,1)])
            error_code(lambda:app.write_batch([(2,-1)]),'constraint_error');require(app.rollback(),'CONSTRAINT_ROLLBACK_ACK')
            require(rows(constrained,('id','value'))==[],'CONSTRAINT_ROLLBACK_EXACT');checks['constraint_failure_full_rollback']='PASS'
            error_code(lambda:app.begin_write({'name':target},tf,Operation(mode='append')),'write_forbidden');checks['explicit_target_authorization']='PASS'
            reader=client(ident,'readonly')
            try:
                reader.begin_write({'name':constrained},('id','value'),operation())
                error_code(lambda:reader.write_batch([(9,9)]),'write_forbidden');require(reader.rollback(),'READONLY_ROLLBACK')
            finally:reader.close()
            checks['native_readonly_write_denied']='PASS'
            parent=create('parent','(id INT NOT NULL,part INT NOT NULL,PRIMARY KEY(id,part)) ENGINE=InnoDB')
            child=create('child','(id INT NOT NULL PRIMARY KEY,pid INT,part INT,FOREIGN KEY(pid,part) REFERENCES '+quote_identifier(parent)+'(id,part)) ENGINE=InnoDB')
            require(len(app.metadata({'name':child})['foreign_keys'])==2,'COMPOSITE_FK_METADATA');checks['composite_fk_metadata']='PASS'
            view='r052_'+suffix+'_view';tables.append(view)
            q('CREATE VIEW '+quote_identifier(view)+' AS SELECT id,part FROM '+quote_identifier(parent));admin.client.commit()
            require(app.metadata({'name':view})['kind']=='view','VIEW_METADATA')
            page=app.discover(prefix='r052_'+suffix,limit=2);require(len(page['items'])==2 and page['cursor'],'PAGINATION')
            checks['views_discovery_pagination']='PASS'
            zero=create('zero_dates','(id INT NOT NULL PRIMARY KEY,day DATE) ENGINE=InnoDB')
            q("SET SESSION sql_mode=''");q('INSERT INTO '+quote_identifier(zero)+" VALUES(1,'0000-00-00')");admin.client.commit()
            q("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'")
            error_code(lambda:list(app.read_batches({'name':zero},('id','day'))),'conversion_error')
            app.close();app=client(ident);checks['legacy_zero_date_read_rejected_without_string_fallback']='PASS'
            # Schema drift is independently observed in a fresh metadata read;
            # engine compares immutable binding digest before begin_write.
            before=app.metadata({'name':parent});q('ALTER TABLE '+quote_identifier(parent)+' ADD changed INT');admin.client.commit()
            after=app.metadata({'name':parent});require(len(after['columns'])==len(before['columns'])+1,'SCHEMA_DRIFT');checks['schema_drift_metadata']='PASS'
            # Same-account native cancel does not require PROCESS/admin grant.
            cancelled=[]
            def slow():
                try:app._query('SELECT SLEEP(15),42 AS marker')
                except ConnectorError as e:cancelled.append(e.code)
            thread=threading.Thread(target=slow);thread.start();time.sleep(.4);app.cancel();thread.join(6)
            require(not thread.is_alive() and cancelled==['cancelled'],'NATIVE_QUERY_CANCELLATION');require(app.rollback(),'CANCEL_ROLLBACK_ACK')
            checks['native_cancel_read_without_admin']='PASS'
            app.close();app=client(ident)
            # Block target INSERT on a separate row lock, cancel that request,
            # and verify the loading transaction can still acknowledge rollback.
            q('INSERT INTO '+quote_identifier(constrained)+' VALUES(1,1)');admin.client.commit()
            q('START TRANSACTION');q('SELECT * FROM '+quote_identifier(constrained)+' WHERE id=1 FOR UPDATE')
            app.begin_write({'name':constrained},('id','value'),operation('upsert'),conflict_keys=('id',))
            errors=[]
            def blocked_write():
                try:app.write_batch([(1,99)])
                except ConnectorError as e:errors.append(e.code)
            thread=threading.Thread(target=blocked_write);thread.start();time.sleep(.4);app.cancel();thread.join(6)
            require(not thread.is_alive() and errors==['cancelled'],'NATIVE_LOAD_CANCELLATION');require(app.rollback(),'LOAD_CANCEL_ROLLBACK_ACK');admin.client.rollback()
            app.close();app=client(ident)
            require(rows(constrained,('id','value'))==[(1,1)],'CANCEL_NO_EFFECT');checks['native_cancel_load_confirmed_rollback']='PASS'
            contention=create('contention','(id INT NOT NULL PRIMARY KEY,value INT) ENGINE=InnoDB')
            q('INSERT INTO '+quote_identifier(contention)+' VALUES(1,1),(2,2)');admin.client.commit()
            first=client(ident);second=client(ident)
            try:
                for c in (first,second):c.begin_write({'name':contention},('id','value'),operation('upsert'),conflict_keys=('id',))
                first.write_batch([(1,11)])
                states=[]
                def concurrent():
                    try:second.write_batch([(1,22)]);states.append('written')
                    except ConnectorError as e:states.append(e.code)
                thread=threading.Thread(target=concurrent);thread.start();time.sleep(.3)
                require(thread.is_alive(),'CONCURRENT_UPSERT_LOCK');first.commit();thread.join(6)
                require(states==['written'] and not thread.is_alive(),'CONCURRENT_UPSERT_SERIALIZED');second.commit()
                require(sorted(rows(contention,('id','value')))==[(1,22),(2,2)],'CONCURRENT_UPSERT_EXACT')
                checks['concurrent_same_key_upserts_serialized_exact']='PASS'
            finally:first.close();second.close()
            first=client(ident);second=client(ident)
            try:
                for c in (first,second):c.begin_write({'name':contention},('id','value'),operation('upsert'),conflict_keys=('id',))
                first.write_batch([(1,31)]);second.write_batch([(2,32)])
                states=[]
                def conflicting(c,row):
                    try:c.write_batch([row]);states.append('written')
                    except ConnectorError as e:states.append(e.code)
                a=threading.Thread(target=conflicting,args=(first,(2,41)));b=threading.Thread(target=conflicting,args=(second,(1,42)))
                a.start();time.sleep(.2);b.start();a.join(6);b.join(6)
                require(not a.is_alive() and not b.is_alive() and sorted(states)==['deadlock','written'],'ACTUAL_NATIVE_DEADLOCK_NO_RETRY')
                require(first.rollback() and second.rollback(),'DEADLOCK_BOTH_SETTLED')
                require(sorted(rows(contention,('id','value')))==[(1,22),(2,2)],'DEADLOCK_NO_COMMITTED_EFFECT')
                checks['real_deadlock_closed_error_no_retry_rollback']='PASS'
            finally:first.close();second.close()
            # Inject loss after a real COMMIT; no retry and no rollback claim.
            app.begin_write({'name':constrained},('id','value'),operation());app.write_batch([(2,2)])
            original_commit=app.client.commit
            def lost_ack():original_commit();raise OSError('synthetic response lost')
            app.client.commit=lost_ack
            error_code(app.commit,'unknown_write_result');require(app.rollback() is False,'NO_FALSE_COMMIT_ROLLBACK');app.client.commit=original_commit
            probe=client(ident)
            try:require([r for b in probe.read_batches({'name':constrained},('id','value')) for r in b]==[(1,1),(2,2)],'ACTUAL_COMMIT_EXACT')
            finally:probe.close()
            checks['real_commit_lost_ack_unknown_no_retry']='PASS'
            results[ident]={'server_version':app.server_version,'driver':'PyMySQL1.2.0',
                'authentication_plugin':app.client._auth_plugin_name,'tls_version':app.client._sock.version(),
                'checks':checks,'fixture_tables':tables.copy()}
        finally:
            app.close();admin.client.rollback()
            for name in reversed(tables):
                require(name.startswith('r052_'+suffix+'_'),'OWNED_DROP_SCOPE')
                q(('DROP VIEW IF EXISTS ' if name.endswith('_view') else 'DROP TABLE IF EXISTS ')+quote_identifier(name))
            admin.client.commit();admin.close()
            ledger.write_text(json.dumps({'purpose':'v052_native_fixture','connector_id':ident,'namespace':'r052_'+suffix,'tables':tables,'cleanup_confirmed':True}))
    (ROOT/'tests/v052/mysql-live-results.json').write_text(json.dumps({'status':'PASS','results':results,'synthetic_only':True,'protected_resources_touched':False,'cleanup':'all UUID-owned test tables/views removed'},indent=2)+'\n')
    print('PASS both real MySQL/MariaDB native exact integration; checks recorded; owned fixtures cleaned')


if __name__=='__main__':
    try:main()
    except Exception:
        import traceback
        state,_=load();(Path(state['private_dir'])/'live-error.txt').write_text(traceback.format_exc())
        print('MYSQL_LIVE_FAILED');raise SystemExit(1)
