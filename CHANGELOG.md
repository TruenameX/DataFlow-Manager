# 25.12.2026 · v0.5.7 · Локальная контрольная точка принята

[Решение владельца](tests/v057/CLOSURE.md) завершает локальную стабилизацию. 11 PASS, 7 PARTIAL, AC06 BLOCKED. Программная реализация и локальная проверка Spark PARTIAL. DuckDB по умолчанию. Production Spark заблокирован через infrastructure_acceptance_pending. Ручная UAT не проводилась. Релиза нет.

---

# 24.12.2026 · v0.5.7 · PARTIAL

FIN01–FIN07 · Проверен изолированный маршрут ExecutionController с сервисной БД, явным экспортом, Spark Standalone, PostgreSQL Target и историей в браузере. Проверены Parquet, сверка с DuckDB, сохранение права выдачи при замене Gateway и восстановление IN_DOUBT. Обычная установка использует DuckDB. Внешний Submit и релиз закрыты. Остаются общая физическая квота, доказательства защиты внутренних соединений, восстановление активного задания и AC06. [Результаты](tests/v057/REPORT.md) и [порядок запуска](docs/v0.5.7/RUNBOOK.md).

---

# 23.12.2026 · v0.5.7 · PARTIAL

INF01–INF04 · Добавлены IsolatedSupervisor и транзакционная защита одной активной группы слотов. Подтверждены два распределённых маршрута на синтетических данных. Для noexec tmpfs инженерный профиль использует LZ4 также для shuffle map status. [Инструкция](docs/v0.5.7/RUNBOOK.md).

---

# 22.12.2026 · DataFlow Manager v0.5.6 · Lakehouse

0.5.6.dev0 · Добавлены локальный каталог таблиц Iceberg, выбор и сравнение снимков, Time Travel, Preview, привязка Source, выборочное чтение активных файлов и отображение в плане исполнения. Новая опциональная группа lakehouse.

---

# 0.5.5.dev0 · В разработке

Добавлены каталог партиций HDFS, сравнение до файла, выбор групп и интеграция с Source, планом и историей. Исполнитель ограничивает открытие файлов сохранённым набором. Совместимость с 0010_storage сохранена. [Инструкция](docs/v0.5.5/RUNBOOK.md).

---

# 0.5.4.dev0 · 13 декабря 2026

21.12.2026 · [ST06 ACCEPTED WITH LIMITATIONS](tests/v054/st05/st06/UAT_DECISION.md). Владелец принял технические результаты C без полной ручной UAT. UAT-001 исправлен, обязательный ручной повтор отменён. Физический Retina — NOT PERFORMED. AC31 PARTIAL, AC36 PASS в доверенном изолированном профиле. Стенды B и C остановлены, очистка подтверждена. Релиз не разрешён.

[Контрольная точка C](tests/v054/st05/CHECKPOINT.md) · [Результаты проверки](tests/v054/st05/st06c/RETEST.md). Сборка остаётся development.

## История технических проверок

## 20 декабря · FG04c

[Контрольный ETL](tests/v054/st05/fg04c/REPORT.md) завершён. DuckDB подтвердил 3 строки в двух частях Parquet. Независимая проверка очистки прошла. AC31 остаётся PARTIAL.

## 20 декабря · FG04b

Добавлен локальный канал через проверенный ID контейнера без публикации портов Docker. [Вторая попытка](tests/v054/st05/fg04b/REPORT.md) остановилась до ETL. После очистки исправлен конфликт имён при создании канала, добавлены регрессионные проверки.

## 19 декабря · FG04

[Одноразовый запуск](tests/v054/st05/fg04/REPORT.md) остановлен до подключения к PG18 при проверке порта. Ресурсы удалены. Контрольный ETL не выполнен.

## 19 декабря · закрытие SEC-054-001

Исторический нативный PG14 выведен из эксплуатации. Владелец принял остаточный риск и [закрыл инцидент](tests/v054/st05/SEC-054-001.md). Остальные условия FG04 сохраняются.

