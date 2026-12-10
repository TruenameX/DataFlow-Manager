# v0.5.2 — Relational Connectors: технический отчёт

R01–R09 реализованы в существующем Universal Connector Framework. Семь connector types используют одно приложение и прежнюю служебную PostgreSQL. **35/35 AC PASS** в подтверждённом профиле — [матрица](ACCEPTANCE.md); технические испытания не являются пользовательской оценкой интерфейса. Baseline v0.5.1 локально сохранён commit1f35a6f и annotated tag; develop/v0.5.2 не публиковалась, tagv0.5.2 не создавался.

## Реализация

| Блок | Результат |
|---|---|
| R01 | Обратно совместимые strict configs/descriptors/capability resolution; optional native transactional writer; generic binding/metadata/worker routes |
| R02 | Oracle Thin TCPS, native schema/table/view/materialized view metadata, bounded types/LOB, Append/lockedMERGE, cancel/rollback/unknown outcome |
| R03 | SQLServer pinned TDS/TLS, native hierarchy/catalog/sequence, bounded Unicode/decimal/binary, Append/serializable update+insert, cancel/deadlock/outcomes |
| R04 | MySQL pinned TLS, InnoDB metadata/read/Append/Upsert, strict native values/session, cancel/rollback/deadlock |
| R05 | Независимый MariaDB descriptor/version/profile/native catalog и live suite поверх общего безопасного PyMySQL transport |
| R06 | Native type matrices, canonical precision/scale/length/timezone/signedness, seven-way decimal contract checks, failclosed incompatible Mapping |
| R07 | Native transactional strategies в прежнем planner/engine; все16 реальных межплатформенных потоков, четыре engine Upserts |
| R08 | Adaptive forms/catalog, paged Dataset discovery, native paths, immutable offline inspector/compare/export, Designer/Workspace integration |
| R09 | Четыре изолированных настоящих сервера, legacy regression/migration, installed Browser, optional packaging, review и preview |

Архитектура/SDK/capabilities/API/миграция/transactions/security/UX/development guide — единая [SPECIFICATION](../../docs/v0.5.2/SPECIFICATION.md); native type matrix — [NATIVE_TYPES](../../docs/v0.5.2/NATIVE_TYPES.md), установка/запуск — [RUNBOOK](../../docs/v0.5.2/RUNBOOK.md), individual compatibility profiles связаны оттуда. Нет параллельного Relational Framework, произвольного SQL или DDL в production writer. IBM Db2 исключён из действующей roadmap; исторические релизы не переписаны.

## Фактические серверы и драйверы

| Connector | Реально проверенный сервер | Драйвер |
|---|---|---|
| PostgreSQL | 14.17 Homebrew и18.6 Debian | psycopg из прежнего lock |
| ClickHouse |25.8.33.6 | clickhouse-connect из прежнего optional lock |
| S3 | MinIO RELEASE.2025-09-07T16-13-09Z | boto3/PyArrow из прежнего optional lock |
| Oracle | Oracle Database Free23.26.0.0.0 linux/amd64 | python-oracledb26.2.0 Thin +certifi |
| SQLServer |2022 Developer16.0.4335.5 linux/amd64 | python-tds1.17.1 +pyOpenSSL26.5.1 |
| MySQL |8.4.13 linux/amd64 | PyMySQL1.2.0, caching_sha2_password |
| MariaDB |11.4.14-MariaDB-ubu2404 linux/amd64 | PyMySQL1.2.0, mysql_native_password |

Новые clients работают на macOS Intel/Python3.12. Все native подключения TLS с CA и проверкой originalhost. Образы закреплены digest в reference files; proprietary server images не включены в wheel/sdist. SQLServerDeveloper используется исключительно для synthetic nonproduction tests. Другие версии/OracleEdition/SQLServerauthпрофили/AmazonS3 не объявлены проверенными.

## Регрессия и сборка

