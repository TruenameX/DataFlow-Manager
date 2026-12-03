import asyncio
import json
from types import SimpleNamespace

import pytest
from dataflow_manager.metadata import catalog
from dataflow_manager.metadata.runner import MetadataRunner, CollectionError


class Cursor:
    def __init__(self, values):
        self.values = iter(values)
        self.statements = []
        self.current = None
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def execute(self, query, params=None):
        self.statements.append((query, params))
        self.current = None
    def fetchmany(self, size):
        if self.current is None:
            self.current = list(next(self.values))
        values,self.current=self.current[:size],self.current[size:]
        return values
    def fetchall(self):
        return next(self.values)


def connection(values, version=140017):
    cursor = Cursor(values)
    return SimpleNamespace(info=SimpleNamespace(server_version=version), cursor=lambda **kw: cursor), cursor


def test_catalog_preserves_names_columns_and_composite_key_order():
    c, cursor = connection([[{'name':'Схема "A"','accessible':True}],
        [{'oid':42,'schema':'Схема "A"','name':'Mixed Name','kind':'table'}],
        [{'owner':42,'ordinal':1,'name':'B','data_type':'integer'},
         {'owner':42,'ordinal':2,'name':'a','data_type':'text'}],
        [{'owner':42,'type':'p','column_names':['B','a']}],[],[],[],[]])
    result = catalog.collect(c, ['Схема "A"'])
    obj = result['objects'][0]
    assert obj['name']=='Mixed Name'
    assert [v['name'] for v in obj['columns']]==['B','a']
    assert obj['constraints'][0]['column_names']==['B','a']
    assert result['completeness']=='visible_only'
    assert cursor.statements[0][0]=='BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY'
    assert cursor.statements[-1][0]=='ROLLBACK'
    assert cursor.statements[5][0]==catalog.SCHEMAS
    assert cursor.statements[6][1]==(['Схема "A"'],)


@pytest.mark.parametrize('version',[130000,150000,160000,170000,190000])
def test_unverified_versions_rejected(version):
    c, _ = connection([], version)
    with pytest.raises(catalog.CatalogFailure,match='unsupported_version'):
        catalog.collect(c,['public'])


def test_scope_denied_and_result_limit_rollback():
    c, cursor = connection([[{'name':'private','accessible':False}]])
    with pytest.raises(catalog.CatalogFailure,match='scope_unavailable'):
        catalog.collect(c,['private'])
    assert cursor.statements[-1][0]=='ROLLBACK'
    c, cursor = connection([[{'name':'public','accessible':True}], [{'oid':1}]*5001])
    with pytest.raises(catalog.CatalogFailure,match='result_limit'):
        catalog.collect(c,['public'])
    assert cursor.statements[-1][0]=='ROLLBACK'


def test_discovery_does_not_read_objects():
    c, cursor = connection([[{'name':'public','accessible':True}]],180006)
    assert catalog.collect(c,[],discover=True)['server_version']==180006
    assert not any(q==catalog.OBJECTS for q,p in cursor.statements)


def test_catalog_text_bounds():
    with pytest.raises(catalog.CatalogFailure, match='result_limit'):
        catalog._bounded({'default':'x'*16385})


def test_fixed_queries_never_interpolate_user_identifiers():
    for query in [catalog.SCHEMAS,catalog.OBJECTS,catalog.COLUMNS,catalog.CONSTRAINTS,
                  catalog.INDEXES,catalog.SEQUENCES,catalog.TYPES,catalog.COVERAGE]:
        assert 'LIMIT ' in query
        assert 'pg_catalog.' in query
        assert not any(word in query.upper().split() for word in ['ANALYZE','INSERT','UPDATE','DELETE','CREATE','DROP'])


def test_runner_admission_and_shutdown(monkeypatch):
    async def scenario():
        runner = MetadataRunner()
        runner.active.update(['a','b'])
        with pytest.raises(CollectionError,match='collection_busy'):
            await runner.run('c',{})
        runner.active.clear()
        await runner.shutdown()
        with pytest.raises(CollectionError,match='collection_busy'):
            await runner.run('a',{})
    asyncio.run(scenario())


def test_failed_spawn_releases_slot_without_quarantine(monkeypatch):
    async def fail(*args,**kwargs):
        raise OSError('synthetic spawn failure')
    monkeypatch.setattr(asyncio,'create_subprocess_exec',fail)
    async def scenario():
        runner=MetadataRunner()
        with pytest.raises(CollectionError,match='worker_failed'):
            await runner.run('source',{})
        assert not runner.active and not runner.tasks and not runner.closing
    asyncio.run(scenario())


def test_catalog_text_bounds_are_utf8_bytes():
    with pytest.raises(catalog.CatalogFailure,match='result_limit'):
        catalog._bounded({'comment':'Я'*8193})


def test_worker_independent_wall_fence_terminates_stalled_operation():
    """Use a real OS signal/owned process, accelerate only the clock in test."""
    import signal
    import subprocess
    import sys
    program = '''
import json,signal,time
from dataflow_manager.metadata import worker
arm=signal.setitimer
def accelerated(kind,seconds):
    assert kind==signal.ITIMER_REAL and seconds==58
    print(json.dumps({'wall_budget':seconds}),flush=True)
    return arm(kind,.2)
signal.setitimer=accelerated
worker.execute=lambda payload: time.sleep(20)
worker.main()
'''
    result=subprocess.run([sys.executable,'-B','-c',program],input=b'{}',capture_output=True,timeout=4)
    assert result.returncode == -signal.SIGALRM
    assert json.loads(result.stdout)=={'wall_budget':58}
