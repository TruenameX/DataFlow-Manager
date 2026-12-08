# DataFlow Manager v0.5.1 — Universal Data Connector Framework

Статус: **C01–C09 технически завершены; кандидат для пользовательской оценки**. Baseline v0.5.0 — local commit842dffb, annotated tag; технические evidence28/28 сохранены. Пользовательская UI-приёмка v0.5 не подтверждается этим документом. No push/publication/tagv0.5.1 до owner review, no v0.5.2. Единственная матрица30AC — tests/v051/ACCEPTANCE.md.

## PRD и границы

Версия вводит доверенные встроенные PostgreSQL, ClickHouse и S3-compatible адаптеры. Служебная БД остаётся PostgreSQL18.6. Старые CRUD/Check/Metadata/Pipeline/Execution контракты сохраняются. Новые источники не исполняют ETL автоматически; write default-deny, отдельное разрешение конкретного назначения и подтверждение запуска. Доступность драйвера и contextual capabilities показываются раздельно; проверенные профили и ограничения перечислены ниже.

HDFS/Hive/Spark, прочие DB/MPP, Lakehouse и cloud DWH — дальнейшая дорожная карта без пустых адаптеров. Distributed execution, scheduling, DQ и public deployment вне scope.

## Universal Connector Architecture — C01 audit

| Область | Универсальное ядро | PostgreSQL adapter | Служебная инфраструктура |
|---|---|---|---|
| Source | identity/revision/public-secret split | legacy host/database/password projection | DataSource ORM/UoW/Alembic |
| Check | worker deadline/lifecycle/error envelope | libpq startup без SQL, pinned hostaddr/verify-full/SCRAM | source token lookup |
| Metadata | immutable snapshots/offline/comparison | pg_catalog collector | JSONB repository/triggers |
| Pipeline/Expressions | DAG/AST/lineage/validation | legacy native types + SQL preview compiler | drafts/immutable versions |
| Plans | logical dependencies/resource profile | PG physical pushdown/catalog locks | immutable execution spec |
| Execution | admission/cancel/ownership/events/local DuckDB | RR extraction/COPY/ON CONSTRAINT/TX outcomes | durable history/lease |
| Security | named allowlist/all-answer DNS checks/secret projection | pinned libpq TLS | service DB credentials isolated |
| API/UI | Console/forms/dataset paths/capability decisions | legacy DTO and existing inspector | same-origin API/static serving |

Первое выделение переносит connection/catalog/execution-preflight в connectors/postgresql. Старые import paths ссылаются на тот же module object, сохраняя monkeypatch и вызывающие контракты. Legacy scalar type names/SQL AST v1 сохраняются как compatibility bridge для прежних immutable plans; v2 Dataset и SDK не требуют SQL/schema/host fields от произвольного адаптера. Переписывание исторических definitions/plans запрещено.

## Connector SDK Specification — C02

connectors/sdk.py: Descriptor/registry; versioned configuration schemas; AuthenticationProvider; ConnectionProvider; ConnectionCheck; CapabilityProvider; DatasetDiscovery; MetadataProvider; TypeMapper; DataReader/DataWriter; optional QueryCompiler; CommitStrategy; ErrorMapper; ResourceLifecycle. SQL и транзакционные протоколы опциональны; object storage не имеет SQL schemas.

Registry создаётся явным allowlist BUILTINS, без entrypoint/import из пользовательского JSON. Driver presence проверяется отдельно от implementation status. Extras: clickhouse-connect1.14.0; boto3/botocore1.44.19; PyArrow26.0.1. Базовая установка не требует новых drivers. DuckDB2.0.1 и старые pinned dependencies сохраняются.

## Capability Matrix

Машиночитаемый полный набор20capabilities — registry.Descriptor.capability. Решение принимает контекст dataset/engine/mode/format/privileges/grant/confirmation/conditional-create verification. Catalog flags без preflight не являются разрешением операции. Backend writer вызывает require непосредственно перед действием.

| Возможности | PostgreSQL | ClickHouse | S3/MinIO |
|---|---|---|---|
| Check/catalog/dataset/cancel | existing bounded workers | bounded read-only SQL/TLS | scoped ListObjectsV2 без body/write/ListAllMyBuckets |
| SQL/schema | PG compiler/schemas | projection preview, databases без SQL schemas | отсутствуют |
| Batch read | existing RR cursor | Native row blocks | explicit schema/files |
| Append/write | table grant + TX | verified MergeTree/append + insert privilege | new objects/create + verified conditional writes/prefix grant |
| Upsert | actual validated nonnullable unique key | нет | нет |
| Rollback/transaction | per Target | нет | нет |
| Publication | transaction | synchronous batch acknowledgement | conditional object + manifest |
| Pushdown | established physical profile | projection; other equivalence ещё не заявлена | нет |

