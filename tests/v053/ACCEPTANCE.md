# v0.5.3 — фиксированные40AC

32 PASS, 4 PARTIAL, 4 NOT VERIFIED. Исходная матрица сохранена. Решение об ограниченном составе принимается отдельно. [Результаты и границы проверок](REPORT.md). PASS относится к разрешённым профилям, Teradata не включена в число работающих серверов.

| ID | Критерий | Статус |
|---|---|---|
| AC01 | Обратно совместимое расширение Connector SDK | PASS |
| AC02 | Сохранение семи существующих коннекторов | PASS |
| AC03 | Greenplum Connection Check/security | PASS |
| AC04 | Greenplum Metadata | PASS |
| AC05 | Greenplum batch read | PASS |
| AC06 | Greenplum Append/Bulk | PASS |
| AC07 | Teradata Connection Check/security | NOT VERIFIED |
| AC08 | Teradata Metadata | NOT VERIFIED |
| AC09 | Teradata batch read | NOT VERIFIED |
| AC10 | Teradata Append/Bulk | NOT VERIFIED |
| AC11 | Vertica Connection Check/security | PASS |
| AC12 | Vertica Metadata | PASS |
| AC13 | Vertica batch read | PASS |
| AC14 | Vertica Append/Bulk | PASS |
| AC15 | StarRocks Connection Check/security | PASS |
| AC16 | StarRocks Metadata | PASS |
| AC17 | StarRocks batch read | PASS |
| AC18 | StarRocks Append/Bulk | PASS |
| AC19 | Upsert profiles/rejection | PASS |
| AC20 | Native Type Mapping | PASS |
| AC21 | Type compatibility | PASS |
| AC22 | Distribution/Partition/Storage Metadata | PASS |
| AC23 | SQL dialects/Preview | PASS |
| AC24 | Capability-aware planner | PASS |
| AC25 | Pushdown equivalence | PASS |
| AC26 | 16 required cross-platform flows | PARTIAL |
| AC27 | Transaction/Publication Contract | PASS |
| AC28 | Partial effects/IN_DOUBT | PASS |
| AC29 | Cancellation/recovery/cleanup | PASS |
| AC30 | Batch/resource limits | PASS |
| AC31 | Capability/Target authorization | PASS |
| AC32 | Network security | PARTIAL |
| AC33 | Credentials/user-data security | PARTIAL |
| AC34 | Connector Manager/Metadata Explorer | PASS |
| AC35 | Designer/Workspace | PASS |
| AC36 | Themes/scaling/Retina | PASS |
| AC37 | Real integration/Browser E2E | PARTIAL |
| AC38 | Regression v01–v052 | PASS |
| AC39 | Reproducible build/optional installs | PASS |
| AC40 | Docs/evidence/independent review | PASS |

AC07–10 требуют реальной Teradata. AC26 и AC37 остаются частичными из-за пяти потоков и отсутствия Browser E2E с этой БД. AC32 покрывает реальный транспорт драйвера Teradata только до границы native DB. AC33 отмечает утечку и последующую замену временного ключа NMA. Сканирование артефактов не отменяет этот инцидент.

## Разбор восьми незакрытых критериев

| Критерий | Основание | Решение |
|---|---|---|
| См. AC07–10 | Нет native Teradata для Connection Check, metadata, read, Append/Bulk | NOT VERIFIED по каждому |
| См. AC26 | 11/16 прошли. Все пять пропусков содержат Teradata | PARTIAL |
| См. AC32 | Проверен [транспорт](teradata-transport-results.json), нет аутентифицированной сессии Teradata | PARTIAL |
| См. AC33 | Раскрытие тестового ключа Vertica при диагностике | PARTIAL даже после [устранения последствий](SECURITY_INCIDENT.md) |
| См. AC37 | 9/9 запущенных Browser E2E прошли. Реальный профиль Teradata отсутствует | PARTIAL |

Семь критериев связаны с [TERADATA-LIVE-ACCEPTANCE](../../docs/BACKLOG.md#teradata-live-acceptance). AC33 имеет самостоятельную причину. [Решение по десяти профилям](CLOSURE.md) не меняет ни одной строки матрицы.
