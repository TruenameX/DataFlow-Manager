# DataFlow Manager v0.5.1 — технический отчёт

07.12.2026 · develop/v0.5.1 · Python0.5.1.dev0/frontend0.5.1-dev.0. C01–C09 реализованы. Кандидат подготовлен для оценки владельцем; окончательный tagv0.5.1 не создан. Пользовательская приёмка не приписывается владельцу. Baseline v0.5.0 — локальный release842dffb/annotatedtag; stable releases и прежние evidence сохранены. Push/publication не выполнялись.

## Реализованные блоки

| Блок | Фактический результат |
|---|---|
| C01 | Аудит A/B/C, перенос PG connection/catalog/execution в adapter с совместимыми import paths; service PostgreSQL сохранён |
| C02 | Trusted registry, SDK protocols, strict versioned public/secret configs, encrypted credentials, contextual20capabilities |
| C03 | Stable typed Dataset paths/fields, native parameters, conversion categories, optional exact Arrow bridge |
| C04 | Legacy PG CRUD/noSQL Check/catalog/bindings/immutable plans/13nodes/Append/Upsert/TX/cancel/recovery сохранены |
| C05 | Реальный TLS ClickHouse25.8.33.6: discovery/metadata/native types, projection preview, batch read, MergeTree Append/ACK |
| C06 | Реальный TLS MinIO: scoped explorer, footer metadata, explicit sample,3formats, conditional create/multipart/manifest/owned abort |
| C07 | Generic binding2/physical plan2, connector extract, existing bounded local DuckDB, native effects/history/recovery |
| C08 | Connector Manager, schema forms, Dataset selection/native hierarchy, per-connector Target modes, effects/publication |
| C09 | Миграция installedv05, real4systems, exact6flows, faults/crash/security/regression, installed Browser, visual/build/review |

Ключевые изменённые области: src/dataflow_manager/connectors; db/models/sources; execution planner/runtime/controller/repository/API; pipeline bindings/compiler/validation; migrations0006/0007; frontend connectors/BindingPicker/Inspector/ExecutionWorkspace; tests/v051; docs/v0.5.1. Единая нормативная архитектура, SDK, Capability Matrix, types/Dataset, security/metadata/publication/UX, backlog/roadmap и Connector Development Guide находятся в [SPECIFICATION](../../docs/v0.5.1/SPECIFICATION.md). Установка/запуск/preview/recovery — [RUNBOOK](../../docs/v0.5.1/RUNBOOK.md).

## Итоги прогонов

| Проверка | Фактическое evidence |
|---|---|
| Полная backend regression | **925 PASS**, 2 прежних deprecation warnings; [JUnit](backend.xml) |
| Frontend | **61 PASS**,8files; Vitest run, TypeScript production build PASS |
| Legacy real integration | **22 PASS**, без skips; [integration-results](integration-results.json) |
| Реальный PG Append/Upsert |30005 input rows, exact content/Decimal/NULL/timezone/Unicode; rollback/restart/cancel/history; [pg-regression](pg-regression-results.json) |
| Migration | installedv0.5.0 synthetic project→0006, exact immutable row digests сохранены;0007 separately forward-only; [migration](migration-results.json) |
| Новые adapters |10 live checks PASS; [adapter-results](adapter-results.json) |
| Native faults |4 real fault scenarios PASS; [fault-results](fault-results.json) |
| Worker crash/recovery | actual hard-exit91, durable ID, restart barrier, exact owned abort/operator resolution PASS; [crash-recovery](crash-recovery-results.json) |
| Межплатформенные потоки | **6/6 exact PASS**; [cross-platform-results](cross-platform-results.json) |
| Installed Browser | **1 E2E PASS**,3Check/metadata + explicit Join Start; no skips/flaky/unexpected; exact published values; [browser-results](browser-results.json) |
| Visual | **48 screenshots**,6contact sheets просмотрены; light/dark100/125/150; [visual-results](visual-results.json), [галерея](index.html) |
| Build/install |2identical frontend builds, wheel Python/assets equality/HTTP/sdist PASS; all-extras hash-locked installedwheel и separate PostgreSQL-only install без optionaldrivers; [build](build.json), [install](install-results.json), [base-install](base-install-results.json) |
| Security/integrity | actual TLS/name/redirect/proxy + DNS/mappedIP + write permissions; exact knownsecret scan/publicarchives; [integrity](integrity-results.json) |
| Independent review | production/security APPROVE,121targetedPASS/1realTLS deselected (полный основной прогон TLS включает),25independent cases; [REVIEW](../../docs/v0.5.1/REVIEW.md) |

Счётчики разных прогонов перекрываются и не суммируются. Vitest PASS и build stdout получены фактическим запуском; raw browser/errors хранятся только в ignored private directory. Публичный JUnit содержит имена проверок, без пользовательских строк. Build даёт прежние предупреждения о chunk>500kB/react compiler directive; это не test failure. Нет неподтверждённого обещания публичного production deployment.

## Проверка данных назначения

Все потоки исполняют реальные immutable versions и явный Target grant/run confirmation. Первые пять используют независимый ожидаемый набор:

| id | label | amount |
|---|---|---|
|1|alpha|12.340001|
|2|beta|NULL|
|3|empty|-0.000001|

PG→CH и CSV→CH проверены отдельным native SELECT; CH→PG и Parquet→PG — независимым SELECT назначения; PG→MinIO — повторным GET и разбором всех опубликованных Parquet parts. Проверены точные tuples, а не только count. PG→MinIO намеренно batch_rows2 и **2parts**; обратный поток читает выбранный manifest целиком с ETag/size/version guard. Шестой PG14+CH→Join/Union/Filter/Select/Transform/Cast/Mapping/Aggregate/Sort/Distinct→MinIO реально использует все13типов узлов и даёт **(x,16,4),(y,12,2)**. Browser повторяет запуск версии2 и отдельно проверяет те же опубликованные значения.

