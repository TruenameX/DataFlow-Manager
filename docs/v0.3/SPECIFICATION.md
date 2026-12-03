# DataFlow Manager v0.3 — Metadata Management

Статус: TECHNICALLY ACCEPTED /20AC PASS /independent APPROVE; owner UI review доrelease tag. Основание — распоряжение владельца 03.12.2026. Baseline v0.2.0 / 3b5dd46; v0.1.0 сохранён. Без push, публикации и v0.3.0 tag до оценки UI владельцем.

## PRD
Явный read-only сбор каталогов зарегистрированных PostgreSQL, выбор схем, неизменяемые снимки, offline explorer/inspector, сравнение снимков и объектов, поиск и JSON/CSV/Markdown export. Нет пользовательских записей, SQL workspace, DDL execution, ETL, monitoring или нового deployment profile. Поддержка PG14/18 объявляется только после реальных испытаний.

## Metadata Architecture
Отдельные collector/worker, bounded supervisor, domain/comparison/export, repository/service/API. Connection Check остаётся без SQL и без изменений. Worker повторно использует проверку destination/TLS параметров и network policy, Fernet decrypt только в дочернем процессе, pinned hostaddr/verify-full/SCRAM, очищенное окружение и stdin pipe. Deadline60s (cleanup2s), statement timeout10s, lock timeout1s, CPU30s, максимум2 workers/один на источник, результат8MiB, 20000 catalog rows/5000 objects. Отмена убивает и reap собственный worker. Ошибка/отмена не публикуют снимок. Служебный UoW закрыт до внешней сети. Его metadata SQL имеют локальные statement5s/lock2s. Чтение catalog results использует server-side cursor fetchmany(1), cumulative byte cap, enum label cap/row budget и UTF8byte text limit.

Фиксированные pg_catalog queries, qualified identifiers, параметры только schema names/OIDs. REPEATABLE READ READ ONLY, search_path pg_catalog, никаких user row SELECT. Видимость ограничена schema USAGE и правами на объекты/атрибуты. Completeness visible_only. Отдельная catalog-only coverage проверяет видимость всех поддерживаемых объектов каждого schema/kind без раскрытия скрытых имён: только при этом absence_proof разрешает added/removed; иначе отсутствующие в сравнении — unknown. Полнота деталей пользовательских типов остаётся ограниченной. Ограничения/неподдерживаемая версия/permissions/size/deadline классифицируются явно. Первичные источники: [PostgreSQL14 pg_attribute](https://www.postgresql.org/docs/14/catalog-pg-attribute.html), [pg_index](https://www.postgresql.org/docs/14/catalog-pg-index.html); [PostgreSQL18 SET TRANSACTION](https://www.postgresql.org/docs/18/sql-set-transaction.html), [Transaction Isolation](https://www.postgresql.org/docs/18/transaction-iso.html).

## Metadata Data Model
metadata_snapshots: UUID, source FK CASCADE, configuration updated_at revision, collected_at, format1, server_version, scope JSONB, completeness, payload JSONB. Payload хранит schemas и objects с оригинальными schema/name/kind, упорядоченными columns/keys и связями по schema/name. Снимки insert/delete only; UPDATE запрещён DB trigger. Current — последний успешно опубликованный снимок, stale вычисляется сравнением revision. Публикация атомарна под source row lock с повторной проверкой revision; параллельный PATCH/DELETE исключает публикацию. Ошибка обновления сохраняет предыдущий current. Сборы разных scope не объединяются. Retention: ручное удаление исторических снимков, до20 снимков на источник, явный отказ при лимите вместо скрытого удаления. После удаления current предыдущий становится current; stale/scope показаны явно. Credentials не входят в payload.

## UX/UI Specification
Новый раздел Метаданные внутри существующей Console и tokens/scale/density. Explicit source/schema selection → collection with observable status/cancel → saved snapshot. Lazy repository pages дерева, filters/search, object tabs, inspector Overview/Columns/Keys/Constraints/Indexes/Relationships/Definition. Связи только непосредственные FK. Definitions read/copy, реконструкции явно generated incomplete. Snapshot history и comparison selectors. Экспорт требует явного согласия на потенциально чувствительные comments/definitions; CSV защищён от formula injection. Output содержит только фиксированные безопасные события, без выражений и комментариев. Просмотр не подключается к источнику.

## Backlog
M01 engine → M02 storage/API → M03 explorer → M04 inspector → M05 comparison → M06 search/export → M07 real integration/visual/regression/review/build/docs. Статусы и evidence — Acceptance Matrix и PROJECT_HANDOFF; после каждого блока checkpoint.


## Функциональные блоки — фактический итог

| Блок | Реализация | Проверка |
|---|---|---|
| M01 | Catalog engine, isolated worker, bounded streaming runner | RealPG14.17/18.6, read-only/no user rows, limits/cleanup PASS |
| M02 | Immutable snapshots/repository/service/migration0003 | Realimmutable/races/retention/history/delete/cascade PASS |
| M03 | Lazy Metadata Explorer в Console | RealBrowser repository tree без source requests PASS |
| M04 | Object Inspector/FK/Definition | RealPG attributes/constraints/indexes; Browser tabs/FK PASS |
| M05 | Snapshot/object comparison, scoped visibility proof | Realadded/removed/modified/cross-source; unknown unit tests PASS |
| M06 | Repository search и safe export | Realquoted/global/scoped search; sensitive opt-in иCSV protection PASS |
| M07 | Regression/build/visual/docs/review | tests/v03/REPORT.md, ACCEPTANCE.md иREVIEW.md; owner UI review доtag |

Фактические API — [API.md](API.md), команды/retention/recovery — [RUNBOOK.md](RUNBOOK.md), security — [validation](../../tests/v03/SECURITY.md). Прежняя design system и UI scaling остаются нормативными в docs/v0.2, новый модуль использует те же tokens/rem/density. Техническая приёмка не означает публикации релиза.