- Backend: **1119 PASS**, два прежних deprecation warnings, [JUnit](backend.xml). Полный набор включает v01–v051 contracts, isolated process/recovery/resource security и новый реальный noTLS wiretest. После Oracle MV SQL-only fix дополнительно **120 PASS** адресных contract tests и реальный MV fixture.
- Frontend: **65 PASS**, 9files (прежние61 и4новых). tsc/Vite production builds проходят; два последовательных asset build совпадают. Предупреждения Vite chunk>500KiB/react directive сохранены, не ошибки.
- Прежние реальные integration **22 PASS**, [evidence](integration-results.json). PG14/18 реальный Append/Upsert30005input +контрольные значения/rollback/cancel/restart — [PG regression](pg-regression-results.json).
- Installed v051→0008 migration: точные значения всех13PG компонент, неизменные source/snapshot/pipeline/version/history digests — [migration](migration-results.json).
- Все шесть прежних PG/ClickHouse/MinIO потоков повторно exactPASS — [legacy](legacy-cross-platform-results.json).
- Воспроизводимые assets, wheelPython/static equality, sdist inventory и installedHTTP — [build](build.json); full/base installed venv — [install](install-results.json), [base](base-install-results.json); пять отдельных extras — [optional matrix](optional-install-results.json).

В sandbox первый непривилегированный backend запуск получил11EPERM failures на bind/process до проверяемого поведения; затем полный разрешённый запуск1119PASS. Первый Browser запуск остановился на locator offlinecompare, locator исправлен и все5E2E прошли. После обнаружения раннего catalog screenshot ожидание загрузки исправлено; окончательные снимки и visual review перечислены в visual evidence. Неудачные raw diagnostics хранятся только в ignored private directories.

## Настоящие native проверки

| Область | Evidence |
|---|---|
| MySQL иMariaDB, по28check/server: TLS/auth/DNS/hostname, limited privileges, metadata/compositeFK/quotedUnicode/generated/defaults, UInt64/decimal38/NULL/binary/temporal, Append/compositeUpsert, ambiguouskeys/InnoDB/rejectedzero-date, cancel/deadlock/concurrency/rollback/actualcommitlostACK | [mysql-live](mysql-live-results.json) |
| Oracle14checks: TCPS/auth/hostname/policy, catalogs/keys/comments/sequences, exactdecimalUnicodebinaryDATE/TZ, Append/compositeUpsert, duplicate/narrowing/constraintrollback, actualcommitlostACK, cancel | [oracle](oracle-results.json) |
| Oracle7edges: read/loadcancel, TZ/LTZ instant, boundedCLOB/NCLOB/BLOB, oversizedLOB, drift, concurrentNOWAIT | [edges](oracle-edge-results.json) |
| Oracle materializedview: one stable identity before pagination, nativekind/definition/exactread, ownschema cleanup | [MV](oracle-metadata-extras-results.json) |
| SQLServer15checks: TLS/auth/CA, restricteduser, metadata/compositePK/FK/constraints, exactdecimal38UnicodeNULL/TZ, Append/compositeUpsert, duplicate/constraint/forbiddenTarget/drift, actualcommitlostACK/cancel | [mssql](mssql-results.json) |
| SQLServer7edges: oneDNSresolution/pinnedsocket/originalidentity, hostname, emptyvsNULL, actualdeadlock/loadcancel, oversizedLOB, ambiguousUpsert | [extended](mssql-extended-results.json) |
| SQLServer richnative types/UUID/XML/binary/rowversion/precision7failclosed; bounded80KBdefinitions; actualsequence withlimiteduser | [types](mssql-types-results.json), [bounds](mssql-metadata-bounds-results.json), [sequence](mssql-metadata-extras-results.json) |

Commit fault означает настоящий native commit с инъекцией потери ответа на границе adapter, затем независимое чтение фактических эффектов. Это не заявление об испытании каждого возможного сетевого отказа. Нет auto retry и false rollback. Controller/worker durable states/recovery/operator attestation дополнительно проверены common suite и прежней реальной PG regression. Native cancel/rollback выполняются настоящими драйверами, mocks не заменяют эти сценарии.

## Межплатформенный ETL и точность результата

Все16 потоков повторены после финального Mapping type gate — [cross-platform-results](cross-platform-results.json). Report содержит также сохранённые шесть legacy результатов; обязательных новых потоков именно16, их нельзя смешивать с legacy count.