Проверены ClickHouse25.8.33.6 и MinIO RELEASE.2025-09-07T16-13-09Z; точные версии опубликованы Registry. Amazon S3 и иные S3 implementations не считаются проверенными.

## Dataset Model и Universal Type System — C03

DatasetIdentity = source UUID + connector_id + typed path + kind; stable digest; fields имеют stable native identity digest. Path components database/schema/table либо database/table либо bucket/prefix/object. Универсальные типы: bool/signed/unsigned/decimal/float/string/binary/date/time/timestamp/timestamptz/UUID/JSON/array/struct/unsupported. Сохраняются native type, widths, precision/scale/length/timezone/unit/nullability/children.

Conversion: exact / potential_loss / runtime_validation / unsupported. Unknown native types не превращаются в string. UInt64→int64 требует проверки; integer/decimal→float считается потенциальной потерей; timestamp↔timezone не получает implicit conversion. Arrow bridge опционален: точные decimal128/256 до76digits, uint64, timestamps/ns, nested arrays/structs. Int128/256 и unconstrained PostgreSQL numeric в Arrow fail-closed. Legacy v05 bounded scalar profile сохраняется; наличие type descriptor не обещает исполнение всех выражений над ним.

ClickHouse String по умолчанию binary (native тип не обещает UTF8), FixedString сохраняет bytes/length; Nullable/LowCardinality/Array/Tuple разбираются структурно. PRIMARY KEY — sparse sorting index, unique_keys пуст. Межконнекторное преобразование String в текст требует явной UTF8 проверки.

## Metadata Compatibility Contract

Legacy payload/immutable bindings не изменяются. Generic dataset paths не используют фиктивные schema. Native properties и comparable fields хранятся отдельно. Unknown/inaccessible/unsupported не означают removed. Collection/publish обязаны повторно сверять source revision. CSV/JSONL inference — отдельное явное чтение данных; sample rows не публикуются и не сохраняются.

## Transaction & Publication Contract

PG сохраняет transaction/rollback/IN_DOUBT contract v05. ClickHouse synchronous insert возвращает acknowledged rows только после ответа; transport failure даёт unknown и сохраняет ранее acknowledged batches; автоматического повтора нет. MergeTree background merges не являются rollback/exactly-once.

S3 PutObject и CompleteMultipartUpload используют IfNoneMatch='*'. Уникальный run prefix, data objects и отдельный manifest. До manifest внешние list-clients могут видеть объекты; manifest не является универсальной транзакцией. ETag — opaque validator, не MD5. Нет rename/overwrite/delete пользовательских объектов. Abort ограничен полученными собственными upload IDs; неуспешный abort остаётся cleanup-unconfirmed.

## Connector Security Contracts

Trusted-local policy не расширяется за loopback. HTTPS transport сохраняет hostname в URL/Host/SNI/signature; socket соединяется с однократно policy-checked IP. Все DNS answers обязаны пройти allowlist; IP-mappedIPv6 нормализует прежняя policy. TLS CERT_REQUIRED/hostname verification, минимумTLS1.2. Proxies/redirects/alternate endpoints запрещены; никакого cloud instance metadata или автоматического credential discovery. Explicit SDK credentials, region/bucket/endpoint, retries disabled. Driver options не принимаются из UI.

PostgreSQL check сохраняет отсутствие SQL. ClickHouse check допускает SELECT1. S3 check ограничен разрешённым prefix. Driver exceptions не возвращаются; credentials остаются в Fernet/worker-memory, public DTO не содержит authentication values. Секреты и records не входят в plans/events/history/logs/screenshots/export. Сетевой transport проверен реальным TLS/hostname/redirect test и mixed/mapped DNS controls; общий local allowlist сохраняется.

