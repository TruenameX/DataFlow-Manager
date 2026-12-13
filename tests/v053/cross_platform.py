"""Saved-version v053 ETL against attested synthetic native servers only.

Profiles run sequentially after explicit owned-server activation. Server bootstrap
is deliberately absent. Evidence never includes record values or credentials.
"""
import argparse
import asyncio
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import sys
from time import monotonic
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/v05'))
from harness import Harness
from live_support import require
from scenarios import source, append_target, attr, column, edge
from dataflow_manager.connectors.service import ConnectionService
from dataflow_manager.connectors.metadata import relational_object, s3_object, ch_object, file_schema
from dataflow_manager.connectors.sdk import Operation
from dataflow_manager.pipelines.bindings import BindingRepository
from greenplum_live import client as gp_client, execute as gp_execute
from greenplum_stand import load as gp_load
from vertica_live import client as vt_client, grant as vt_grant
from vertica_stand import load as vt_load, sql as vt_sql

EXPECTED = [(Decimal('1'), 'alpha', Decimal('12.340001'), datetime(2026, 1, 1, 1, 2, 3, 456789)),
            (Decimal('2'), None, None, None),
            (Decimal('3'), 'Привет 世界', Decimal('-0.000001'), datetime(2026, 1, 2, 3, 4, 5))]
FIELDS = ('id', 'label', 'amount', 'stamp')
REPORT = ROOT / 'tests/v053/cross-platform-results.json'


def simple(left, right, mode='append'):
    graph = {'format_version': 1, 'nodes': [source('input', left)], 'edges': []}
    return append_target(graph, 'input', right, {c['name']: attr('input:' + column(left, c['name'])) for c in right['columns']},
                         mode=mode, keys=('id',) if mode == 'upsert' else (), updates=FIELDS[1:] if mode == 'upsert' else ())