## 28 обязательных сценариев владельца

| № | Сценарий | Evidence / результат |
|---|---|---|
|1|Миграция прежнего проекта|migration-results + immutable digest checks PASS|
|2|CRUD/Check/metadata PG|22legacyintegration + backend regression PASS|
|3|PG Append/Upsert|pg-regression-results, exact30005 PASS|
|4|CH connection|cross_platform create + Browser Check PASS|
|5|CH metadata|adapter/browser native columns/engine/keys PASS|
|6|CH read/insert|adapter + cross-platform exact PASS|
|7|CH insert error/unknown|fault-results actual second response lost,1ACK/2actualrows/no retry; Memory rejected PASS|
|8|MinIO connection|service create + Browser Check PASS|
|9|Buckets/prefixes/objects|configured bucket only, scoped prefix pagination live PASS|
|10|Parquet read/write|adapter +2part manifest cross-platform PASS|
|11|CSV read/write|adapter +MinIO→CH exact PASS|
|12|JSONL read/write|adapter exacttypedvalues PASS|
|13|Multipart/cancel|10MB exactSHA + actual abort PASS|
|14|Overwrite protection|conditional Put/Complete412 real MinIO, no retry PASS|
|15|Manifest|actual publication and selected full file-set read PASS|
|16|Cleanup after failure|faults +hardexit/restart/ownedabort PASS|
|17|6streams|cross-platform-results all6exact PASS|
|18|Decimal/UInt/NULL/timezone|nativeCH rich live +3formats +PG regression +contracts PASS|
|19|Unsupported types|conversion/Arrow/local profile failclosed, DateTime64>6/no ns truncation PASS|
|20|Capability enforcement|contextual contracts +unsupported engine actual no effect PASS|
|21|Write permissions|defaultdeny/targetgrant/runconfirmation, revoked/revision preflight regression PASS|
|22|TLS/SSRF/DNS/endpoints|actualTLS hostname/redirect/proxy; mixed/mappedDNS, S3 path+virtual actualMinIO PASS|
|23|Resource limits|existing memory/disk/time/connections/cancel tests +bounded adapters/worker/runtime contracts PASS|
|24|Partial/unknown effects|actual lostinsert/lostcomplete +durable effects/restart barrier PASS|
|25|Offline/historical|migration digest +BindingRepository/immutable plan v1 regression/offline tests PASS|
|26|Browser perconnector|single composite installedE2E exercises all3 real Check/metadata and generic ETL PASS|
|27|Reproducible/install|build +full/base independentvenvs PASS|
|28|Secrets|known credentials/privatekey exactscan files/images/archive members0matches; strictDTO/logging tests PASS|

## Security review и реальные гарантии

PG noSQL Check/pinnedhostaddr/verify-full/SCRAM сохранены; перенесённые modules сверены с baseline. CH/S3 transport оставляет hostname/SNI/Host/signature и pin IP, все DNS ответы проверяются, толькоloopback, TLSCERT_REQUIRED, redirects/proxy/alternateendpoint/retries запрещены. Explicitcredentials, cloud discovery отсутствует. Secret DTO/URL/plan/history/localStorage/export не содержат credentials; worker получает их через stdin, logging отключён до drivers, stderrDEVNULL. Sampling отдельное явное capped64KiB memory-only read; строки не входят в metadata history/evidence.

CH Append поддержан только для испытанного MergeTree25.8.33.6. Synchronous batch acknowledgement не означает transaction/rollback/exactly-once; lostresponse не повторяется. MinIO create-only использует conditionalPut иComplete, unique run/node prefix и manifest. До manifest сторонние listclients могут видеть dataobjects. Canary проверяет оба endpoint guarantees до result writes; confirmed canary object остаётся собственным техническим объектом в runprefix. Нет rename/overwrite/delete пользовательских объектов. Cleanup abort только journal-owned uploads, uncertainty сохраняет barrier. Несколько Targets не имеют глобальной атомарности; PG perTargetTX не ослаблена.

## Известные ограничения и готовность

Проверены PG14.17/18.6, CH25.8.33.6 и MinIO2025-09-07. AmazonS3/прочие версии/engines не объявлены испытанными. SDK model шире local runtime: nested/UInt/Decimal/nativebinary/Arrow timezone сохранены, но cross-source expressions ограничены прежним scalar profile (decimal≤38digits/12scale, temporal≤6, bounded ASCII strings). Неявная потеря точности отклоняется. CH rawString→text требует UTF8 validation. CSV/JSONL UTF8 comma/RFC4180 и ISO dates/exactdecimal strings; ns не обрезается, а отклоняется. Нет arbitraryrecords scan при metadata; file-set выбирается через manifest. Typedpartitiondiscovery capability false; nativekeys/prefixes metadata доступны. Ни JDBC-like arbitrarydriveroptions, ни загрузки произвольного plugin code нет.

Trustedlocal одинAPIworker/active1/queue4; resource polling не обещает абсолютного wholeprocess memory cap/secure erasure. Нет distributedTX, автоматического retry/resume/CDC/scheduling/DQ/HDFS/Hive/Spark/Lakehouse/remoteexecution. Подробный recovery/profile и установка — RUNBOOK. Реестр ресурсов — [RESOURCES](RESOURCES.md). Preview использует исключительно синтетические данные и готовые6pipelines; фактический текущий URL — preview-reference.json после запуска.

Техническая рекомендация: представить v0.5.1 владельцу для оценки. Финальный tag/releasecommit/push/publication v0.5.1 не выполнены. Никаких утверждений о пользовательских испытаниях владельца нет.