## 19 декабря · ST05-F Completion

- [Испытательный профиль](tests/v054/st05/completion/REPORT.md) проверяет происхождение потомков, регистрирует намерения до создания ресурсов и контролирует остановку независимо от launcher. Прямой вход закрыт.
- Пройдены 56 автономных и 22 адресные проверки. На момент Completion FG04 ожидала решения по SEC-054-001. Прежний PG14 зарегистрирован как нативный. Контракты продукта и лимиты прежние.

## 15 декабря · ST05-C и ST05-F

- Восстановлены все 50 исходных MEM. [Независимое ревью](tests/v054/st05/final_gate/REVIEW.md) потребовало дополнительных мер для потомков и аварийной очистки.
- Усилены проверки сценария UAT. Технический запуск заблокирован, решение по SEC-054-001 ожидается. Продукт B и его версии сохранены.

## 14 декабря · рабочее дерево ST04-B и ST05

- Родитель управляет рабочей областью Metadata и убирает копии после аварии. Проверки RSS работают независимо от stdout.
- Усилены предварительные проверки форматов, ограничена сериализация, исправлено ожидание завершения с заполненным stdout.
- Устранена воспроизведённая гонка между нулевым RSS при завершении и уведомлением asyncio. Нормативные лимиты, контракты и схема 0010 сохранены.

- Общий реестр семи файловых форматов, Local FS, SFTP, WebHDFS через HTTPS, расширенный MinIO и партиционированные наборы.
- Storage Explorer, явный preview, выбор листа, снимки, файловые Source/Target, проверка идентичности и публикация по manifest. Восстановление S3 учитывает UploadId.
- Миграция 0010 расширяет допустимые типы подключений. Базовые зависимости сохранены. [Проверки и ограничения](tests/v054/REPORT.md).

## 0.5.3 · локальная фиксация

Аннотированный тег v0.5.3 на ecc4892, 10 профилей. Teradata заблокирована, [прежние оценки](tests/v053/ACCEPTANCE.md) и [отчёт Vertica](tests/v053/SECURITY_INCIDENT.md) сохранены.

---

# [Unreleased 0.5.3.dev0] — MPP & Analytical Connectors

- Расширены Connector SDK, метаданные, типы и Console. Добавлены миграция 0009, COPY и Stream Load с учётом подтверждённых и неопределённых результатов.
- Приняты в ограниченный состав Greenplum, Vertica и StarRocks. Teradata остаётся закрытым адаптером. Добавлены отказы для сохранённых подключений, импорта, выдачи разрешений и исполнения.
- Обновлена диагностика тестового стенда Vertica после ротации ключей NMA. Сохранены [результаты исходной приёмки](tests/v053/ACCEPTANCE.md) и [повторные проверки](tests/v053/CLOSURE.md).

---

# [Unreleased 0.5.2.dev0] — Relational Connectors

Добавлены Oracle ThinTCPS, SQLServerTDS/TLS, MySQL иMariaDBInnoDB adapters, strict optionaldriver groups, native type mappings и transaction strategies. SDK/planner/metadata расширены обратно совместимо; migration0008 сохраняет исторические rows/versions. Console поддерживает nativehierarchies, offlineinspector/compare/export иадаптивныеформы. Реальные16crossflows/4Upserts, regression/installedBrowser/security/build/evidence — tests/v052/REPORT.md. IBM Db2 исключён из действующейroadmap. Baselinev051 локальнозафиксирован; finalv052tag/push/publication не выполнялись.

---

# [Unreleased 0.5.1.dev0] — Universal Data Connector Framework

