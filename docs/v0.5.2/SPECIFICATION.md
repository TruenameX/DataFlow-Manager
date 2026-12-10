# DataFlow Manager v0.5.2 — Relational Connectors

R01–R09 реализованы; результаты технической приёмки подтверждённых профилей: tests/v052/ACCEPTANCE.md и REPORT.md. Неизвестные/неподдержанные профили не обозначаются PASS. Baseline v0.5.1 local1f35a6f/tag, разрешён владельцем по техническим evidence, без утверждения owner UI acceptance. develop/v0.5.2; no push/publication/destructive Git/finaltag до оценки; v0.5.3 не начинать.

## PRD и scope

Один DataOps Console/Connector SDK/service PostgreSQL. Добавляются Oracle, SQL Server, MySQL, MariaDB; три существующих коннектора сохраняются. IBM Db2 полностью исключён из действующей roadmap. Ни scheduling/DQ/distributed execution, ни MPP/Hadoop/Lakehouse реализации не входят.

## ADR-052: обратно совместимые relational adapters

Status: Accepted for implementation · 10.12.2026 · authorization owner R01–R09, техническое решение implementation agent.

Context: v051 имеет универсальные Dataset/path/type/capability interfaces, но runtime genericwriter предполагает CH batchACK либо S3 manifest. Требуются четыре native transactional strategies и проверяемый endpoint pinning.

Decision: расширить существующие configuration/registry/worker/metadata/physicalplan, не создавать отдельный framework. Адаптеры дают explicit begin_write/write_batch/commit/rollback/cancel; existing worker persist COMMITTING→permission→actualcommit→COMMITTED/IN_DOUBT. Служебная DB и PG implementation остаются прежними. Genericbinding2/plan2 допустимы; additive unicode_projection поле только новых relational plans, старые physicalplans не переписываются.

Options: системные ODBC/native clients дают дополнительную установку и opaque redirects; выбранные pure drivers обеспечивают контролируемый transport. PostgreSQL-like hostaddr невозможно перенести механически. Oracle Thin требует guard endpoint/TLS при внутренних redirect; SQLServer python-tds использует supplied pinned socket и изолированные namespaces для redirect/strictSAN. PyMySQL получает preconnected pinned socket и originalTLSservername. Все механизмы требуют независимых live/TLS/DNS испытаний.

Consequences: optional extras, один adapter lifecycle в изолированном worker, строгие failclosed native profiles. Нет произвольных driver strings/options/TNS/plugins изUI. Production drivers не распространяются с proprietary DB images. Реальные версии и лицензии — individual compatibility profiles после проверки. R01–R09 action items соответствуют35AC.

## SDK, Dataset и metadata contracts

Встроенные connector_id: postgresql/clickhouse/s3/oracle/mssql/mysql/mariadb. Configversion1 и encryptedsecretprojection сохраняются, migration0008 меняет только checkallowlist, старые rows/snapshots/versions/history не обновляются. Oracle path schema/object; SQLServer database/schema/object; MySQL/MariaDB database/object. Snapshotformat2 хранит nativecolumns/keys/indexes/checks/FK, genericfields и structuraldigest. Stablekey columns нормализуются кfieldIDs; нативные имена остаются в metadata. Offline просмотр не открывает внешние connections. Исторический format1 PostgreSQL не меняется.

DataReader отдаёт bounded native batches; TypeMapper сохраняет precision/scale/length/unit/timezone/signedness. Metadata model шире local runtime: unsupported выражения и потенциально lossy values отклоняются. Native matrices всех четырёх адаптеров и seven-way conversions покрываются contracttests, без обещания всех возможных комбинаций исполнения.

## Transaction & Publication Contract

PG/CH/S3 guarantees v051 не ослабляются. Oracle/SQLServer/MySQL/MariaDB используют один nativeTX perTarget; операции доcommit отменяемы и требуют rollbackACK. COMMITpermission запрашивается после materialize/load непосредственно передcommit, проверяет source revision/grant. Потеря commitresponse→IN_DOUBT, без auto retry/claimrollback. Независимые Targets не имеют distributedatomicity/exactlyonce. rows_transferred=input transferred; rows_committed=nativeaffectedrows толькопослеACK (вMySQL ODKU update можетcount2); неизвестныйcount остаётсяNULL. Никаких DDL/TRUNCATE/DROP/disableconstraints в production writer.