Источники решений: [ClickHouse Python driver options](https://github.com/ClickHouse/clickhouse-docs/blob/main/docs/integrations/language-clients/python/driver-api.md), [S3 conditional PutObject](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/put_object.html), [conditional multipart completion](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/complete_multipart_upload.html), [официальный MinIO release](https://github.com/minio/minio/releases/tag/RELEASE.2025-09-07T16-13-09Z).

## API и миграция

/api/v1/connectors — catalog/descriptor/schema/capabilities без service DB; /api/v1/connections — отдельный universal DTO/create/list/get/patch/delete(revision). Старые /sources endpoints остаются PostgreSQL-only. Migration0006 добавляет connector_id/config_version/description/public_config/authentication_method/read_enabled; host/port/database/username nullable для nonPG, PG required CHECK сохраняет полноту. Legacy password token и source updated_at не меняются. PG public config проецируется из прежних columns, поэтому старый PATCH остаётся единственным источником истины. Secret auth JSON новых адаптеров использует существующий Fernet column. No protectedPG migration.

## UX/UI Specification — C08

Существующий DataOps Console/design tokens/themes/system/90–150%/density/tabs/resize/collapse сохраняется. Раздел Коннекторы показывает категорию/search/driver/status/schema/capabilities/limitations. Доступны только три реализованных встроенных адаптера. Credentials только в transient form state, очищаются после submit; не localStorage/query cache. Dataset selector следует native hierarchy. Target modes и commit strategy зависят от backend capabilities. Installed Browser проверил три коннектора и явный cross-platform Start; 48 screenshots обеих тем100/125/150 просмотрены через шесть contact sheets. При150% длинные формы прокручиваются внутри workspace; таблица effects имеет собственную горизонтальную прокрутку.

## Backlog и roadmap

C01 incremental audit/refactor → C02 SDK/registry/versioned connections → C03 types/datasets → C04 PG regression → C05 CH live adapter → C06 MinIO formats/publication → C07 universal planner/runtime → C08 UI → C09 migration/negative/fault/resources/cross-platform/browser/build/security/independent review. Полные30AC фиксированы владельцем. Следующие семейства: Relational/MPP → Object Storage → Hadoop/file systems → Lakehouse → remote engines/Distributed Execution; без реализации этих адаптеров в v051.

## Connector Development Guide

1. Добавить trusted adapter module и strict versioned public/secret schema в configuration; не принимать arbitrary options.
2. Зарегистрировать descriptor в BUILTINS с optional dependency group и честным driver/acceptance status.
3. Реализовать необходимые SDK protocols, contextual capability decisions и backend enforcement; SQL/transactions оставить отсутствующими, когда неприменимы.
4. Определить typed Dataset path/native field identities/type mapping. Unsupported exactness отклонять до writes.
5. Внедрить pinned transport и безопасный error mapping; проверить ambient proxies/credentials/redirects/DNS/TLS.
6. Определить actual acknowledgement/publication, partial/unknown/cancel/cleanup; не повторять uncertain writes.
7. Запустить common contract suite и реальные isolated integration/migration/runtime/UI tests; записать версии и exact destination values. Только после этого публиковать availability/support claims.

## Фактическое исполнение C04–C07

Реальные PG14.17/18.6 Append30005/Upsert30005 и точные destination values сохранены. Generic binding format2 хранит path/dataset identity/type structure; v1 bindings/plans остаются неизменными. Universal Physical Plan2 выбирает connector_extract и локальные typed stages; CH SQL Preview — только доказанная projection, S3 SQL отсутствует. Все13 узлов и шесть обязательных потоков реально исполнены. PostgreSQL→MinIO создаёт2parts; MinIO→PostgreSQL читает весь manifest-based file set и проверяет каждое значение. Manifest/object ETag/version фиксируют выбранные версии; unsupported properties не интерпретируются как исчезнувшие объекты.

Snapshot migration0007 сохраняет legacy integer server_version и добавляет nullable native_system_version для универсальных версий; format1/2 разрешены без UPDATE старых снимков. Effects JSONB в0006 сохраняет strategy, acknowledgements, созданные/опубликованные объекты, partial/unknown/cleanup и pending upload journal. Multipart intent подтверждается до Create, ID — до Parts. Реальный hard-exit/restart/abort/operator resolution проверен.

## Дополнительные API

POST /connections/{id}/discover принимает strict prefix/cursor/limit; metadata принимает strict name/format/columns, sample_data_read defaultfalse и optional manifest_key. POST /connector-snapshots/compare сравнивает сохранённые Dataset offline, возвращая comparable/native-specific/unknown свойства. PATCH /connections/{id} требует revision; credentials optionalwrite-only, source revision инвалидирует grants. PostgreSQL редактируется прежним API. UI sampling — отдельное явное согласие; sample memory-only, максимум64KiB.

Typed partition_discovery в SDK явно недоступен: native partition keys и prefixes остаются метаданными, без обещания typed partition inventory. Итоговые evidence и ограничения: [REPORT](../../tests/v051/REPORT.md), [30AC](../../tests/v051/ACCEPTANCE.md), [RUNBOOK](RUNBOOK.md).
