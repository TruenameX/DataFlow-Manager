# v0.5 — ETL Execution Engine: фактические испытания

Кандидат `0.5.0.dev0`, `develop/v0.5`; baseline `v0.4.0/c946a4b` сохранён. **Техническая приёмка:28/28PASS, независимый review APPROVE.** Итог подтверждён [матрицей28AC](ACCEPTANCE.md) и [независимым review](../../docs/v0.5/REVIEW.md). Финальный tag/push не выполняются до пользовательской оценки. Испытания используют только синтетические записи и новые собственные PG14.17/PG18.6, перечисленные в [реестре](RESOURCES.md).

## Реализация E01–E09

| Блок | Фактический результат |
|---|---|
| E01 | Независимый execution domain, immutable executable specification/digest/DB trigger, durable runs/nodes/target outcomes/events и migration0005 |
| E02 | Deterministic Physical Plan v1: PostgreSQL pushdown или cross-source local stages; fail-closed scalar/cast/function profile |
| E03 | Pinned TLS/policy PG connections, actual catalog/rights/identity checks, readonly RR snapshots и bounded server cursors |
| E04 | Все13 компонентов v04 registry, общий Expression AST, isolated DuckDB2.0.1, точные runtime value checks |
| E05 | Append COPY и Upsert ON CONSTRAINT с explicit update fields, canonical global duplicate check, одна TX/Target |
| E06 | Один active/queue4, rows+bytes/RSS/memory/disk/deadline/CPU/FD limits, owner-only temp storage и confirmed reap/cleanup |
| E07 | Durable admission/idempotency/cancel/lease/fencing/commit-intent protocol, restart recovery и ручная operator attestation |
| E08 | Console «Выполнение», явные grant/prepare/start, каталог/graph/nodes/metrics/events/physical plan/target transactions |
| E09 | Реальные PG/browser/fault/resource испытания, regression/build/install/runbook; итоговый независимый verdict и integrity фиксируются отдельно |

Архитектура/типы/границы/UX — [SPECIFICATION](../../docs/v0.5/SPECIFICATION.md), endpoints — [API](../../docs/v0.5/API.md), миграция — `0005_execution` (5новых таблиц, всего9). Старые API/security/Check/Metadata контракты сохраняются. SQL execution существует только в отдельной opt-in подсистеме после явного Start.

## Выполненные проверки

| Проверка | Реальный результат | Evidence |
|---|---|---|
| Backend regression v01–04 + execution | **881passed**,0fail/skip,2прежнихdeprecation warnings | [backend.xml](backend.xml) |
| Frontend component regression | **61passed**,8files | [frontend-results](frontend-results.json), включая6новыхexecution tests |
| Прежняя real repository integration | **22passed** на новом PG18 после migration0005 | [integration evidence](integration-results.json) |
| Бounded Append/Upsert |30005строк в4пакетах, peak10000rows/629000bytes; Append сверены **все30006** строк с sentinel, Upsert сверены все30005 | [first-append-results](first-append-results.json) |
| Все13компонентов | Cross-source PG14+18/local и отдельно nativePG14/18,3сценария | [scenarios-results](scenarios-results.json) |
| Scalar semantics |4профиля PG14/18×PG/local с независимыми20полями×4строки; booleanCONCAT native exact/local rejected ещё2 | [semantics-results](semantics-results.json) |
| Relational semantics |4Join modes/compositekeys/NULLs,UnionALL/DISTINCT,Decimal aggregates PG14/18,quotedUnicodeUpsert;11сценариев | [relations-results](relations-results.json) |
| Controls/resources |18сценариев: conversions/empty/privileges/network/drift/deadline/cancel/memory/disk/metrics | [controls-results](controls-results.json) |
| Transactions/faults |7сценариев: rollback/deferredCOMMITrejection/PARTIAL/cancel/lostcommit/recovery/workercrash | [faults-results](faults-results.json) |
| Admission/history/concurrency |8сценариев: queue4/singleowner/immutableDB/sourceUnavailable/PATCH/DELETE/revoke/rootchange | [admission-results](admission-results.json) |
| API crash/restart |2сценария: фактический SIGKILL своего API, durable history/no replay, новый explicit run | [api-crash-results](api-crash-results.json) |
| Installed-wheel Browser |**2PASS**,0skipped/unexpected/flaky: legacyCRUD+Check+actualMetadata, затем cross-sourceETL | [browser-results](browser-results.json) |
| Reproducible production build |2одинаковых frontend builds, wheel/Python/static hashes, sdist contents, installedHTTP | [build](build.json) |
| Настоящая wheel installation |отдельный venv,25hash-lockedruntime dependencies, безeditablesource | [install-results](install-results.json) |
| Полный runbook ETL |installed API/worker; verifier сначала empty, после explicitStart exactrows PASS | [browser-results](browser-results.json) |
| Визуальная проверка |58PNG фактически просмотрены через7контактных листов; дополнительные originals125%/1024 | [галерея](index.html), [visual-review](visual-review.json) |