| № | Сценарий | Проверка назначения |
|---|---|---|
|1|Oracle→PostgreSQL|полные typed tuples|
|2|PostgreSQL→Oracle|полные typed tuples|
|3|SQLServer→PostgreSQL|полные typed tuples|
|4|PostgreSQL→SQLServer|полные typed tuples|
|5|MySQL→PostgreSQL|полные typed tuples|
|6|PostgreSQL→MySQL|полные typed tuples|
|7|MariaDB→PostgreSQL|полные typed tuples|
|8|PostgreSQL→MariaDB|полные typed tuples|
|9|Oracle→SQLServer|полные typed tuples|
|10|MySQL→MariaDB|полные typed tuples|
|11|MariaDB→MySQL|полные typed tuples|
|12|Oracle+SQLServer→Join→ClickHouse|полный независимый Join result|
|13|MySQL+PostgreSQL→Aggregate→MinIOParquet|все manifest parts, independent grouped expected tuples|
|14|MinIOParquet→Oracle|полные typed tuples|
|15|MinIOParquet→SQLServer|полные typed tuples|
|16|MySQL→ClickHouse|полные typed tuples|

Expected данные заданы независимо от native destination reader: ids1–3, `alpha`/NULL/`Привет 世界`, Decimal12.340001/NULL/−0.000001, microsecondtimestamp/NULL; aggregate expected группы `(a,6,6)`, `(b,6,2)`, `(c,NULL,2)`. Доказательство — сравнение всех значений, не count. В evidence строки sample не сохраняются; эти значения — явно описанный synthetic test fixture.

Четыре Target Upsert через immutable version/physicalplan/worker/controller — [engine-upsert](engine-upsert-results.json). Смешанные update+insert сверены целиком. MySQL/MariaDB affectedrows4 на3inputs отражают native ODKU semantics; Oracle/MSSQL3. Во всех случаях commitACK и transactional_commit, не CH batchACK или S3 manifest.

## Browser, безопасность и ресурсы

Installed package Browser выполняет создание всех4подключений, ConnectionCheck, discovery, metadata snapshot/offlinecompare/export, явный Prepare/Start/confirmation для четырёх Upserts. ПослеBrowser каждый nativeTarget прочитан отдельно и целиком. [Browser evidence](browser-results.json), [галерея](index.html), [visual evidence](visual-results.json).

Network enforcement проверен отдельно по transport: Oracle lifetime guard (redirect/failover закрыт), SQLServer suppliedsocket и изолированные namespaces/strictSAN, MySQL preconnected socket/originalSNI и отказ доauthpacket еслиTLSнет. AllDNSanswers/mixedDNS/mappedIPv6/pinning unit/wire tests вместе с realCA/hostname failures; no proxy/reconnect/driveroptions. Secrets: Fernet, write-onlyDTO, безопасныйIPC, privatefiles, absence inlocalStorage/export/args; knownprivatefixturesecret scan gitvisiblefiles/screenshots/unpackedarchives — [integrity](integrity-results.json). Не заявляется универсальный поиск всех мыслимых секретов.

[Independent review](../../docs/v0.5.2/REVIEW.md) и [финальный artifact review](final-review.json): APPROVE в указанном scope, конкретные defects исправлены и перепроверены. [Resource audit](resource-audit.json), [RESOURCES](RESOURCES.md). Старые expired TLS certs обновлены только на attested ownPG/CH/MinIO; CHhotreload безrestart, MinIOownPIDrestart с неизменными objectfilehashes — [PG](pg-tls-results.json), [CH/MinIO](legacy-tls-refresh-results.json). Protected5432/dataflow_pgdata/TASK004/credentials не изменялись.

## Известные ограничения и release gate

Поддержка ограничена заявленными версиями/движками/типами и trustedloopback. Без произвольного SQL, автоматического DDL, distributedtransaction/exactlyonce. Непроверенные filter/join/aggregatepushdown выключены, операции используют прежний localruntime либо отклоняются. Unicodecopy-safe перенос доступен; вычисляемая строковая collation semantics остаётся в прежнем ограниченном runtime. Decimal/UInt/temporal/LOB не переводятся скрытно с потерями. Детальные failclosed ограничения — individual compatibility profiles и NativeTypes.

Четыре новых драйвера optional; PyMySQL общий дляMySQL/MariaDB, но descriptors/versionprofiles/liveevidence раздельны. Обычная работа не требует admin; adminfixture credentials только для создания/удаления собственных testobjects. Все серверные образы используются локально и не распространяются. Пользовательская оценка preview остаётся отдельным release gate; финальный tagv0.5.2, push и публичное развёртывание не выполнялись.
