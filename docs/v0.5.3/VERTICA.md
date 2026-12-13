# Vertica — подтверждённый native профиль v0.5.3

Реально испытан **Vertica Analytic Database25.4.0-0**, Linuxamd64, официальный `opentext/vertica-k8s` minimal image, immutable digest `dd1383aac8db63c9faaca3c0e524c31a143612e4fed6d5ed3708efd277225360`; клиент Python3.12/macOSIntel, **vertica-python1.4.0**. Native `display_license()` подтвердил CommunityEdition, Perpetual,1TB/3nodes. Изменения лицензии/часов/обход trial не выполнялись. Другие версии и многонодовый production cluster не проверены. Общие нормы — [SPECIFICATION](SPECIFICATION.md), конкретный ресурс — [reference](../../tests/v053/vertica-reference.json).

## Transport, security и privileges

Один разрешённый loopback endpoint. Все DNS answers проверяются до подключения; IP pinning реализован socket-level adapter драйвера с сохранением исходного TLS hostname/SNI. TLS1.2+, доверенный CA и hostname verification обязательны. Mixed DNS/IPv4-mapped normalization обрабатываются общей NetworkPolicy. Нет load balancing, backup hosts, proxy, автоматического reconnect, GSS или COPYLOCAL; пользовательские DSN/driver options не принимаются. Версия драйвера закреплена, поскольку transport integration зависит от его API. Отмена использует отдельный проверенный pinned TLS socket, sensitive backend cancellation token передаётся только после проверки сертификата.

Приложение работает обычной ролью без superuser; SELECT и явное разрешение Target обязательны. Append дополнительно требует native INSERT, Upsert — UPDATE и DELETE (последнее требуется native EXCLUSIVE LOCK; DELETE DML адаптер не выполняет). Fixtureadmin создаёт и удаляет исключительно свои UUID fixtures. Credentials/CA передаются через закрытые files/stdin, не argv; public JSON содержит только сводные результаты и hashes, без пользовательских строк. В pipeline/metadata/history секреты не добавляются.

## Metadata и native types