Все завершённые real harness reports содержат cleanupPASS: их UUID БД/роли/источники/pipeline/run fixtures удалены, temp worker остановлены и очищены. Два базовых стенда retained для owner preview. Артефакты failed development screenshot перенесены в ignored private directory; публичная галерея содержит только свежий успешный прогон.

Дополнительный read-only аудит после паузы: [resource-audit-results](resource-audit-results.json) —0оставшихсяe05fixtureDB/roles наобоихстендах,0service execution fixture rows,12workerroots пусты. [Integrity](integrity-results.json) подтверждает stable commits/tags, неизменность старыхaccepted artifacts/lockeddependencies, source/build hashes и отсутствие **известных** private fixture secret values в publictree/wheel/sdist. Это адресная проверка известных секретов, не обещание универсального обнаружения любых чувствительных строк.

## Пример фактически выполненного ETL

[example-execution.json](example-execution.json) содержит сохранённое определение всех13компонентов, реальный run `375d55c3-e56e-495f-b574-039e1067ffae`, безопасный physical plan, metrics/events/outcomes и **синтетические** actual target rows. PG14 и PG18 источники объединены локально, проходят Filter/Select/Transform/Cast/Constant/Union/Aggregate/Sort/Distinct/Mapping, Target Upsert фиксируется отдельной транзакцией.

Независимый ожидаемый результат и фактические значения совпали:

| category | total | n |
|---|---:|---:|
| x |16|4|
| y |12|2|

Метрики этого запуска: fetched8, transferred2, server-affected committed2, unknownTargets0;2extract batches, peak5rows/78bytes. Это строки, возвращённые SQL-stage cursor, а не число внутренних PostgreSQL scans. Pushdown-группы не получают вымышленные метрики каждого logical node. Отдельные inserted-vs-updated/trigger effects не угадываются.

## Обязательные30 реальных сценариев

| № | Сценарий | Фактическое доказательство PASS |
|---|---|---|
|1|PG→PG Append|first_append, все значения30006строк с прежним sentinel |
|2|PG→PG Upsert|first_append controller_upsert30005 exactrows |
|3|Составной ключ Upsert|controls composite_upsert_preserves_other_rows |
|4|Cross-source Join|scenarios cross_source_pg14_pg18; relations все4Join |
|5|Все13components|scenarios и Browser sample definition |
|6|Filter/Transform|scenarios + scalar expected values |
|7|Aggregate/Union/Distinct/Sort|scenarios + relations/semantics |
|8|NULL semantics|semantics bool3VL/CASE/NULLIF/COALESCE, relationsNULLkeys/duplicates |
|9|Decimal precision|first_append allrows; semanticsROUND; relationsAVGnative/SUMlocal; conversion failclosed |
|10|Timestamp/timezone|first_append UTCsubseconds/Unicode; semanticsUTCyearboundary |
|11|Пустой набор|controls empty_input, SUCCEEDED/zeroTargetrows |
|12|Ошибка преобразования|controls exact_conversion PG/local, noTargeteffects |
|13|Target constraint error|faults constraint_failure_confirmed_rollback |
|14|Schema drift|controls actual_schema_drift_after_preparation, повторная actualcatalogcheck |
|15|Недостаточные права|controls insufficient_target_privilege |
|16|Запрещённое сетевое назначение|controls forbidden_network_source и forbidden_network_target |
|17|Запрещённый Target|controls defaultdeny; grant/Start Browser отдельные подтверждения |
|18|Большой набор/пакеты|first_append30005rows/4batches, exact streaming verification |
|19|Memory/tempdisk|controls100000×~512byte fixture,32MiBallocator/RSS128MiB и1MiBdisk failures beforeTarget |
|20|Cancel во время read|controls cancel_during_read, slow PG14view |
|21|Cancel во время transform|controls cancel_during_local_transform,10000×10000crossJoin |
|22|Cancel до commit|faults cancel_before_commit_confirmed_rollback |
|23|Подтверждённый rollback|faults precommitconstraint и deferredFK COMMITrejection, реальныеTargetrows сверены |
|24|Потеря commit confirmation|faults actualCOMMIT completed, outcome notification fault injected→IN_DOUBT; данные действительно присутствуют |
|25|НесколькоTarget/PARTIAL|faults firstTargetCOMMITTED/secondROLLED_BACK, фактические rows сверены независимо |
|26|Worker crash|faults ownworkerSIGKILLduringread, noTargeteffects/reap/cleanup |
|27|API restart|api_crash actualSIGKILL/restart; faults unresolvedcommitbarrier survivesrestart |
|28|Duplicate start|first_append stableUUIDkey, api_crash тотжеkey возвращаетстарыйrun безповтора |
|29|Cleanup|все realreports cleanupPASS; admission rootmismatch не объявляетстарыйtempочищенным |
|30|Browser fullETL|installedwheel2tests, explicitgrant/start, exactTarget+CLIverifier |

