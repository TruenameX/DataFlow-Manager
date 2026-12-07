# Execution API v1

Общий prefix `/api/v1/execution`. Same-origin/Host/Origin/content-type/body-size guards прежнего API действуют и здесь. Изменяющие запросы не retry автоматически. UUID строго проверяются; JSON неизвестные/дублированные поля и неверные scalar types отклоняются. Полный machine-readable DTO — OpenAPI работающего приложения и `execution/api.py`; SQL, параметры, credentials и records в ответах отсутствуют.

| Метод / путь | Контракт |
|---|---|
| GET `/capabilities` | enabled, admission_blocked, max_active1, queue_capacity4, runtime/profile version |
| GET `/permissions` | Разрешённые Target source revision/schema/table/modes |
| POST `/permissions` | source_id,snapshot_id,object_index,modes[append/upsert],confirm_destination:true; canonical Repository binding;201 |
| DELETE `/permissions/{id}` | Отзыв конкретного разрешения;204 |
| POST `/preparations` | pipeline_id,version≥1, optional limits/strategy(auto/local/postgres);202+run_id в поле id, PREPARING |
| GET `/runs` | limit1..100(default50),offset0..100000,state,search≤255,sort(created_at/pipeline/state); массив без полных specification |
| GET `/runs/{id}` | durable state/timestamps/version/metrics/cleanup/error_code |
| GET `/runs/{id}/plan` | безопасный Physical Plan со stages/targets/limits/runtime checks и frozen connection descriptors |
| GET `/runs/{id}/nodes` | node_id,stage_id,state и достоверные stage row counts/grouping |
| GET `/runs/{id}/targets` | Target outcomes/rows_transferred/rows_committed|null/backend PID/verification |
| GET `/runs/{id}/metrics` | fetched read/transferred/committed/unknown/batches/peaks; не фиктивный процент |
| GET `/runs/{id}/events` | sequence>after0..2000,limit1..100; safe code/description/run_id/stage/time/level |
| POST `/runs/{id}/start` | idempotency_key(UUID),confirmed_targets(точный список),acknowledge_effects:true; READY→QUEUED |
| POST `/runs/{id}/cancel` | без тела; подтверждение запроса, фактическое состояние наблюдается отдельно |
| POST `/runs/{id}/resolve` | run_confirmation(UUID),external_effects_verified:true,полный список outcomes; явная operator attestation, без retry/DML |

Preparation повторно сверяет actual catalogs на явном Start. READY имеет TTL300s, не обещает отсутствие будущего drift. Вызов prepare/просмотра планов не выполняет чтение пользовательских записей и загрузку. Default-deny grant и start confirmation обязательны backend независимо от UI.

При неопределённом HTTP-результате Start повторяется **тот же key и тот же run**; возвращается существующий run даже после завершения. Другой run с занятым key →409. Новый key не обещает идемпотентность данных. Admission один active+4ожидания;503 recovery_required не обходится рестартом.

Обычная safe error shape: `{"error":{"code":"target_forbidden","message":"..."}}`. 404 execution_not_found;409 busy/conflict/source_changed/preparation_expired;422 unsupported_profile/limits/target denial;503 execution_unavailable/recovery_required. Browser/JSON input errors используют прежний единый Problem contract. Driver messages/SQL values не echo.

Limits и recovery DTO/семантика — [SPECIFICATION.md](SPECIFICATION.md) и [RUNBOOK.md](RUNBOOK.md). Старые `/sources`, `/metadata`, `/pipelines`, `/health` обратно совместимы; Connection Check не выполняет SQL, Metadata Collection не читает пользовательские записи. Execution — отдельная явно включаемая подсистема.
