# DataFlow Manager v0.5 — ETL Execution Engine

Baseline v0.4.0/c946a4b сохранён; ветка develop/v0.5, версия 0.5.0.dev0. E01–E09 реализованы и технически приняты;28/28AC PASS, independent review APPROVE. Итог фиксируется в [отчёте](../../tests/v05/REPORT.md) и [матрице28AC](../../tests/v05/ACCEPTANCE.md). Нет push/publication/tagv0.5.0 до пользовательской оценки; protectedPG5432/dataflow_pgdata/TASK004 не используются.

## PRD и Execution Architecture

Отдельный execution subsystem использует immutable PipelineVersion и v04 Logical Plan v1. Backend строит physical plan, сохраняет неизменяемую спецификацию и историю, проверяет actual catalog/permissions перед исполнением. Создание/валидация/сохранение pipeline не исполняют ETL. Prepare — явное внешнее read-only обследование; Start — отдельное подтверждение конкретных Target и возможных эффектов. Write default-deny: отдельное backend разрешение connection revision+schema+table+modes, затем подтверждение каждого запуска.

Все13 компонентов реализованы в ограниченном профиле ниже. Single-source relational pushdown выполняется только после physical semantic validation доверенной грамматики; Mapping не делает скрытых narrowing CAST. Cross-source данные проходят isolatedDuckDB с exact bounded scalar types. Данные не проходят через API/events/serviceDB history. Статические определения/AST являются конфигурацией, а строки исполнения никогда не сохраняются в history. Public physical-plan DTO исключают SQL и параметры; credentials доступны только managedworker по анонимному pipe, безargs/env/files/logs.

