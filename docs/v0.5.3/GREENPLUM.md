# Greenplum — подтверждённый native профиль v0.5.3

Реально испытан **Greenplum Database 7.1.0**, backend PostgreSQL 12.12, coordinator и два primary segments, Linux/amd64; клиент macOS Intel/Python 3.12, psycopg 3.3.8. Это настоящий GPDB. Совместимость с GP6 и другими релизами GP7 не заявлена. Общие нормы — [SPECIFICATION](SPECIFICATION.md), точный fixture — [reference](../../tests/v053/greenplum-reference.json).

## Transport и права

Разрешён только проверенный сетевой политикой loopback coordinator: pinned hostaddr и исходное имя сервера, TLS 1.2+/CA/verify-full/SCRAM-SHA-256 (фактически TLS 1.3). Proxy, discovery, failover и альтернативные адреса не используются. Дополнительных соединений клиента с сегментами нет. Driver options и DSN из UI не принимаются. Существующий профиль безопасности PostgreSQL 14/18 не изменён.

Обычная роль приложения имеет SELECT/INSERT/UPDATE только на собственной синтетической схеме; superuser и право создания таблиц не требуются. Администратор fixture используется исключительно для подготовки и удаления собственных UUID-объектов. Query logging отключён в собственном fixture; credentials передаются через file/stdin, не через argv.

## Native metadata

Иерархия: Source → Database → Schema → Table/View → Columns. Native catalog сохраняет heap/ao_row/ao_column, ориентацию строк или столбцов, compression, hash/random/replicated distribution и ключи, partitions/definitions, indexes/sequences/comments. FK хранятся отдельно с указанием, что сервер не гарантирует обычное enforcement. Универсальная уникальность определяется только подтверждёнными valid/immediate native constraints. Оценка reltuples маркируется `catalog_estimate`, не вычисляется через COUNT(*); изменяющаяся оценка не входит в structure digest. Скрытые ANALYZE, EXPLAIN ANALYZE и административные запросы ко всем сегментам не выполняются.

## Чтение и запись

Используется ограниченный server cursor: ≤128 полей, ≤10 000 строк за запрос, 1 MiB на значение и 8 MiB на пакет. Размер значения проверяется сервером до материализации. Decimal, Unicode, NULL, binary, date и timezone сохраняются без fallback к float/string. Native descriptors шире поддержанного локального runtime: неподдержанные типы и операции явно отклоняются.

Append использует COPY FROM STDIN в одной native transaction. Отдельно испытаны heap, AO row, AO column, replicated и partitioned tables. External/staging tables, gpfdist и DDL не используются. Upsert ограничен heap с validated nonnullable PK/unique и проверенным distribution/key profile; выполняется UPDATE/INSERT под одной транзакцией с блокировкой SHARE ROW EXCLUSIVE NOWAIT. PostgreSQL ON CONFLICT не переносится автоматически. Повторные входные ключи, включая повторы между пакетами, отклоняются. AO Upsert и неподдержанные назначения закрыты. Составные ключи, constraints, конфликт конкурентной блокировки и rollback испытаны фактически.

Commit acknowledgement подтверждает только транзакцию конкретного Target. Потеря подтверждения приводит к IN_DOUBT без автоматического повтора и неподтверждённого rollback. Для отмены query/COPY требуется подтверждение native rollback. Реальные тесты сверяют независимые значения и SHA всех 10 005 строк нагрузочного набора, не только count. В испытанном fixture: шесть пакетов ≤2 000 строк, 0,414 s, client RSS 47 599 616 B, лимит контейнера 3 GiB/2 CPU. Это измерение данного профиля, а не обещание кластерной производительности. Session limits относятся только к собственным соединениям; абсолютный контроль ресурсов MPP не заявлен.

## Доказанный pushdown

Существующий Expression AST/compiler используется через локальное преобразование в virtual legacy binding исключительно при компиляции; сохранённые Dataset, атрибуты и планы не переписываются. Native SQL исполняется только как доверенный worker fragment; произвольного SQL API нет. Доказаны Filter, Select, Cast, Join, Aggregate, Sort, Distinct и Union в консервативном профиле точных scalar types/C collation; текстовые SQL projections явно используют COLLATE C. Narrowing, непроверенные функции, AVG и несовместимые типы не считаются эквивалентными. Разные подключения Source не объединяются в один remote query. Если эквивалентность не доказана, используется поддержанный локальный runtime либо операция отклоняется. Значения и полный порядок Sort сверены на настоящем GP7.

## Evidence и lifecycle

- [18 native checks](../../tests/v053/greenplum-results.json): PASS.
- [8 security/resource/cancellation edge checks](../../tests/v053/greenplum-edge-results.json): PASS.
- [9 native pushdown checks](../../tests/v053/greenplum-pushdown-results.json): PASS.
- [Lifecycle](../../tests/v053/greenplum-lifecycle.json): собственный контейнер остановлен после cleanup UUID-объектов; данные fixture сохранены в persistent writable layer `/data`, не в tmpfs.

Ресурс run `c892c3156d944c35b0eb8b0847680871`, SQL port `53881`; идентификатор контейнера и digest закреплены в reference/private registry. Он остановлен для последовательного испытания StarRocks; это не удаление стенда. Приватный registry с credentials/certificates игнорируется Git; публичные evidence не содержат credentials или пользовательских строк. PG5432, volume `dataflow_pgdata`, TASK-004 и неизвестные ресурсы не изменялись. Полная межплатформенная приёмка и Browser E2E имеют отдельный статус: native checks не заменяют эти сценарии.

## Дистрибутив и лицензирование

Fixture использует community [woblerr/docker-greenplum](https://github.com/woblerr/docker-greenplum), а не образ, заявленный как сертифицированный поставщиком. Испытан реальный [GPDB 7.1.0 source build](https://github.com/woblerr/gpdb/tree/7.1.0), pinned image digest `sha256:48039697ee35216a7e3685072bf949379506da4b06a398c55ee2da97a9a8eae5`. Исходный GPDB распространяется по [Apache License 2.0](https://github.com/woblerr/gpdb/blob/7.1.0/LICENSE); psycopg — по [LGPL](https://www.psycopg.org/license). Приложение не включает серверный образ или коммерческие компоненты в wheel/sdist; лицензии зависимостей сохраняются. Дополнительные соглашения и приобретение лицензий не требовались.
