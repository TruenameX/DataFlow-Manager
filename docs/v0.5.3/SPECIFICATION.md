# DataFlow Manager v0.5.3 — MPP & Analytical Connectors

[Ограниченный состав](../../tests/v053/CLOSURE.md) включает 10 проверенных профилей. Teradata закрыта. Единственная fixed40AC: tests/v053/ACCEPTANCE.md; PENDING/NOT VERIFIED не означают PASS. Baseline v0.5.2 release4aef22a/annotatedtag сохранён локально по распоряжению владельца11.12.2026 и техническим35AC evidence, без утверждения owner UI acceptance. Ветка develop/v0.5.3; no push/publication/destructive Git/finalv053tag до пользовательской оценки; v0.5.4 не начинать.

## PRD и scope

Один DataOps Console/Connector SDK/service PostgreSQL/local DuckDB runtime. Добавляются только Greenplum, Teradata, Vertica, StarRocks; прежние семь коннекторов сохраняются. IBM Db2, Redshift и Doris исключены из активной roadmap. Spark/Hadoop/Lakehouse/cloudDWH/DQ/scheduling/distributedexecution/publicdeployment не входят; пустых адаптеров и ложных native capabilities не создавать.

## ADR-053 — Native load boundaries в прежнем SDK

Status: Accepted for implementation · 11.12.2026 · owner authorization A01–A09, technical decisions implementation agent.

Context: v052 даёт stable Dataset/native types и optional TransactionalDataWriter, но аналитические системы имеют физические projections/distribution и отдельные async publication результаты. PostgreSQL-like commit нельзя объявить универсальной гарантией; дополнительные endpoints требуют доказательства транспорта.

Decision: обратно совместимые explicit adapters/configs/registry/native metadata/type mappings в прежнем framework. Greenplum/Vertica используют explicit native TX writer; Teradata ANSI bounded candidate остаётся NOT VERIFIED до настоящего сервера и безопасного транспорта. StarRocks использует pinned native SQL TLS и отдельный pinned HTTPS Stream Load endpoint; redirect не выполняется автоматически. Bulk loading — bounded native batch/COPY/StreamLoad, один общий worker/controller, без нового ETL runtime и без global remote settings. Capability facts оцениваются для конкретной версии/tablemodel/storage/privilege/loadmethod/grant/confirmation.

Options: перенос PG SQL/commit на все системы отвергнут из-за иной семантики. Произвольный plugin/driveroptions/rawSQL не добавляются. Native fast loaders с DDL/additional sessions не включаются без отдельного проверенного контракта; bounded batch fallback явно обозначается. Существующий localruntime сохраняется для операций без доказанной эквивалентности pushdown.

Consequences: optional extras, staged native evidence, failclosed unsupported profiles. Ни наличие драйвера, ни Dockerimage не означают nativePASS. Законная недоступность TeradataExpress authenticated download документируется отдельно; mocks не заменяют реальный сервер. Resource profiles последовательные, persistent own data сохраняются при stop.

## SDK Extension и Capability Matrix

Новые capability names: bulk_read/bulk_write/distribution_metadata/partition_metadata/storage_model_metadata/asynchronous_load/load_status/transaction_support/publication_confirmation/query_cancellation. Existing upsert остаётся contextual. Operation получает optional storage_model/load_method, старые значения по умолчанию сохраняются. Старые seven profiles не получают новыеTrue из исторического PGcatch-all. Native versions и implementation status разделены с driver availability. NOT VERIFIED блокирует создание действующего подключения backend-ом, а не только UI.

Общая identity: Source UUID+connector_id+typedpath+nativekind; stablefieldIDs и immutable snapshots. Greenplum/Vertica: database/schema/object; Teradata: database/object; StarRocks: defaultcatalog/database/object с native model отдельно. Projections — физические metadata, не самостоятельный Target. Distribution/partition/storage properties отдельно от commonfields; visibility/estimates/unknown маркируются, unsupported не означает removed. Нет metadata COUNT(*)/ANALYZE/EXPLAINANALYZE.

## Bulk Loading Contract

Input batches ограничены прежними Limits.rows/bytes/memory/disk/deadline/connection/process controls. Ни один adapter не загружает весь Dataset в память. COPY/DBAPI/HTTP получают только текущий bounded batch; временные данные owner-only, без строк в history/logs/evidence. Нативный writer не делает скрытый commit внутри transactional write_batch. Rejected rows и ambiguous response не становятся успешным rowcount.