Добавлены trusted Connector SDK/Registry, contextual capabilities, versioned encrypted connections, typed Dataset/Arrow bridge и generic snapshots. PostgreSQL вынесен в adapter без утраты legacy API/plans. Реализованы TLS ClickHouse25.8.33.6 MergeTree batch Append и S3/MinIO Parquet/CSV/JSONL/create-only multipart/manifest с native effects/recovery. Universal planner/runtime и Console поддерживают6реальных межплатформенных потоков. Migration0006/0007, connector UI, exact integration/fault/security/installedbrowser/build/visual evidence и guide добавлены. Ограничения и результаты — tests/v051/REPORT.md; окончательный tagv0.5.1 до owner evaluation не создан.

---

# [0.5.0] — ETL Execution Engine

- Добавлены durable execution runs/node executions/target outcomes/events/Target grants и migration0005. Неизменяемая исполняемая спецификация защищена digest и DB trigger; история переживает удаление pipeline/source и перезапуск API.
- Реализованы deterministic Physical Plan, actual schema/rights preflight, все13компонентов в ограниченном PG14.17/18.6 профиле, PostgreSQL pushdown и isolated DuckDB2.0.1 для cross-source. Decimal/NULL/timezone/quoted identifiers проверены реальными expected values; неподдерживаемые комбинации отклоняются до Target DML.
- Добавлены bounded extract/server cursors, AppendCOPY и UpsertONCONSTRAINT, точные pre-coercion Target checks, canonical duplicate keys, отдельная атомарная TX/Target, безопасные affected/committed/unknown метрики.
- Write default-deny, explicit revision-bound grants и подтверждение каждого запуска. Один owner/advisory lease, active1/queue4, idempotency, cancellation/deadline/memory/RSS/disk limits, managed workers/cleanup, durable commit-intent/outcome ACK, IN_DOUBT/PARTIAL/recovery/operator attestation без auto retry.
- Console «Выполнение»: каталог, граф физических стадий, узлы, метрики, события, Physical Plan, Target Transactions; Designer preparation сохранённой версии. Сохранены темы/масштаб/плотность/tabs/panels; исправлена читаемость длинного execution graph и layout таблиц при125/150%.
- Выполнены backend881/frontend61, legacyintegration22, реальные PG14/18 scalar/relational/resource/transaction/crash испытания, installed-wheel Browser2E2E с actual Target verification.58screenshots просмотрены. Отчёт/28AC/build/security/review/runbook/ресурсы — `tests/v05` и `docs/v0.5`.

Техническая приёмка28/28PASS, independent review APPROVE. Локальная фиксация v0.5.0 разрешена владельцем 07.12.2026 по технической приёмке. Evidence пользовательской UI-приёмки не предоставлены. Push и публикация запрещены. Предыдущие stable tags/evidence сохранены. Единственная новая backend dependency — exact DuckDB2.0.1; прежние locked versions не обновлены. Нет exactly-once/distributedTX/resume/CDC/schedules/publicdeploy/v0.6.

---

# [0.4.0] — ETL Pipeline Designer

Добавлены pipeline drafts с optimistic revision, неизменяемые версии, restore/duplicate/compare и migration0004; canonical metadata bindings со структурным excerpt, retention/drift и защитой конкурентной публикации. Реализованы13 ETL-компонентов, строгий Expression AST, типизация, DAG validation, Attribute Mapping, deterministic logical plan и параметризованный SELECT-only SQL Preview.

В DataOps Console добавлены каталог потоков и ReactFlow canvas с Inspector, Expression Builder, Mapping, Undo/Redo, panels/zoom/minimap/fit/autolayout/keyboard, версиями и JSON/plan/Markdown/SVG export/import с явным rebinding. Исправлены найденные review/E2E гонки Save/Reload/binding, numeric false-guarantee и responsive canvas150%. Сохранены security/Connection Check/Metadata contracts v0.1–v0.3. Исполнение ETL/SQL отсутствует.

Подготовлены real offline-source browser/PG18 стенд, screenshots обеих тем100/125/150, тестовые evidence, security review и воспроизводимый wheel/sdist с migrations/frontend source/lock. v0.3.0 локально зафиксирована по разрешению владельца; Релиз v0.4.0 разрешён владельцем к фиксации commit/tag и push в GitHub; отдельный GitHub Release не создаётся.

