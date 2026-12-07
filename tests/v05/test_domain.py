import pytest
from dataflow_manager.execution.domain import Limits,ExecutionError,State,transition,terminal_outcome,digest


def test_state_commit_cancel_truth():
    assert transition('RUNNING','CANCEL_REQUESTED')=='CANCEL_REQUESTED'
    assert transition('CANCEL_REQUESTED','COMMITTING')=='COMMITTING'
    assert terminal_outcome([{'state':'COMMITTED'}],cancelled=True)=='SUCCEEDED'
    assert terminal_outcome([{'state':'COMMITTED'},{'state':'ROLLED_BACK'}],cancelled=True)=='PARTIAL'
    assert terminal_outcome([{'state':'COMMITTING'}],cancelled=True)=='IN_DOUBT'
    assert terminal_outcome([{'state':'ROLLED_BACK'}],cancelled=True)=='CANCELLED'
    with pytest.raises(ExecutionError):transition('SUCCEEDED','QUEUED')


@pytest.mark.parametrize('bad',[{'batch_rows':True},{'threads':3},{'disk_mb':10241},{'row_bytes':300000},{'memory_mb':1024,'rss_mb':512},{'deadline_seconds':0},{'unknown':1}])
def test_limits_reject_unbounded_or_ambiguous_values(bad):
    with pytest.raises(ExecutionError):Limits.parse(bad)


def test_limits_and_digest_are_deterministic():
    assert Limits.parse({'memory_mb':128}).json()['batch_rows']==10000
    assert digest({'a':1,'b':2})==digest({'b':2,'a':1})
