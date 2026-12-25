"""One API execution owner, using a session lock without a service transaction."""
import threading
from sqlalchemy import text
from .domain import ExecutionError

LOCK_CLASS=4474445
LOCK_OBJECT=5


class Lease:
    def __init__(self,engine):
        self.engine=engine;self.connection=None;self.pid=None;self.lock=threading.Lock()

    def acquire(self):
        with self.lock:
            try:
                self.connection=self.engine.connect().execution_options(isolation_level='AUTOCOMMIT')
                self.connection.execute(text("SET statement_timeout='2s'"))
                ok=self.connection.scalar(text('SELECT pg_try_advisory_lock(:a,:b)'),{'a':LOCK_CLASS,'b':LOCK_OBJECT})
                if not ok:raise ExecutionError('execution_busy')
                self.pid=self.connection.scalar(text('SELECT pg_backend_pid()'))
            except Exception:
                if self.connection is not None:
                    self.connection.invalidate();self.connection.close()
                self.connection=None;self.pid=None
                raise ExecutionError('execution_unavailable') from None

    def check(self):
        with self.lock:
            try:
                if self.connection is None or self.connection.invalidated:raise ValueError
                if not self.connection.scalar(text('''SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_locks
                    WHERE locktype='advisory' AND classid=:a AND objid=:b AND objsubid=2
                    AND pid=pg_backend_pid() AND pid=:pid AND granted)'''),
                    {'a':LOCK_CLASS,'b':LOCK_OBJECT,'pid':self.pid}):raise ValueError
            except Exception:raise ExecutionError('recovery_required') from None

    def release(self):
        with self.lock:
            try:
                if self.connection is not None and not self.connection.invalidated:
                    self.connection.execute(text('SELECT pg_advisory_unlock(:a,:b)'),{'a':LOCK_CLASS,'b':LOCK_OBJECT})
                    self.connection.execute(text('RESET statement_timeout'))
            except Exception:
                if self.connection is not None:self.connection.invalidate()
                raise
            finally:
                if self.connection is not None:self.connection.close()
                self.connection=None;self.pid=None


def fence(repo,identifier,owner,pid):
    row=repo.get(identifier,lock=True)
    if row.owner_id!=owner:raise ExecutionError('recovery_required')
    require_lease(repo,pid)
    return row


def require_lease(repo,pid):
    held=repo.db(lambda s:s.scalar(text('''SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_locks
        WHERE locktype='advisory' AND classid=:a AND objid=:b AND objsubid=2
        AND pid=:pid AND granted)'''),{'a':LOCK_CLASS,'b':LOCK_OBJECT,'pid':pid}))
    if not held:raise ExecutionError('recovery_required')