Выбран DuckDB2.0.1 exact: пакетный SQL runtime со spill и без Pandas/Arrow dependencies. Выбор подтверждён реальными PostgreSQL differential tests; несовместимые операции отклоняются. Источники: [release](https://pypi.org/project/duckdb/2.0.1/), [decimal](https://duckdb.org/docs/current/sql/data_types/numeric), [security](https://duckdb.org/docs/current/operations_manual/securing_duckdb/overview). В частности, DuckDB AVG(decimal) возвращает DOUBLE: local AVG запрещён, native PostgreSQL AVG сохраняет Decimal. Нет generic automatic transpilation promise.

## Supported Runtime Profile v1

Проверены PostgreSQL **14.17 и18.6**, DuckDB **2.0.1**. Другие версии не заявлены.

| Область | PostgreSQL pushdown | Local/cross-source |
|---|---|---|
| Source scalar types | boolean, signed int16/32/64, numeric(p≤18,s≤6), text/varchar, finite date/timestamp(≤6)/timestamptz | те же; промежуточный Decimal до38цифр/12scale |
| Numeric | точный Decimal, включая native AVG/arithmetic; перенос промежуточного numeric в private store как точный текст | SUM/COUNT/MIN/MAX, ROUND/ABS; decimal binary arithmetic и AVG отклоняются |
| Строки | PostgreSQL semantics; Unicode values и quoted Unicode identifiers | ASCII values + C/POSIX/C.UTF8 collation; runtime value check до Target load |
| Timestamps | UTC session, finite Python datetime/date, точность до6 | timestamptz представлен UTC-naive внутри runtime, восстанавливается UTC-aware перед load; implicit timezone casts запрещены |
| Cast/Mapping | явные проверенные CAST; Mapping проверяет исходное значение до coercion | Cast только same-base/int-family; Mapping выполняет точные проверки parse/length/precision/NULL/overflow перед Target |
| Выражения | v04 AST: NULL/3VL, CASE, arithmetic/comparison, закрытый registry функций | тот же AST; integer `/` компилируется в truncation-toward-zero `//`; SUBSTRING только literal start≥1,length≥0; ROUND scale0..6 |
| CONCAT(boolean) | PostgreSQL boolout t/f | отклоняется: DuckDB даёт другое текстовое представление |
| Upsert | фактический nondeferrable PK/UNIQUE; проверенный valid/ready/live/immediate простой btree с default opclasses, без partial/expressions/nullable keys | global duplicate check по **каноническим целевым** значениям; collation keys только C subset |

Нет float/NaN/Infinity/arrays/JSON/bytea/custom/domain types. Numeric literals задаются точной строкой, JSON float numeric отклоняется. Narrowing varchar/numeric/timestamp casts, numeric→integer Cast и text→bounded numeric/timestamp Cast, которые могли бы незаметно округлить/обрезать, отклоняются; точный Mapping может принять проверяемое значение или вернуть conversion_error. Все13типов узлов доступны; это не обещание любой комбинации типов/функций. Unsupported profile отклоняется до Target DML, runtime-dependent value failures — после извлечения, но до любого Target load.

Все13 nodes имеют execution path: Source projection/read-onlycursor; Filter/Select/Transform/Cast/Constant; Join inner/left/right/full; Union all/distinct; Aggregate count/sum/avg/min/max в заявленных стратегиях; Sort explicit NULL ordering; Distinct; Mapping pre-coercion checks; Target Append/Upsert. SQL NULL и bool3VL, decimal exactness, CASE/functions/string/date semantics проверены известными независимыми expected values на PG14/18. Нет eval/exec/raw SQL/userfunctions. Порядок строк хранения Target не обещается; Sort ties без полного ключа не детерминированы.

## Physical Plan Contract v1

Immutable spec содержит pipeline/version UUID+number, definition/logicalplan, deterministic physicalstages/dependencies, schema/attribute IDs, source revisions/snapshot references, strategy, batches/limits, target intent и runtimechecks. Layout не участвует. Public physicalplan показывает stage groups/границы/structures/checks, без credentials/SQLparams/records. Параметры trusted SQL — отдельно в worker memory. Макс64nodes/128columns для исполнения; designer contract200nodes не меняется. Unsupported execution profile не меняет сохранённую версию.

Source snapshots согласованы в repeatable-read read-only транзакции каждого зарегистрированного подключения, включая повторные ветви; глобальный snapshot разных SourceDB не обещается. Extraction/transforms всех ветвей завершаются в private temporary store до любых target writes. Перед load актуальная Target structure/permissions проверяются под relation lock в той же targetTX до commit; несовместимый drift не приводит к автоматическому rebinding. DDL во время операции блокируется либо даёт rollback/безопасный отказ. Пользовательские views/functions/triggers и внешний server/audit — доверенная граница, read-only не гарантирует отсутствия любых внешних эффектов.

## State Machine и Transaction/Recovery Contract

ExecutionRun: PREPARING→READY (или FAILED), READY→QUEUED только явным Start, QUEUED→VALIDATING→RUNNING→COMMITTING→SUCCEEDED. CANCEL_REQUESTED сохраняет факт запроса, а не подтверждение остановки. FAILED — нет подтверждённых эффектов и известен rollback; CANCELLED — отмена подтверждена до commit; PARTIAL — некоторые Target committed, остальные не выполнены/rolledback; IN_DOUBT — хотя бы один commit/rollback outcome неизвестен. RECOVERY_REQUIRED запрещает новый admission до подтверждённого ownership/cleanup или внешней сверки. Поздняя cancel после commit permission не превращает committed в CANCELLED.

Target outcomes: NOT_STARTED,LOADING,COMMITTING,COMMITTED,ROLLED_BACK,IN_DOUBT. Одна таблица/Target — одна targetTX, batch не означает commit. AppendCOPY и Upsertparameterizedexecutemany с quoted ON CONFLICT ON CONSTRAINT; никаких постоянных staging/DDL/TRUNCATE/DELETE. Upsert требует actualvalidatednondeferrablePK/UNIQUE, explicitupdatecolumns и проверки дубликатов ключей во всём входе, не только batch. Known server rejection COMMIT (constraint/serialization/deadlock с подтверждаемым transaction status) приводит к подтверждённому rollback; отсутствие ответа commit остаётся IN_DOUBT.

Протокол commit: worker завершил load→COMMIT_INTENT→API durable serviceDBcommit→ACK→targetCOMMIT→safeoutcome→durable outcomeACK. Если serviceDB не подтвердила intent, commit не разрешается. Потеря outcome между externalcommit и serviceDB остаётся IN_DOUBT, без auto retry/compensatingwrites/exactly-once. Несколько Target имеют независимые outcomes; распределённой атомарности нет. ServiceUoW закрывается до любых внешних сетевых операций.

Одно API execution ownership через dedicated autocommit advisory sessionlock (не длительная transaction); потеря lease закрывает admission и отзывает commitpermission. Workerargs содержат только safe run/owner UUID, env очищен. EOF/APIdeath отменяет precommit работу; после выданного commitACK результат консервативно неизвестен до наблюдения. Recovery не запускает runs повторно. Старый worker идентифицируется exactnonce/run/PID/processgroup; чужие PID не завершаются. Unresolved targetintent/cleanup блокирует последующие runs до внешней операторской сверки. В history отличать engineconfirmed и operatorattested outcomes.

## Resource Management

Значения default:1active,queue4,10000rows/batch и8MiBbatch,256KiBrow,fetch≤128, Duckmemory512MiB, workerRSSguard1536MiB, temp2GiB(max10GiB),2CPUthreads,deadline3600s,statementtimeout30s,locktimeout2s. 512MiB/2GiB выбраны вместо более тяжёлых1GiB/10GiB для локального MVP. Admission учитывает и prepare; READY не занимает очередь. Серверные bounds: memory32..1024MiB,RSS128..2048MiB,disk1..10240MiB,deadline1..3600s,threads1..2. Row/batch лимиты можно только уменьшать. Перед worker требуется свободный объём disklimit+128MiB, во время исполнения резерв16MiB; контролируемый worker/core dumps disabled, CPU/FD128/FSIZE caps, RSS/disk polling~250ms и cancel grace3s. Реально проверены4пакета/30005строк и100000×~512byte fixture с memory32MiB/RSS128MiB/temp1MiB failure без Target эффектов. Это не throughput benchmark и не доказательство обработки максимальных10GiB.

Ни allocatorlimit, ни pollingRSS не объявляются абсолютной границей памяти процесса; Darwin не даёт обещания жёсткого whole-process AS limit. Parent probe failure также прекращает работу, а не отключает watchdog. Resource exhaustion aborts beforecommit, rollback/outcomes наблюдаются; если подтверждения нет — IN_DOUBT.

Ephemeral DB/spill/WAL содержат пользовательские данные только в dedicated0700dir/0600files. Они не экспортируются/не логируются и удаляются после закрытия/reap. Cleanup подтверждается отдельно; failure блокирует admission. При APIcrash ownership/recovery проверяется до удаления temp files. Физическое стирание диска не обещается.

## API и UX

Namespace `/api/v1/execution`: target permissions (explicitgrant/revoke), preparations/runs (prepare immutableversion, physicalplan/readiness), explicitstart(idempotencyUUID+targetconfirmations), paginatedlist/detail/events/metrics/outcomes, cancel, bounded recovery. Точный DTO фиксируется в code/OpenAPI. API не возвращает records/SQLparams/rawexceptions. Run history переживает APIrestart; pipeline/source deletion не удаляют history.

Console section «Выполнение», Explorer/runtabs/catalog/detail: Overview,Graph,NodeDetails,Metrics,Events,PhysicalPlan,TargetTransactions. Designer кнопка подготовки сохранённой версии. Никаких fakepercentage/countqueries для progress. Pushdown grouping показывает общую stage metric, не придуманные отдельные node rowcounts. Read/processed/transferred/committed/unknown различаются. Метрики стадий — строки выхода, не внутренние сканирования SQL; общий rows_read — реально fetched строки Source. rows_committed берётся из server affected rows после подтверждённого commit, не из отправленного batch; unknown counts помечаются отдельно. Bounded APIpolling1s только активного run, без фоновых Check.

Graph readonly, крупные physical-stage nodes, independent canvas zoom/pan/minimap; начальный zoom1 показывает первые стадии с прокруткой, не уменьшает длинный DAG до нечитаемого текста. Console theme/system/90..150%/density/panels/tabs/keyboard tokens сохраняются. PrepareDialog показывает frozen endpoint+version+targets; write grant и фактический Start требуют отдельных явных подтверждений. Late preparation response не перенаправляет пользователя после закрытия диалога.

## Backlog и Acceptance

E01 domain/storage, E02 physicalplanner, E03 Extract, E04 allnodes/runtime, E05 Append/Upsert, E06 resource и E07 control/recovery, E08 UI реализованы. E09 объединяет реальные PG14/18 fault/resource/browser испытания, регрессию, build/install, review и runbook. Фактические статусы и evidence — в матрице28AC, без отмены обязательных проверок. Отдельный syntheticSourceDB/TargetDB preview позволяет владельцу явно разрешить Target, подготовить, запустить ETL и проверить ожидаемые данные. [Runbook](RUNBOOK.md), [API](API.md), [Security](SECURITY.md), [ресурсы](../../tests/v05/RESOURCES.md).