MySQL/MariaDB onlyInnoDB; ambiguousmultipleunique/nullablekey/prefixindex/duplicateinputkeys отклоняются. SQLServer SERIALIZABLE+UPDLOCK/HOLDLOCK update/insert вместо MERGE; nativekeys из подтверждённого профиля. Oracle locked MERGE, DATE carries time, empty string→NULL native semantics: targetemptystring требует явной политики либоsafe reject. Trigger effects не считаются глобально наблюдаемыми; driverunknowncounts остаютсяunknown.

## Supported runtime, SQL и capabilities

Existing AST/13nodes/localDuckDB profile сохраняется. Projection pushdown/SQLPreview отдельного dialect: doublequoteOracle/bracketsSQLServer/backticksMySQLMariaDB. Oracle TZprojection использует SYS_EXTRACT_UTC какnative reader. Непроверенные filter/join/aggregate pushdown capabilities false, localruntime либоreject. Unicode переносится на copy-safe Source/Select/Mapping/Target graph; операции со строками по-прежнему требуют доказанного bounded profile, нет скрытой замены collation semantics. NativeUInt/Decimal/date/time/JSON/LOB/binary metadata не сводятся кstring.

## Security contracts

Только существующий trustedloopback profile: allDNSanswers allowlist/mappedIPv6/pinned endpoint/originalidentity/CERT_REQUIRED/TLS>=1.2. No proxies/redirect/failover/reconnect/cloud credential discovery. Driver-specific socketguards проходят realTLS/hostname/mixedDNS tests. Secretstr/Fernet/write-onlyDTO/stdinIPC/private0700temp/loggingdisabled/closederrors сохраняются. Credentials и records не входят в plans/metadata/evidence/screenshots/localStorage/export.

## UX/UI

Прежние themes/system/90–150%/density/tabs/resize/collapse/Retina. Каталог показывает driverstatus и verifiedprofile раздельно, pendingprofile не available. Adaptive config и password-only credentials формы. Datasetselector использует nativepath; relationalTarget Append/Upsert, CHAppend, S3Create. Workspace показывает transactionalcommit/batchack/manifest иactualeffects. Явные check/collect/grant/start; никакого ETL приимпорте/просмотре metadata.

## Backlog и roadmap

R01SDK→R02Oracle/R03SQLServer/R04MySQL/R05MariaDB параллельно→R06types→R07sixteenflows→R08UI→R09realstands/regression/Browser/build/review. Currentroadmap: Relational → MPP → ObjectStorage/files → Hadoop → Lakehouse → remote engines/DistributedExecution. IBM Db2 исключён; historicalrelease documents остаются неизменными.

## Connector Development Guide дополнение

Реализовать trusted configuration/descriptor/type mapper + nativehierarchy. Reader/writer используют единую Operation/capability проверку actualcatalog; transaction интерфейс explicit, commit neverinsidebatch. Доказать transportpin +TLSidentity отдельно от driverdefaults. Добавитьnative live exactvalues иunknown/cancel/rollback recovery, thenAPI/Designer/Browser. Driverpresence не является доказательством nativeprofile; объявлятьavailable толькопослеобязательных livechecks. К существующим PG/CH/S3 adapters это расширение не добавляет обязательного SQL/transaction интерфейса.

## Capability Matrix семи коннекторов

Это сводка подтверждённых профилей, а не глобальные permissions. Registry отдаёт machine-readable reason для Operation; planner и native begin_write повторяют actual-catalog проверку. `✓*` требует dataset kind, actual version, native type/runtime, privilege, explicit application grant и run confirmation. Все четыре новых execution profiles ограничены точными версиями из индивидуальных профилей. Missing driver → failclosed driver_unavailable.

