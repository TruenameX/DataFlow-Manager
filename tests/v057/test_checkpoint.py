"""Production entry points must not inherit a saved engineering admission."""
import asyncio
import runpy
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import pytest

from dataflow_manager.execution import distributed, spark
from dataflow_manager.execution.controller import ExecutionController
from dataflow_manager.execution.domain import ExecutionError, digest


def test_production_start_worker_and_recovery(tmp_path, monkeypatch):
    app, _ = runpy.run_path(str(Path(__file__).parents[1] / 'v05/test_api.py'))['application']()
    ctl = object.__new__(ExecutionController)
    app.state._dfm_execution = ctl
    ctl.engineering = None
    ctl.policy = []
    ctl.root = tmp_path
    ctl.blocked = ctl.closing = False
    ctl.owner = uuid4()
    ctl.lease = SimpleNamespace(pid=10001, check=lambda: None)
    ctl.lock, ctl.wake = asyncio.Lock(), asyncio.Event()
    run = uuid4()
    plan = dict(engine=dict(cluster='demo'), limits=dict(threads=2))
    remote = dict(plan=plan, fingerprint=digest(plan), sources=['s'])
    spec = dict(distributed=remote, workspace_root_digest=digest(str(tmp_path)),
                definition={}, physical_plan=dict(targets=[dict(node_id='t')]))
    export = dict(cluster='demo', sources=['s'], fingerprint=digest(plan), operation=run.hex)
    saved = dict(**export, scope='isolated_engineering', blocked=None, export_authorized=True)
    ready = dict(checked_at_unix=time.time(), distributed=saved)
    row = SimpleNamespace(state='READY', readiness=ready)
    active = []
    gateway = Mock()
    gateway.close_missing.return_value = dict(state='RUNNING')
    gateway.recover.return_value = dict(state='UNKNOWN', cleanup='PENDING')
    monkeypatch.setattr(distributed, 'client_for', lambda *_: gateway)
    monkeypatch.setattr(spark, 'profiles', lambda: {})
    repo = Mock()
    repo.db.side_effect = lambda fn: fn(SimpleNamespace(scalar=lambda sql, p: p['pid'] == ctl.lease.pid))
    repo.get.return_value = row
    repo.specification.return_value = spec
    repo.update.side_effect = lambda _, **kw: vars(row).update(kw)

    async def db(method, *args, **kwargs):
        if callable(method):
            return method(repo)
        return {'by_key': None, 'active': active, 'specification': spec, 'targets': []}[method]

    ctl.db = db

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://127.0.0.1/api/v1/execution/') as client:
            catalog = (await client.get('backends')).json()
            assert catalog['default'] == 'local' and catalog['engineering'] is None
            assert catalog['blocked'] == 'infrastructure_acceptance_pending'
            body = dict(confirmed_targets=['t'], acknowledge_effects=True,
                        idempotency_key=str(uuid4()), export=export)
            response = await client.post(f'runs/{run}/start', json=body)
            assert response.status_code == 422 and response.json()['error']['code'] == 'resource_limit'
            assert (await client.post(f'runs/{run}/start', json=dict(body, engineering=True))).status_code == 422
            repo.update.assert_not_called()
            assert not ctl.wake.is_set()
        with pytest.raises(ExecutionError) as error:
            distributed.worker_exchange(dict(specification=spec, run_id=str(run), readiness=ready,
                                             spark_profile={'engineering': ctl.permit(spec, run)}), None)
        assert error.value.code == 'resource_limit'
        saved['intent'] = remote['fingerprint']
        row.state = 'RUNNING'
        active.append(dict(id=str(run), readiness=ready, worker_pid=None, worker_nonce=None))
        await ctl.recover()
        assert ctl.blocked and row.state == 'RECOVERY_REQUIRED' and not row.cleanup_confirmed
        assert gateway.method_calls == [call.close_missing(run.hex, remote['fingerprint']),
                                        call.cancel(run.hex), call.recover(run.hex, remote['fingerprint'])]
        assert not ctl.wake.is_set()

    asyncio.run(scenario())