async def main(profile, after=None):
    output = REPORT if after is None else REPORT.with_name('demo-'+profile+'.json')
    report = json.loads(output.read_text()) if output.exists() else {'results': {}}
    report.update(status='RUNNING', synthetic_only=True, protected_resources_touched=False,
                  record_rows_persisted_in_evidence=False)
    results = report['results']
    h = Harness('v053-cross-' + profile)
    service = ConnectionService(h.factory, h.sources._crypto)
    suffix = uuid4().hex
    private = ROOT / 'tests/v053/.private' / ('cross_' + suffix)
    private.mkdir(parents=True, mode=0o700)
    owned = []
    objects = []
    clients = {}
    connections = {}
    resources = {}
    verifiers = {}
    states = {}
    stack = ExitStack()
    storage = None
    oracle = None
    report['active_profile'] = profile

    def save():
        output.write_text(json.dumps(report, indent=2) + '\n')

    def register(ident, state, config, auth, method='password'):
        h.ca.write_bytes(h.ca.read_bytes() + Path(state['ca_file']).read_bytes())
        h.controller.policy[0]['ports'].append(state['port'])
        result = service.create_connection({'connector_id': ident, 'connector_config_version': 1,
            'name': 'Synthetic v053 ' + ident + ' ' + suffix, 'description': 'Isolated exact-value ETL fixture',
            'configuration': config, 'authentication_method': method, 'credentials': auth, 'read_enabled': True})
        h.source_ids.append(UUID(result['source_id']))
        connections[ident] = result
        resources[ident] = {'id': result['source_id'], 'configuration': config, 'credentials': auth, 'name': ident}
        return result

    def objbinding(c, obj, version):
        saved = service.publish_metadata(UUID(c['source_id']), c['revision'], {
            'format_version': 2, 'connector_id': c['connector_id'], 'server_version': version,
            'scope': ['synthetic'], 'completeness': 'visible_only', 'objects': [obj]})
        return h.sources._run(lambda repo: BindingRepository(repo).resolve(UUID(c['source_id']), UUID(saved['id']), 0))

    def binding(ident, name):
        # GP uses REPEATABLE READ; fresh lifecycle observes fixture DDL
        # committed after Connection Check, matching production operations.
        with (gp_client() if ident == 'greenplum' else vt_client()) as native_client:
            native = native_client.metadata({'name': name})
        c = connections[ident]
        return objbinding(c, relational_object(c['source_id'], native), native['server_version'])

    def fixture(ident, seed=False):
        name = 'cross_' + uuid4().hex[:20]
        state = states[ident]
        if ident == 'greenplum':
            with gp_client('admin') as admin:
                gp_execute(admin, 'CREATE TABLE etl."' + name + '" (id NUMERIC(9,0) NOT NULL PRIMARY KEY,label TEXT,amount NUMERIC(18,6),stamp TIMESTAMP(6)) DISTRIBUTED BY(id)')
                owned.append((ident, name))
                if seed:
                    with admin.connection.cursor() as cur:
                        cur.executemany('INSERT INTO etl."' + name + '" VALUES(%s,%s,%s,%s)', EXPECTED)
                admin.connection.commit()
        else:
            vt_sql(state, 'CREATE TABLE etl."' + name + '" (id NUMERIC(9,0) NOT NULL PRIMARY KEY ENABLED,label VARCHAR(80),amount NUMERIC(18,6),stamp TIMESTAMP(6)) ORDER BY id UNSEGMENTED ALL NODES;')
            owned.append((ident, name))
            vt_grant(state)
            if seed:
                with vt_client() as admin:
                    cur = admin.connection.cursor('list')
                    for row in EXPECTED:
                        cur.execute('INSERT INTO etl."' + name + '" VALUES(%s,%s,%s,%s)', row)
                    admin.connection.commit()
        return name, binding(ident, name)

    def pg_fixture(seed=False):
        item = h.fixture(h.pg18, ['CREATE TABLE etl.data(id NUMERIC(9,0) NOT NULL PRIMARY KEY,label TEXT,amount NUMERIC(18,6),stamp TIMESTAMP(6))'], write=not seed)
        if seed:
            with h.pg18.connect(item['database']) as conn:
                conn.cursor().executemany('INSERT INTO etl.data VALUES(%s,%s,%s,%s)', EXPECTED)
        return item, item['bindings']['data']

    def actual(ident, name):
        # Independent native SELECT bypasses DataReader conversion.
        if ident == 'greenplum':
            with gp_client() as c:
                return gp_execute(c, 'SELECT id,label,amount,stamp FROM etl."' + name + '" ORDER BY id')
        with vt_client() as c:
            cur = c.connection.cursor('list')
            cur.execute('SELECT id,label,amount,stamp FROM etl."' + name + '" ORDER BY id')
            return [tuple(row) for row in cur.fetchall()]

    async def execute(name, left, right, read, *, expected=EXPECTED, graph=None, strategy='auto', extra=None, required_kind=None):
        graph = graph or simple(left, right)
        started = monotonic()
        result = await h.run(graph, strategy=strategy, limits={'deadline_seconds': 120, 'disk_mb': 256, 'batch_rows': 2})
        rid = UUID(result['id'])
        if result['state'] != 'SUCCEEDED':
            detail = {'name': name, 'run': result}
            for method in ('events', 'nodes', 'targets'):
                detail[method] = await h.controller.db(method, rid)
            (private / 'engine-failure.json').write_text(json.dumps(detail, indent=2) + '\n')
        require(result['state'] == 'SUCCEEDED', name + '_' + str(result.get('error_code')))
        rows = read()
        require(sorted(rows, key=repr) == sorted(expected, key=repr), name + '_EXACT_VALUES')
        plan = await h.controller.plan(rid)
        outcomes = await h.controller.db('targets', rid)
        if required_kind is not None:require(any(s['kind']==required_kind for s in plan['stages']), 'REQUIRED_PHYSICAL_STAGE_' + required_kind)
        results[name] = {'status': 'PASS', 'run_id': str(rid), 'exact_destination_values': True,
                         'rows': len(rows), 'duration_seconds': round(monotonic()-started, 4), 'batch_rows': 2,
                         'target_outcomes': [{k:t[k] for k in ('node_id','state','rows_transferred','rows_committed','effects') if k in t} for t in outcomes], 'stage_kinds': [s['kind'] for s in plan['stages']], **(extra or {})}
        save()
        print('PASS ' + name + ' exact native destination values', flush=True)
        return result

    try:
        await h.start()
        for ident in (('greenplum',) if profile in {'gp', 'oracle'} else ('vertica',) if profile in {'vertica', 'aggregate'} else ('greenplum', 'vertica')):
            state, _ = gp_load() if ident == 'greenplum' else vt_load()
            states[ident] = state
            clients[ident] = stack.enter_context(gp_client() if ident == 'greenplum' else vt_client())
            clients[ident].check()
            report.setdefault('servers', {})[ident] = {'version': clients[ident].server_version, 'run_id': state['run_id']}
            authpath = Path(state['private_dir']) / 'auth.json' if ident == 'greenplum' else Path(state['auth_file'])
            register(ident, state, {'host': '127.0.0.1', 'port': state['port'], 'database': state['database'], 'schema_name': 'etl'}, json.loads(authpath.read_text()))
        if profile in {'gp', 'vertica'} and after is None:
            ident = 'greenplum' if profile == 'gp' else 'vertica'
            _, left = fixture(ident, True)
            pg, right = pg_fixture()
            await execute(ident + '_to_postgresql', left, right, lambda: h.rows(pg, 'SELECT id,label,amount,stamp FROM etl.data ORDER BY id'))
            if ident == 'greenplum':
                pg_push, push_target = pg_fixture()
                graph = {'format_version': 1, 'nodes': [source('input', left), {'id': 'filter', 'type': 'Filter', 'config': {'condition': {'kind': 'binary', 'op': '>=', 'left': attr('input:' + column(left, 'id')), 'right': {'kind': 'literal', 'data_type': 'numeric(9,0)', 'value': '2'}}}}], 'edges': [edge('input', 'filter')]}
                append_target(graph, 'filter', push_target, {c['name']: attr('input:' + column(left, c['name'])) for c in push_target['columns']})
                await execute('greenplum_engine_filter_pushdown_to_postgresql', left, push_target, lambda: h.rows(pg_push, 'SELECT id,label,amount,stamp FROM etl.data ORDER BY id'), expected=EXPECTED[1:], graph=graph, required_kind='greenplum_pushdown')
            _, left = pg_fixture(True)
            name, right = fixture(ident)
            await execute('postgresql_to_' + ident, left, right, lambda: actual(ident, name))
            name, right = fixture(ident, True)
            pg, left = pg_fixture(True)
            with h.pg18.connect(pg['database']) as conn:
                conn.execute("UPDATE etl.data SET label='updated 世界',amount=99.123456 WHERE id=1")
                conn.execute("INSERT INTO etl.data VALUES(4,'new',-8.123456,TIMESTAMP '2026-02-01 01:02:03.123456')")
            expected = [(Decimal(1), 'updated 世界', Decimal('99.123456'), EXPECTED[0][3]), EXPECTED[1], EXPECTED[2], (Decimal(4), 'new', Decimal('-8.123456'), datetime(2026, 2, 1, 1, 2, 3, 123456))]
            await execute('postgresql_to_' + ident + '_upsert', left, right, lambda: actual(ident, name), expected=expected, graph=simple(left, right, 'upsert'))
        if profile == 'bridge' and after is None:
            _, left = fixture('greenplum', True)
            name, right = fixture('vertica')
            await execute('greenplum_to_vertica', left, right, lambda: actual('vertica', name))
        if profile == 'oracle':
            sys.path.insert(0, str(ROOT / 'tests/v052'))
            from oracle_stand import load as oracle_load, sql as oracle_sql
            from oracle_live import client as oracle_client
            os_state, _ = oracle_load()
            oracle = (os_state, 'CROSS_' + uuid4().hex[:20].upper())
            username, name = os_state['username'], oracle[1]
            body = 'ALTER SESSION SET CONTAINER=FREEPDB1;\nCREATE TABLE "' + username + '"."' + name + '" ("id" NUMBER(9,0) NOT NULL PRIMARY KEY,"label" NVARCHAR2(80),"amount" NUMBER(18,6),"stamp" TIMESTAMP(6));\n'
            for row in EXPECTED:
                label = 'NULL' if row[1] is None else "UNISTR('" + ''.join(('\\' + format(ord(c), '04X')) if ord(c) > 127 else c for c in row[1]) + "')"
                stamp = 'NULL' if row[3] is None else "TO_TIMESTAMP('" + str(row[3]) + "','YYYY-MM-DD HH24:MI:SS.FF6')"
                body += 'INSERT INTO "' + username + '"."' + name + '" VALUES(' + str(row[0]) + ',' + label + ',' + ('NULL' if row[2] is None else str(row[2])) + ',' + stamp + ');\n'
            oracle_sql(os_state, body + 'COMMIT;')
            c = register('oracle', os_state, {'host': '127.0.0.1', 'port': os_state['port'], 'service_name': os_state['service_name']}, json.loads(Path(os_state['auth_file']).read_text()))
            with oracle_client() as oc:
                native = oc.metadata({'name': name})
            left = objbinding(c, relational_object(c['source_id'], native), native['server_version'])
            name, right = fixture('greenplum')
            await execute('oracle_to_greenplum', left, right, lambda: actual('greenplum', name))
        if profile in {'storage', 'aggregate'}:
            sys.path.insert(0, str(ROOT / 'tests/v051'))
            from live_adapters import clients as old_clients
            from dataflow_manager.connectors.formats import read_batches, write_batch
            import pyarrow as pa
            ch, s3, old, old_private = old_clients()
            storage = (ch, s3)
            for ident in ('clickhouse', 's3'):
                key = 'clickhouse' if ident == 'clickhouse' else 'minio'
                config = {'host': '127.0.0.1', 'port': old['resources'][key]['port']}
                if ident == 's3':config.update(bucket='dfm-synthetic', prefixes=['runs/'])
                state = {'port': old['resources'][key]['port'], 'ca_file': old['ca_file']}
                register(ident, state, config, json.loads((old_private / ('ch-auth.json' if ident == 'clickhouse' else 's3-auth.json')).read_text()), 'password' if ident == 'clickhouse' else 'access_key')
            cols = [{'name': 'id', 'data_type': 'numeric(9,0)', 'nullable': False}, {'name': 'label', 'data_type': 'text', 'nullable': True}, {'name': 'amount', 'data_type': 'numeric(18,6)', 'nullable': True}, {'name': 'stamp', 'data_type': 'timestamp(6) without time zone', 'nullable': True}]
            if profile == 'storage':
                key = 'runs/' + suffix + '/input.parquet';path = private / 'input.parquet'
                write_batch(path, pa.RecordBatch.from_pylist([dict(zip(FIELDS, r)) for r in EXPECTED], schema=file_schema(cols)), 'parquet')
                s3.put_new(key, path, Operation(write_granted=True, confirmed=True, mode='create', format='parquet', privileges=frozenset({'put_object'}), conditional_create_verified=True));objects.append(key);path.unlink()
                c = connections['s3'];left = objbinding(c, s3_object(c['source_id'], s3, {'name': key, 'format': 'parquet'}), 'native_minio')
                name, right = fixture('vertica')
                await execute('minio_parquet_to_vertica', left, right, lambda: actual('vertica', name))
                _, left = fixture('greenplum', True)
                right = objbinding(c, s3_object(c['source_id'], s3, {'name': 'runs/' + suffix + '/output/', 'format': 'parquet', 'columns': cols}), 'native_minio')
                def published():
                    effects = h.controller.store.run('targets', h.run_ids[-1])[0]['effects'];objects.extend(effects['created_objects']);rows=[]
                    for objkey in effects['published_objects']:
                        p = private / ('verify_' + uuid4().hex)
                        s3.download(objkey, p)
                        try:rows.extend(tuple(r[n] for n in FIELDS) for batch in read_batches(p, 'parquet', file_schema(cols)) for r in batch.to_pylist())
                        finally:p.unlink()
                    return rows
                await execute('greenplum_to_minio_parquet', left, right, published, graph=simple(left, right, 'create'))
            else:
                # Explicit cross-source UNION + Aggregate: MIN exact decimal, COUNT includes NULL rows.
                _, left = fixture('vertica', True)
                _, right = pg_fixture(True)
                graph = {'format_version': 1, 'nodes': [source('left', left), source('right', right)], 'edges': [edge('left', 'union', 'left'), edge('right', 'union', 'right'), edge('union', 'aggregate')]}
                for node, binding_source in zip(graph['nodes'], (left,right)):
                    node['config']['columns']=[column(binding_source,n) for n in ('id','amount')]
                graph['nodes'] += [{'id': 'union', 'type': 'Union', 'config': {'mode': 'all', 'fields': [{'id': n, 'name': n, 'left': 'left:' + column(left, n), 'right': 'right:' + column(right, n)} for n in ('id','amount')]}}, {'id': 'aggregate', 'type': 'Aggregate', 'config': {'group_by': ['union:id'], 'aggregates': [{'id': 'total', 'name': 'total', 'function': 'min', 'attribute': 'union:amount'}, {'id': 'n', 'name': 'n', 'function': 'count', 'attribute': None}]}}]
                name = 'v053_' + suffix;owned.append(('clickhouse', name));ch.client.command('CREATE TABLE ' + name + ' (id Decimal(9,0),total Nullable(Decimal(18,6)),n Int64) ENGINE=MergeTree ORDER BY tuple()')
                c = connections['clickhouse'];target = objbinding(c, ch_object(c['source_id'], ch.metadata(name)), ch.client.server_version)
                append_target(graph, 'aggregate', target, {'id': attr('union:id'), 'total': attr('aggregate:total'), 'n': attr('aggregate:n')})
                def chrows():return [tuple(v.decode('utf8') if isinstance(v, bytes) else v for v in row) for batch in ch.read_batches(name, ('id', 'total', 'n')) for row in batch]
                await execute('vertica_postgresql_aggregate_to_clickhouse', None, None, chrows, expected=[(row[0], row[2], 2) for row in EXPECTED], graph=graph)
        if after is not None:
            # Ready synthetic demos are declarative until Browser/user starts
            # them. The destination is newly created and empty, so independent
            # verification can prove Browser actually published all three rows.
            for ident in ('greenplum', 'vertica'):
                if ident not in clients:continue
                _, left = pg_fixture(True)
                name, target = fixture(ident)
                graph = simple(left, target, 'upsert')
                draft = h.pipelines.run('create', {'name': 'PostgreSQL → ' + ident + ' · synthetic Upsert', 'definition': graph}, write=True)
                pid = UUID(draft['id']);h.pipeline_ids.append(pid)
                h.pipelines.run('save_version', pid, draft['revision'], write=True)
                await h.controller.db('grant', {k:target[k] for k in ('source_id','snapshot_id','object_index')}, ['upsert'], write=True)
                resources[ident].update(dataset=name, snapshot=target['snapshot_id'], pipeline=str(pid))
                verifiers[ident] = lambda ident=ident,name=name:actual(ident,name)
            # Only one execution admission/recovery owner is active at a time.
            # The callback can launch the installed application on these exact
            # fixtures and keep it alive as a selected preview profile.
            await h.controller.shutdown();h.controller=None
            await after(h, {k:v for k,v in resources.items() if k in verifiers}, verifiers, profile=profile)
        report.pop('failed_profile',None)
        report['status'] = 'PARTIAL_VERIFIED';save()
    except BaseException:
        import traceback
        (private / 'error.txt').write_text(traceback.format_exc());report['status'] = 'INCOMPLETE';report['failed_profile'] = profile;save();raise
    finally:
        errors=[]
        for ident, name in reversed(owned):
            try:
                if ident == 'greenplum':
                    with gp_client('admin') as admin:gp_execute(admin, 'DROP TABLE etl."' + name + '"');admin.connection.commit()
                elif ident == 'vertica':vt_sql(states[ident], 'DROP TABLE etl."' + name + '" CASCADE;')
                elif storage:storage[0].client.command('DROP TABLE ' + name)
            except Exception:errors.append(ident + '_owned_table')
        if oracle:
            try:
                from oracle_stand import sql as oracle_sql
                state, name = oracle;oracle_sql(state, 'ALTER SESSION SET CONTAINER=FREEPDB1;\nDROP TABLE "' + state['username'] + '"."' + name + '" PURGE;')
            except Exception:errors.append('oracle_owned_table')
        if storage:
            for key in set(objects):
                assert key.startswith('runs/' + suffix + '/')
                try:storage[1]._call('delete_object', Key=key)
                except Exception:errors.append('owned_object')
            storage[0].close();storage[1].close()
        stack.close()
        try:await h.close()
        except Exception:errors.append('engine_harness_cleanup')
        report.setdefault('profile_cleanup', {})[profile] = 'PASS' if not errors else errors
        save()
        require(not errors, 'OWNED_FIXTURE_CLEANUP')

if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--profile', required=True, choices=['gp','vertica','bridge','oracle','storage','aggregate'])
    args=parser.parse_args()
    try:asyncio.run(main(args.profile))
    except Exception as error:print('V053_CROSS_FAILED ' + type(error).__name__, flush=True);raise SystemExit(1)