Иерархия Source→Database→Schema→Table/View→Columns. Native catalogs сохраняют columns/defaults/identity/generated attributes, enabled constraints, PK/FK/checks, comments, partition/group expressions, logical storage model, physical projections, segmentation, sort order и encoding. Projection не является самостоятельным Target. Каталоги описывают только доступные объекты; отсутствие доступа не приравнивается к удалению. View columns извлекаются из `v_catalog.view_columns`; nullability там неизвестна и помечается `nullability_known=false`. Effective privileges проверяются через [GET_PRIVILEGES_DESCRIPTION](https://docs.vertica.com/25.4.x/en/sql-reference/functions/management-functions/privileges-and-access-functions/get-privileges-description/). Никаких COUNT(*) по пользовательским таблицам, ANALYZE, EXPLAINANALYZE или изменений projections/segmentation.

| Native type | Canonical type / параметры | Runtime profile |
| --- | --- | --- |
| TINYINT/SMALLINT/INTEGER/INT/BIGINT | signed int64, native aliases | точные границы int64 |
| NUMERIC/DECIMAL/NUMBER(p,s) | decimal с p≤1024,0≤s≤p | read/write p≤38,s≤12; Decimal, без float fallback |
| FLOAT/REAL/DOUBLE PRECISION | float64 | только конечные точно представимые значения |
| BOOLEAN | boolean | Python bool |
| CHAR/VARCHAR/LONG VARCHAR | string, byte length | UTF8; фиксированная длина требует точного размера |
| BINARY/VARBINARY/LONG VARBINARY | binary, byte length | bytes; native hex transport, без decode в text |
| DATE | date | годы1–9999 |
| TIME(p),TIMESTAMP(p) | time/timestamp without timezone,p≤6 | microseconds без округления |
| TIMESTAMP WITH TIME ZONE | timestamptz,p≤6,UTC | aware datetime, native sessionUTC |
| UUID | UUID | UUID, без произвольного string cast |
| INTERVAL/TIMETZ/ARRAY/ROW/MAP/GEOMETRY/GEOGRAPHY | явно unsupported | операции отклоняются |

Неизвестный тип не преобразуется в string. Native metadata сохраняет исходное spelling и параметры даже при более узком local runtime. Несовместимые значения и lossy conversions отклоняются до записи. Исходная timezone-offset не сохраняется как отдельное свойство: timestamptz обозначает instant вUTC. Empty string и NULL различаются; nativeCOPY доказал Unicode, controls, quotes, backslashes, binary, Decimal38, dates/microseconds/tz/UUID.

## Read, bulk loading и transactions

Потоковый native cursor: ≤128 полей, request≤10000строк, фактический read batch≤128строк/8MiB, ≤1MiB/cell; native CASE size guard предотвращает получение слишком больших переменных значений. Native wire message ограничен8MiB до materialization. Catalog results≤20000строк/4MiB. Весь Dataset не загружается в память.

Append — **COPY FROM STDIN ENFORCELENGTH ABORT ON ERROR NO COMMIT**, данные ограниченного пакета передаются in-memory stream блоками64KiB. Native accepted/rejected counters проверяются; accepted обязан равняться числу входных строк, rejected=0. NO COMMIT проверен независимым observer: до explicitcommit строки не видны. Ошибка constraint после предыдущего удачного пакета откатывает всю TargetTX. Нет DDL, rejected-row files, постоянных staging tables или автоматического изменения назначения.

Upsert — только logical ordinary table с enabled validated PK/unique, nonnullable numeric/date key и точным порядком conflict columns; EXCLUSIVE LOCK NOWAIT + native MERGE для каждой входной строки под одной TX. Дубликаты ключей между пакетами отклоняются, tracking ограничен100000ключей. Disabled declarative constraints, views, external/temp/flex targets и identity/generated fields отклоняются. Конкурентный lock conflict возвращает контролируемый отказ без retry. Составной ключ и quoted Unicode/quote/percent identifiers фактически проверены.

Commit ACK означает commit конкретного Target; после потери подтверждения — `unknown_write_result`/IN_DOUBT, rollback не заявляется, автоматического retry нет. Это проверено **реальным commit**, после которого тест потерял ответ и независимо обнаружил результат. Query cancellation и заблокированный COPY отменены native запросом поTLS; rollback ACK подтверждён. Отмена сама по себе не означает rollback. Несколько Target не получают распределённую атомарность или exactly-once.

Собственные сессии имеют RUNTIMECAP120seconds и MEMORYCAP2G; actualSHOW проверен. Меньший256M не позволил nativeCOPY plan allocation(~1.84GB), поэтому профиль явно ограничен2G/session,3GiB/container,2CPU. Эти ограничения не гарантируют полный контроль удалённогоMPPcluster. Narrow SQL pushdown/AST/physical planning интегрируются общим runtime; native adapter evidence не доказывает ещё не выполненные cross-platform flows или BrowserE2E.

## Evidence, lifecycle и воспроизведение

[25native checks](../../tests/v053/vertica-results.json), [bounded resource benchmark](../../tests/v053/vertica-resource-results.json), [graceful lifecycle](../../tests/v053/vertica-lifecycle-results.json). Benchmark:10005синтетических строк/21COPYbatches≤500строк,79readbatches≤128строк; независимый nativeSELECT сравнил каждое значение с генератором и SHA256. Load2.3247s, clientPython peak2425865B, maxRSS37756928B, container около236MiB/3GiB. Это результат только данного профиля, без extrapolation throughput. В evidence нет записей Dataset.

После каждого прогона удаляются только его exactUUID fixtures. Persistent `/data` и credentials сохраняются; тяжёлый стенд штатно останавливается после nativeproof, чтобы предоставить память следующему профилю. `vertica_stand.load/attest` проверяет existing reference/run label; повторный create не нужен. Native helpers: `PYTHONPATH=tests/v053 uv run --all-extras python tests/v053/vertica_live.py`, затем `vertica_edges.py` и `vertica_resources.py`; pureguards — `pytest tests/v053/vertica_contracts_test.py`. Остановка/возобновление — только для attested ownedresource, не protected5432 и не чужих контейнеров.

Driver — официальный [vertica-python](https://github.com/vertica/vertica-python), Apache2.0, optionaldependency `vertica`. Сервер распространяется поставщиком по его условиям; image не включается в wheel/sdist проекта. Источник доступности CEimage: [публичное обсуждение OpenText](https://community.opentext.com/data-analytics/analytics-db/f/discussions/533981/vertica-ce-docker-image-missing); native license дополнительно проверен внутри конкретного стенда. Никаких коммерческих лицензий или платных ресурсов не приобретено.