| Capability | PostgreSQL | ClickHouse | S3/MinIO | Oracle | SQL Server | MySQL | MariaDB |
|---|---|---|---|---|---|---|---|
| connection_check / metadata_discovery / dataset_discovery | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| schema_discovery | ✓ | нет | нет | ✓ | ✓ | нет | нет |
| read / batch_read | ✓* | ✓* | ✓* | ✓* | ✓* | ✓* | ✓* |
| write / append | ✓* | MergeTree Append* | Create objects* | table* | rowstore table* | InnoDB* | InnoDB* |
| upsert | validated unique* | нет | нет | locked MERGE* | serializable update/insert* | single integral unique* | single integral unique* |
| transactional_write / rollback | ✓* | нет | нет | ✓* | ✓* | InnoDB* | InnoDB* |
| object_publication | нет | нет | conditional object + manifest* | нет | нет | нет | нет |
| sql_preview / projection_pushdown | ✓* | projection* | нет | projection* | projection* | projection* | projection* |
| filter / join / aggregate pushdown | прежний PG profile* | нет | нет | нет | нет | нет | нет |
| typed partition_discovery | нет | нет | нет | нет | нет | нет | нет |
| cancellation | ✓* | acknowledged effects retained | own uploads/objects only | native cancel* | ATTENTION/close* | own KILL QUERY* | own KILL QUERY* |

S3 formats остаются Parquet/CSV/JSONL. Native partition/sorting keys и prefixes сохраняются как metadata, не выдаются за typed partition capability. Metadata views/materialized views read-only; generated/identity/rowversion columns не становятся неявными writable полями. Driver availability отдельно от версии сервера и операций. Статус available означает завершённый технический профиль, не пользовательскую приёмку и не поддержку всех версий продукта.

## API и совместимость

Существующий `/api/v1/sources` PostgreSQL API и format1 snapshots/bindings/immutable versions остаются доступными. Универсальные `/api/v1/connectors` и `/connectors/{connector_id}` возвращают descriptor, strict JSON configuration/authentication schemas без credential values, supported versions и contextual capability reasons. `/connections` CRUD использует revision/configversion, encrypted credentials и read/write separation. Явные POST `/connections/{id}/check`, `/discover`, `/metadata`; GET `/connections/{id}/snapshots`, `/connector-snapshots/{id}` читает saved metadata; POST `/connector-snapshots/compare` не выполняет native запрос. Для metadata добавлены optional database/schema_name, старые name/format параметры сохраняются.

Pipeline и execution API прежние: универсальные bindings содержат native Dataset path, snapshot revision/digest и типы, но не secrets. Physical plan format2 добавляет native transactional strategy, exact projection dialect и copy-safe Unicode flag. Прямой Mapping проверяет UTS conversion; UNSUPPORTED/LOSSY отклоняются до DML, runtime_validation исполняется bounded native writer. Исторические планы и версии не перезаписываются. Migration0008 только расширяет connector_id checkconstraint. Installed migration v051→v052 проверяет row digests старых sources/snapshots/pipelines/history и фактические назначения PG14/18.

## Ограничения подтверждённого профиля

Произвольный пользовательский SQL, TNS/ODBC strings, external endpoints и драйверные опции не принимаются. Только TLS с CA и идентичностью originalhost; TLS downgrade запрещён до authentication packet. Oracle SID/Thick/wallet autodiscovery, SQLServer integrated/Kerberos/Entra, spatial/Oracle INTERVAL, precision7 SQLServer temporal execution и неизвестная NUMBER precision не выдаются за поддержанный перенос. Нативная metadata может описывать более широкий тип, чем runtime. Отрицательный результат type/capability проверки является допустимым поведением, не неявным cast кstring.

Oracle NUMBER требует определённого безопасного precision/scale; DATE — timestamp(0), target empty string отклоняется. SQLServer ROWVERSION — generated binary, не timestamp; NVARCHAR сохраняет Unicode, VARCHAR non-ASCII вне профиля. MySQL UInt проверяется на native range, zero dates отклоняются, session UTC/strictsqlmode/utf8mb4, MariaDB JSON — native LONGTEXT+CHECK semantics. Бинарные и decimal values не проходят через float/string fallback. Подробные параметры и read/write limits — [Native Type Matrix](NATIVE_TYPES.md) и четыре compatibility profiles.

LOB/cell/batch/catalog/upsert-key budgets применяются до неограниченной материализации; timeout/memory/disk/process/connection limits прежнего runtime сохраняются. Нативный commit ACK подтверждает транзакцию конкретного Target, не внешние autonomous trigger/audit эффекты или глобальную атомарность. MySQL ODKU affected rows отличается от количества входных записей; History показывает это отдельно. Commit outcome uncertainty — durable IN_DOUBT, только явная operator attestation после внешней проверки, без auto retry.