Greenplum: coordinator COPY FROM STDIN, explicittransaction; никаких external/staging tables/gpfdist. Vertica: COPY FROM STDIN NO COMMIT ABORT ON ERROR, native rowcounts/reject checks, explicitcommit. Teradata: ANSI/autocommitFalse parameter batches; FastLoad требует дополнительных сессий/error tables, выключен до отдельной live проверки. StarRocks: уникальный run label на bounded StreamLoad, strict/maxfilterratio0, explicit native result validation; HTTP200 недостаточно. Полные нагрузки/точные limits/длительности будут записаны только по фактическим испытаниям.

## Transaction & Publication Contract

Прежние PG/CH/S3/relational guarantees не ослабляются. Durable commitpermission перед нативнымcommit или первой необратимойпубликацией. Greenplum/Vertica/ANSI Teradata nativecommitACK, precommiterror требует rollbackACK. Потеряcommitresponse→IN_DOUBT, без autoretry/false rollback. StarRocks Success означает подтверждённую публикацию конкретной load; PublishTimeout/unknown response требует load-status reconciliation, не повторнойзагрузки. Label — identity, не exactlyonce. Результаты нескольких batches/Targets независимы, нет distributedatomicity.

History содержит только bounded counters/closed status/operationID/label/effects, без пользовательских строк. Отмена query или HTTPconnection не равна rollback уже принятойзагрузки. Cleanup удаляет только собственные tempfile/upload/fixture IDs; не пользовательские объекты/таблицы. Никаких DDL/DROP/TRUNCATE/структурных изменений/disableconstraints в production writer.

## Security и runtime

Trustedloopback остаётся границей. Все DNS answers проверяются, один pinned endpoint, originalhost TLS identity, CA/CERT_REQUIRED, IPv4mappedIPv6/mixedDNS failclosed. Сетевые redirects/failover/loadbalance/proxy/endpointdiscovery не обходят policy. Каждыйдрайвер доказывается отдельно настоящимTLS/wire test; ambientcredentials/retries выключены. ДополнительныйHTTPloadendpoint явно валидирован до credentials/data. Fernet/write-onlyDTO/IPC/process/privatefiles/closederrors сохраняются. Нет корпоративных испытаний и paid/cloud/license acquisition без разрешения.

13ETLnodes/ExpressionAST/Mapping/LogicalPlan остаются прежними. Native SQLPreview использует конкретный dialect, никакой приблизительной подмены. Pushdown только при доказанном scalar/collation/null/decimal/temporal профиле, иначе existing localruntime илиreject. Session-level limits применяются толькок собственным соединениям; абсолютныйконтрольресурсов удалённогокластера не обещается.

## UX/UI и roadmap

Сохраняются themes/system,90–150%,density/tabs/resize/collapse/Retina. В каталоге 11 типов, NOTVERIFIED не выдаётся за работающий профиль; SQLTarget modes/bulk options только по capabilities. ObjectInspector показывает применимые Distribution/Partitions/Storage/Projections/TableModel/NativeProperties, unknown отделён от неприменимости. PhysicalPlan показывает data movement/pushdown/local/batch/loadmechanism. Workspace — actual read/transferred/acknowledged/rejected/load/publication/transaction statuses без выдуманного progress.

Backlog A01SDK→A02Greenplum/A03Teradata/A04Vertica/A05StarRocks→A06types/metadata→A07bulk/pushdown→A08ETL/UI→A09native/regression/browser/package/review. Roadmap: Relational→MPP/Analytical→ObjectStorage/files→Hadoop→Lakehouse→remoteengines/distributedexecution. Исключённые продукты не входят в active/plannedcatalog; принятыеисторические документы не переписываются.

## Connector Development Guide дополнение

Реализовать strict config/auth, trusteddescriptor, nativepath/type mapper и отдельный transport contract. Bulk callback отделять от commit/publication. Preserve actualnative tablemodel/distribution vsunique constraints. Driver/lifecycle tests вместе с realboundednative source+target/fault/cancel и независимыми expecteddestinationvalues. Версии/лицензии/caps объявлять толькопоevidence; недоступныйсервер — конкретныйNOTVERIFIEDblocker, не mockPASS. Добавление следующегоадаптера не требует отдельногоframework/runtime.
