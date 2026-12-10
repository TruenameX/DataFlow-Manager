"""Execution state/limits are independent of HTTP, SQLAlchemy and frontend."""
from dataclasses import asdict, dataclass
from enum import StrEnum
import hashlib
import json


class State(StrEnum):
    PREPARING='PREPARING'
    READY='READY'
    QUEUED='QUEUED'
    VALIDATING='VALIDATING'
    RUNNING='RUNNING'
    CANCEL_REQUESTED='CANCEL_REQUESTED'
    COMMITTING='COMMITTING'
    SUCCEEDED='SUCCEEDED'
    FAILED='FAILED'
    CANCELLED='CANCELLED'
    PARTIAL='PARTIAL'
    IN_DOUBT='IN_DOUBT'
    RECOVERY_REQUIRED='RECOVERY_REQUIRED'


TERMINAL=frozenset({State.SUCCEEDED,State.FAILED,State.CANCELLED,State.PARTIAL,State.IN_DOUBT})
TRANSITIONS={
    State.PREPARING:{State.READY,State.FAILED,State.CANCEL_REQUESTED,State.CANCELLED,State.RECOVERY_REQUIRED},
    State.READY:{State.QUEUED,State.CANCELLED,State.FAILED,State.RECOVERY_REQUIRED},
    State.QUEUED:{State.VALIDATING,State.CANCEL_REQUESTED,State.CANCELLED,State.FAILED,State.RECOVERY_REQUIRED},
    State.VALIDATING:{State.RUNNING,State.CANCEL_REQUESTED,State.FAILED,State.CANCELLED,State.RECOVERY_REQUIRED},
    State.RUNNING:{State.COMMITTING,State.CANCEL_REQUESTED,State.SUCCEEDED,State.FAILED,State.CANCELLED,State.PARTIAL,State.IN_DOUBT,State.RECOVERY_REQUIRED},
    State.COMMITTING:{State.RUNNING,State.CANCEL_REQUESTED,State.SUCCEEDED,State.PARTIAL,State.IN_DOUBT,State.FAILED},
    State.CANCEL_REQUESTED:{State.COMMITTING,State.CANCELLED,State.SUCCEEDED,State.PARTIAL,State.FAILED,State.IN_DOUBT,State.RECOVERY_REQUIRED},
    State.RECOVERY_REQUIRED:{State.FAILED,State.CANCELLED,State.IN_DOUBT,State.PARTIAL,State.SUCCEEDED},
    State.IN_DOUBT:{State.FAILED,State.PARTIAL,State.SUCCEEDED},
}


class ExecutionError(Exception):
    """Only a closed, safe classification; never carry driver messages/data."""
    def __init__(self, code='execution_failed'):
        self.code=code if code in ERRORS else 'execution_failed'
        super().__init__(self.code)


ERRORS=frozenset({'execution_failed','unsupported_profile','invalid_limits','execution_busy','execution_not_found',
    'execution_conflict','execution_unavailable','target_forbidden','target_confirmation_required',
    'schema_drift','source_changed','insufficient_privilege','network_policy_denied','dns_error','tls_error',
    'authentication_error','connection_error','timeout','cancelled','memory_limit','disk_limit','row_limit',
    'conversion_error','constraint_error','commit_unknown','rollback_unknown','cleanup_failed','resource_limit',
    'recovery_required','worker_failed','invalid_expression','invalid_version','preparation_expired',
    'duplicate_target_keys','deadlock','invalid_request','source_missing','service_database_forbidden'})


def event_description(code):
    fixed={'PREPARE_REQUESTED':'Запрошена подготовка сохранённой версии',
        'START_REQUESTED':'Пользователь подтвердил фактический запуск',
        'CANCEL_REQUESTED':'Запрошена отмена; фактический результат ещё уточняется',
        'COMMIT_PERMISSION':'Намерение commit сохранено; worker получил разрешение',
        'COMMIT_DENIED':'Разрешение commit отклонено',
        'COMMIT_ACKNOWLEDGED':'Результат целевого commit сохранён',
        'RECOVERY_REQUIRED':'Обработано восстановление после потери владельца',
        'OPERATOR_ATTESTED':'Результаты сверены оператором; это не наблюдение engine',
        'STAGE_RUNNING':'Физическая стадия запущена','STAGE_SUCCEEDED':'Физическая стадия завершена',
        'TARGET_LOADING':'Начата передача в целевую транзакцию','TARGET_COMMITTING':'Целевая транзакция готовится к commit',
        'TARGET_COMMITTED':'Целевой commit подтверждён','TARGET_ROLLED_BACK':'Целевой rollback подтверждён',
        'TARGET_IN_DOUBT':'Результат целевой транзакции не определён'}
    if code in fixed:return fixed[code]
    if code in {'RUN_'+s.value for s in State}:return 'Сохранено итоговое состояние запуска'
    return 'Безопасное событие исполнения'


def transition(current, target):
    a,b=State(current),State(target)
    if b not in TRANSITIONS.get(a,set()):raise ExecutionError('execution_conflict')
    return b.value


@dataclass(frozen=True)
class Limits:
    batch_rows:int=10000
    batch_bytes:int=8*1024**2
    row_bytes:int=256*1024
    memory_mb:int=512
    rss_mb:int=1536
    disk_mb:int=2048
    deadline_seconds:int=3600
    threads:int=2

    @classmethod
    def parse(cls, raw=None):
        if raw is None:return cls()
        if type(raw) is not dict or set(raw)-set(cls.__dataclass_fields__):raise ExecutionError('invalid_limits')
        bounds={'batch_rows':(1,10000),'batch_bytes':(65536,8*1024**2),'row_bytes':(1024,256*1024),
            'memory_mb':(32,1024),'rss_mb':(128,2048),'disk_mb':(1,10240),'deadline_seconds':(1,3600),'threads':(1,2)}
        for key,value in raw.items():
            if type(value) is not int or not bounds[key][0]<=value<=bounds[key][1]:raise ExecutionError('invalid_limits')
        value=cls(**raw)
        if value.row_bytes>value.batch_bytes or value.memory_mb>=value.rss_mb:raise ExecutionError('invalid_limits')
        return value

    def json(self):return asdict(self)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest()


def terminal_outcome(outcomes, *, cancelled=False, error=False):
    states=[v['state'] for v in outcomes]
    if any(v in ('IN_DOUBT','COMMITTING','LOADING') for v in states):return State.IN_DOUBT.value
    committed=sum(v in ('COMMITTED','ACKNOWLEDGED','PUBLISHED') for v in states)
    if 'PARTIAL_EFFECTS' in states:return State.PARTIAL.value
    if committed and committed==len(states):return State.SUCCEEDED.value
    if committed:return State.PARTIAL.value
    return State.CANCELLED.value if cancelled else State.FAILED.value if error else State.SUCCEEDED.value
