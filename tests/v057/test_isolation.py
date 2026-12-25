from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from pathlib import Path
import runpy
import pytest


def test_single_application_across_handles(tmp_path):
    registry=runpy.run_path(str(Path(__file__).parents[2]/'gateway/service.py'))['Registry'](tmp_path)
    peer=registry.peer()
    barrier=Barrier(2)
    keys=[uuid4().hex for _ in range(2)]
    def launch(item):
        db,key=item
        barrier.wait()
        try:db.claim_launch(key,'a'*64)
        except ValueError:return None
        return key
    try:
        for key in keys:
            registry.register(key,'a'*64,60)
            registry.advance(key,0,'ACCEPTED')
        with ThreadPoolExecutor(max_workers=2) as pool:
            wins=list(filter(None,pool.map(launch,zip([registry,peer],keys))))
        assert len(wins)==1
        registry.advance(wins[0],1,'UNKNOWN')
        other=next(k for k in keys if k!=wins[0])
        with pytest.raises(ValueError):registry.claim_launch(other,'a'*64)
    finally:
        peer.db.close()
        registry.db.close()


@pytest.mark.parametrize('running',[False,True])
def test_failure_needs_external_stop(tmp_path,monkeypatch,running):
    gateway=Path(__file__).parents[2]/'gateway'
    monkeypatch.syspath_prepend(str(gateway))
    registry=runpy.run_path(str(gateway/'service.py'))['Registry'](tmp_path)
    lifecycle=runpy.run_path(str(gateway/'lifecycle.py'))
    from types import SimpleNamespace
    key=uuid4().hex
    try:
        registry.register(key,'e'*64,60)
        registry.advance(key,0,'ACCEPTED')
        registry.claim_launch(key,'e'*64)
        if running:
            registry.advance(key,1,'RUNNING','app-01-2')
        actor=lifecycle['IsolatedSupervisor'](SimpleNamespace(registry=registry,status=registry.status),key,'e'*64,4)
        with pytest.raises(ValueError):actor.poll(failed=True)
        assert registry.status(key)['state']==('RUNNING' if running else 'ACCEPTED')
        assert actor.poll(failed=True,stopped=True)=='FAILED'
        assert actor.poll(failed=True,stopped=True)=='FAILED'
        assert not registry.db.execute('SELECT 1 FROM deliveries').fetchone()
        assert not registry.db.execute('SELECT 1 FROM fenced').fetchone()
    finally:
        registry.db.close()