---

# v0.3.0 — локальный релиз

Владелец завершил пользовательскую оценку и разрешил локальный release commit/tag v0.3.0 и автономную v0.4. Проверка применимости прежних evidence/source hashes/секретов перед фиксацией PASS. Изменения релизного кода относительно принятого development build ограничены метаданными и отображением версии0.3.0; полная приёмка не повторяется. Релизная сборка и адресные frontend/metadata проверки записываются отдельно, прежние evidence сохранены. Push/публикация не разрешены. Следующий шаг — develop/v0.4, ETL Pipeline Designer, без исполнения ETL/SQL и без внешних подключений при проектировании.

---

# [Unreleased 0.3.0.dev0] — Metadata Management

M01–M07 реализованы; технические проверки пройдены, независимый review APPROVE;20/20 AC PASS. v0.3.0 release tag, commit/push/publication не выполнялись; новый UI ожидает оценки владельцем.

- Отдельный PG14/18 metadata engine: fixed catalog SQL, consistent read-only snapshot, streaming/result/time/resource caps, отдельные cancellable workers с безопасным TLS/policy и подтверждённым reap. Connection Check остался без SQL.
- Immutable metadata snapshots и migration0003, atomic revision-checked publication, current/history/stale/manual retention20/delete/cascade, bounded local service SQL.
- Metadata Explorer/Inspector/FK/columns/keys/constraints/indexes/generated DDL, object tabs, snapshot/object cross-source comparison с visibility-aware unknown/absence proof.
- Repository-only global/scoped search и JSON/CSV/Markdown export с sensitive opt-in и CSV formula protection. Темы, масштабы и плотности Console сохранены.
- Реально: backend771passed; отдельноintegration22passed; frontend38passed; nonadmin PG14.17/18.6 collector+HTTP+BrowserE2E PASS, cancellation/races/timeouts/limits/retention/offline PASS.66screenshots обеих тем100/125/150 просмотрены; воспроизводимая сборка/wheel/sdist/installedHTTP/preview smoke PASS.
- Исправлены все замечания промежуточного review, включая repeatedcancel, quoted search, свежийstale, FK lookup и позднийcomparison. Полные evidence/границы: tests/v03/REPORT.md, ACCEPTANCE.md, REVIEW.md, docs/v0.3/RUNBOOK.md.

---

# v0.2.0 — локальный релиз, 03.12.2026

Владелец принял DataOps Console и улучшения масштаба/читаемости, разрешил локальную фиксацию v0.2.0 и автономную разработку v0.3. Повторно выполнены frontend regression: 33 passed и production build: PASS. Прежние backend/live/browser evidence сохранены; backend не менялся. Версии Python package, API и frontend согласованы: 0.2.0. Локальный аннотированный tag v0.2.0 фиксирует этот выпуск; push и публикация в этом цикле запрещены. Следующий шаг — develop/v0.3, Metadata Management по docs/v0.3. Исторические ограничения ниже заменены текущим распоряжением владельца.

---

# Поправка v0.2 — UI Scaling & Readability

Реализовано, frontend/browser проверки пройдены; **ожидается повторная визуальная проверка владельцем до release commit/tag/push**. Дизайн DataOps Console, палитра, API, backend и зависимости сохранены.

- Базовый текст16px, вспомогательный14px, таблицы15px; заголовки28/20px, icons22/nav24px; controls40/42px, tabs40px, header56/activity60/status36px.
- Глобальный scale90/100/110/125/150, default100, quick125; independent compact/standard/comfortable density. Immediate apply/persistence, backward-compatible legacy preferences и reset.
- Rem/token geometry без transform:scale; scale-aware pointer panels и responsive CSS viewport, scrollable dialogs/tables/forms, scalable portal tooltips, ellipsis полного имени.
- Frontend33 passed, production build PASS; real CRUD/check при125%,288 principal screenshots обеих тем/трёх scales/шести viewports, DPR2 и дополнительный Output screenshot. Изображения фактически просмотрены, blocking visual defects не выявлены. Полная backend acceptance не повторялась, hashes27 backend/config/lock совпали.