Fault injection используется только для воспроизводимости окна потери сообщения/отмены/crash. Оно не заменяет реальные PostgreSQL транзакции: известный commit, rollback и partial outcomes сопоставлены с actual Target values. Внешний downtime/admission/constraints/privileges/schema drift/resource failure также воспроизведены реально.

## Воспроизведение

Из корня, после установки/сборки и готовности только зарегистрированных v0.5 ресурсов:

```bash
uv --cache-dir .uv-cache run pytest -q tests/unit tests/test_sources_api.py tests/test_lifespan.py tests/test_health.py tests/test_check_api.py tests/test_sources_access_log.py tests/v02 tests/v03 tests/v04 tests/v05 --junitxml=tests/v05/backend.xml
npm test --prefix frontend -- --run
uv --cache-dir .uv-cache run python tests/v05/refresh_tls.py
uv --cache-dir .uv-cache run python tests/v05/first_append.py --control
uv --cache-dir .uv-cache run python tests/v05/scenarios.py
uv --cache-dir .uv-cache run python tests/v05/semantics.py
uv --cache-dir .uv-cache run python tests/v05/relations.py
uv --cache-dir .uv-cache run python tests/v05/controls.py
uv --cache-dir .uv-cache run python tests/v05/faults.py
uv --cache-dir .uv-cache run python tests/v05/admission.py
uv --cache-dir .uv-cache run python tests/v05/api_crash.py
uv --cache-dir .uv-cache run python scripts/verify_release.py
uv --cache-dir .uv-cache run python tests/v05/install.py
uv --cache-dir .uv-cache run python tests/v05/live.py --installed
uv --cache-dir .uv-cache run python tests/v05/gallery.py
```

Реальные harness запускаются **последовательно** (единственный execution owner). Для browser нужен установленный локальный Chromium `frontend/.browsers`, trace/video выключены, failed-run artifacts private. Для повторной установки нужны доступ к lock-pinned package registries или полный cache. Установка/production/owner preview/recovery — [runbook](../../docs/v0.5/RUNBOOK.md).

## Применимость и известные ограничения

Версии реально проверены PG14.17/PG18.6/DuckDB2.0.1; другие версии/полная SQL equivalence не заявлены. Поддерживаемые типы/collation/casts/functions перечислены в runtime profile. Decimal localAVG/arithmetic, float/arrays/JSON/customtypes и небезопасные casts отклоняются. Source consistency — snapshot каждого подключения, не распределённый snapshot. TargetTable atomicTX, batch неcommit, несколькоTarget независимы. Нет exactly-once/auto retry/resume/CDC/schedules/publicdeploy/multiuser. После разрешения commit cancel не может обещать отсутствие эффектов.

Resource tests доказывают ограниченную стратегию и fail-closed поведение на проверенных наборах, не промышленную производительность или абсолютный whole-process memorycap. Private temp содержит records до удаления; cleanup не обещает физическое стирание. Внешние views/functions/triggers/audit требуют принятой доверенной deployment-среды; engine не отключает их. Source statement после клиентского crash может жить до timeout; локальный reap не равен мгновенной остановке PostgreSQL backend. История сохраняется без автоматического purge, events≤2000/run. Details — [security](../../docs/v0.5/SECURITY.md).

Два предупреждения backend — прежние FastAPI/httpx и Alembic path_separator deprecations. Vite сообщает о chunk>500kB и module-level directive dependency; build и реальные browser сценарии успешны. Dependencies прежних версий не обновлялись ради удаления этих предупреждений.

Обязательный следующий пользовательский шаг — оценка нового Execution UI и самостоятельный synthetic preview по runbook. Финальная release фиксация v0.5.0 до этого не выполняется.