[Галерея до/после](tests/ui_scaling/index.html), [отчёт](tests/ui_scaling/REPORT.md), [UX/design amendment](docs/v0.2/UI-SCALING.md).

---

# Изменения v0.2.0 — DataOps Console

02.12.2026 · техническая приёмка ACCEPTED, 15/15 PASS. Готово к локальной release-фиксации; commit/tag/push/publish v0.2 не выполнялись.

- React19 / strict TypeScript / Vite8 Console: Dashboard, каталог PostgreSQL, Explorer, карточка, создание/частичный PATCH/явное изменение пароля/подтверждённое удаление.
- Явный Connection Check без retries/дублей, привязка результата к updated_at, stale/late/delete handling, безопасная session Output Panel.
- Вкладки с dirty guards (включая browser Back), изменяемые/сворачиваемые/максимизируемые панели, поиск/фильтр/сортировка, light/dark/system, density, UI preferences, keyboard shortcuts.
- Same-origin production serving из Python wheel; loopback Host/Origin/Fetch Metadata guard, CSP и безопасные headers. Existing REST DTO/SQL/Fernet/TLS/allowlist/workers/recovery сохранены.
- Проверено: backend 736 passed/21 opt-in skipped; отдельно live22 passed; frontend 28 passed; real browser E2E PASS с PG18/PG14 TLS/SCRAM и policy rejection;56 screenshots +8 contact sheets; reproducible assets/wheel и production/dev runbook PASS; независимый review APPROVE.
- Исправлены найденные review дефекты R1–R5 (dirty navigation/refetch/delete/late CRUD и приватность test diagnostics). Исходный v0.1.0 tag/evidence сохранён.

Матрица/evidence: [tests/v02/ACCEPTANCE.md](tests/v02/ACCEPTANCE.md). Ограничения/запуск: [release notes](RELEASE_NOTES.md), [runbook](docs/v0.2/RUNBOOK.md).

---

# Changelog

## [0.1.0] — 2026-12-02

Первый принятый релиз: **RELEASED LOCALLY**, техническая приёмка **ACCEPTED** в доверенном локальном macOS-профиле.

### Реализовано

- API создания, списка, чтения, изменения и физического удаления PostgreSQL-источников.
- Хранение конфигураций в PostgreSQL, миграции Alembic и транзакционные гарантии.
- Шифрование паролей Fernet; доставка ключа и пароля служебной БД через защищённые secret sources.
- Явная проверка сохранённого подключения: точная allowlist, CIDR, fail-closed mixed DNS, pinned hostaddr, TLS verify-full и SCRAM без SQL.
- Одноразовые workers, лимит проверок, deadline, контролируемый cleanup/recovery и безопасные ошибки.
- Read-only deployment preflight, эксплуатационный runbook и процедура backup/restore.

### Проверено

30/30 AC PASS; TASK-023a/023/024 ACCEPTED; offline 717 passed / 21 opt-in skipped / 2 warnings; live integration 22 passed. Real HTTP E2E, runbook, backup/restore PASS; независимый review APPROVE. Подробности и границы — [приёмка](tests/release_acceptance/REPORT.md).

В финализации исправлены только описания релизного состояния и состав репозитория: метаданные уже имели версию 0.1.0, зависимости и production-код сохранены. Локальные секреты и runtime-артефакты исключены, переносимые evidence очищены от персональных абсолютных путей.

Исполнение ETL, веб-интерфейс и публичное развёртывание вне v0.1.0. [Release notes](RELEASE_NOTES.md).

Локальная фиксация выполнена по разрешению владельца: commit `Release DataFlow Manager v0.1.0`, аннотированный tag `v0.1.0`. Push и публикация не выполнялись.
