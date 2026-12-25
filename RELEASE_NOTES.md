# 25.12.2026 · v0.5.7 · Локальная контрольная точка принята

[Решение владельца](tests/v057/CLOSURE.md) завершает локальную стабилизацию. 11 PASS, 7 PARTIAL, AC06 BLOCKED. Программная реализация и локальная проверка Spark PARTIAL. DuckDB по умолчанию. Production Spark заблокирован через infrastructure_acceptance_pending. Ручная UAT не проводилась. Релиза нет.

---

# 24.12.2026 · v0.5.7 · PARTIAL

FIN01–FIN07 · Проверен изолированный маршрут ExecutionController с сервисной БД, явным экспортом, Spark Standalone, PostgreSQL Target и историей в браузере. Проверены Parquet, сверка с DuckDB, сохранение права выдачи при замене Gateway и восстановление IN_DOUBT. Обычная установка использует DuckDB. Внешний Submit и релиз закрыты. Остаются общая физическая квота, доказательства защиты внутренних соединений, восстановление активного задания и AC06. [Результаты](tests/v057/REPORT.md) и [порядок запуска](docs/v0.5.7/RUNBOOK.md).

---

# 23.12.2026 · v0.5.7 · PARTIAL

INF01–INF04 · Инженерный контур подтвердил реальную обработку на двух Executor одного Docker Desktop. Обычная установка работает без Spark. Публичный Submit закрыт, релиз не разрешён. [Инструкция](docs/v0.5.7/RUNBOOK.md).

---

# 22.12.2026 · DataFlow Manager v0.5.6 · Lakehouse

Предварительные заметки 0.5.6.dev0. Поддерживается Iceberg v2 через Local FS с Parquet, только чтение. Внешние каталоги и удаления отдельных строк недоступны. Нужен отдельный extra lakehouse. Миграция 0010_storage сохраняется. [Эксплуатация](docs/v0.5.6/RUNBOOK.md). Выпуск не опубликован.

---

# v0.5.5 · Предварительные заметки, выпуск не опубликован

Hadoop Partition Management работает в пределах одного HDFS Dataset. Для точного сравнения отсутствия нужны полные снимки одной области. При изменении исходного инвентаря подготовьте новую версию вручную. Отсутствуют автоматический replay и перенос удалений. Новые зависимости и миграции не требуются. [Ограничения и проверка](tests/v055/REPORT.md).

---

# Кандидат 0.5.4.dev0 · Object & File Storage

21.12.2026 · [ST06 ACCEPTED WITH LIMITATIONS](tests/v054/st05/st06/UAT_DECISION.md). Владелец принял технические результаты C без полной ручной UAT. UAT-001 исправлен, обязательный ручной повтор отменён. Физический Retina — NOT PERFORMED. AC31 PARTIAL, AC36 PASS в доверенном изолированном профиле. Стенды B и C остановлены, очистка подтверждена. Релиз не разрешён.

[Контрольная точка C](tests/v054/st05/CHECKPOINT.md) · [Результаты проверки](tests/v054/st05/st06c/RETEST.md). Сборка остаётся development.

## История технических проверок

**20 декабря 2026 · ST05-F COMPLETE.** [Контрольный запуск FG04c](tests/v054/st05/fg04c/REPORT.md) прошёл. DuckDB подтвердил все три строки Target, очистка проверена независимо. Кандидат B сохранён. Предлагается 39 PASS, включая AC30 и AC36 в доверенном профиле. AC31 PARTIAL. [SEC-054-001 закрыт](tests/v054/st05/SEC-054-001.md). ST06 и релиз требуют отдельных решений.

**ST05 · версия разработки, выпуск не авторизован.** [Сводка кандидата 8838e474ee5b](tests/v054/st05/FINAL_ACCEPTANCE.md) имеет приоритет над прежними числами ниже. Доступны аварийная очистка Metadata и раздельный контроль RSS и пика процесса. Жёсткая граница кратких native-аллокаций не доказана. Остаётся AC31 PARTIAL. Оценка владельца не получена.

Локальная проверка [по 40 критериям](tests/v054/ACCEPTANCE.md). Семь форматов × четыре хранилища, 18 реальных ETL-потоков с независимой проверкой назначения. [Инструкция](docs/v0.5.4/RUNBOOK.md) описывает установку extras и миграцию 0010. Перед запуском зарегистрировать закрытые корни и доверенные endpoint. Публикация только новых файлов. Не использовать недоверенные бинарные файлы или совместно изменяемые каталоги. Пользовательская оценка не зафиксирована, финальный тег и публикация отсутствуют.

Предшествующий v0.5.3 зафиксирован локально с [ограниченным составом](tests/v053/CLOSURE.md). Нет доказательства отсутствия внешних копий диагностического вывода Vertica. Терминальный статус Teradata — NOT VERIFIED.

---

# v0.5.3.dev0 · подготовка локального релиза

**READY FOR RELEASE WITH DOCUMENTED LIMITATIONS**

**Ограниченный состав v0.5.3 — 10 проверенных коннекторов.** Greenplum, Vertica и StarRocks прошли реальные испытания. Семь ранее принятых профилей прошли регрессию. Teradata **NOT VERIFIED**. Установка драйвера не открывает подключения и ETL.

[Решение по составу](tests/v053/CLOSURE.md) · [32 PASS, 4 PARTIAL, 4 NOT VERIFIED](tests/v053/ACCEPTANCE.md) · [TERADATA-LIVE-ACCEPTANCE](docs/BACKLOG.md#teradata-live-acceptance) · [Инцидент Vertica](tests/v053/SECURITY_INCIDENT.md)

Новые проверенные версии — Greenplum 7.1.0, Vertica 25.4.0-0 и StarRocks 4.0.18-bebaa45. Ограничения моделей таблиц и гарантий записи указаны в [матрице](docs/v0.5.3/CAPABILITIES.md). Из 16 потоков подтверждены 11. Пять требуют Teradata. AC33 остаётся PARTIAL после ротации ключей управления Vertica.

[Установка](docs/v0.5.3/INSTALLATION.md) · [Запуск](docs/v0.5.3/RUNBOOK.md). Финальная фиксация отложена до пользовательской оценки.

---

Локальная фиксация v0.5.2 разрешена владельцем 11.12.2026 по техническим evidence35/35. Пользовательская UI-приёмка не утверждается. Runtime release delta ограничен отображением версии; v0.5.3 начинается после release commit/tag. Push/publication не разрешены.

# DataFlow Manager v0.5.2 — Relational Connectors

Семьконнекторов в одном приложении: прежние PostgreSQL/ClickHouse/S3 и новыеOracle/SQLServer/MySQL/MariaDB. Подтверждённые версии/типы/движки иограничения — docs/v0.5.2/individualprofiles иSPECIFICATION.md; установка/preview — RUNBOOK.md; technicalevidence и35AC — tests/v052/REPORT.md иACCEPTANCE.md. НативныеAppend/Upsert используют perTargettransaction иIN_DOUBT безautoretry; CH/S3 гарантиинеослаблены. НетавтоматическогоDDL илиdistributedatomicity. User evaluation остаётся gate дляfinalv052tag; публичнаядоставка этойверсии неразрешена.

---

Локальная фиксация v0.5.1 разрешена владельцем 10.12.2026 по техническим evidence30/30. Пользовательская UI-приёмка не утверждается. Релизные изменения runtime ограничены отображением версии; v0.5.2 начинается после local release commit/tag. Push/publication не разрешены.

# DataFlow Manager v0.5.1 — кандидат для пользовательской оценки

Реализованы C01–C09: универсальные подключения/Dataset/capabilities, PostgreSQL, ClickHouse и S3/MinIO, межплатформенное исполнение и Connector Manager. Фактически925backend/61frontend/22legacyintegration PASS,6exactcrossflows, installedBrowser1PASS/no skips с тремя коннекторами,48screenshots обеихтем100/125/150 просмотрены. Native partial/unknown effects, multipart hardexit/recovery, conditional overwrite, UInt/Decimal/NULL/timezone и миграция installedv05 проверены. [Полный отчёт](tests/v051/REPORT.md), [30AC](tests/v051/ACCEPTANCE.md), [установка и preview](docs/v0.5.1/RUNBOOK.md), [SDK guide и ограничения](docs/v0.5.1/SPECIFICATION.md). Это техническая рекомендация для оценки, не пользовательская приёмка; releasecommit/tag/push/publication v0.5.1 не выполнены.

---

Локальный baseline v0.5.0 разрешён владельцем 07.12.2026 по технической приёмке; это не утверждение о проведённых пользовательских испытаниях. Исторические gate-формулировки ниже относятся к development snapshot.

# DataFlow Manager v0.5 — кандидат для пользовательской оценки

Техническая приёмка28/28PASS, independent review APPROVE; новый UI ожидает оценки владельца.

`develop/v0.5`, Python/FastAPI `0.5.0`, frontend `0.5.0`. Execution Engine исполняет конкретные неизменяемые версии Designer v0.4: все13компонентов в опубликованном ограниченном профиле, PostgreSQL pushdown и cross-source DuckDB2.0.1, пакетный Append/Upsert, явные Target permissions и Start, durable история/отмена/recovery.

Реально проверены PostgreSQL14.17/18.6, точные значения Decimal/NULL/timezone, составной Upsert, quoted identifiers, всеJoin/Union/Aggregate modes в заявленных границах, rollback/deferredcommitfailure/PARTIAL/IN_DOUBT, crash/restart/no replay, queue/resources/cleanup. Регрессия:881backend/61frontend/22reallegacyintegration; установленный wheel прошёл2BrowserE2E с проверкой реальных Target rows.58screenshots обеихтем100/125/150 и laptop/Retina просмотрены. Полные доказательства и итоговая рекомендация: [REPORT](tests/v05/REPORT.md), [28AC](tests/v05/ACCEPTANCE.md), [REVIEW](docs/v0.5/REVIEW.md), [галерея](tests/v05/index.html).

Установка/production/migration/recovery/preview — [RUNBOOK](docs/v0.5/RUNBOOK.md), [API](docs/v0.5/API.md), [runtime profile](docs/v0.5/SPECIFICATION.md), [security](docs/v0.5/SECURITY.md), [ресурсы](tests/v05/RESOURCES.md). Preview: `uv --cache-dir .uv-cache run python tests/v05/live.py --preview`. Владелец отдельно подтверждает синтетический Target и Start, затем проверяет фактические `(x,16,4),(y,12,2)` через `tests/v05/verify_preview.py`.

Execution opt-in `DATAFLOW_EXECUTION_ENABLED=true`; default старых deploy сохраняется. Migration0005 только для отдельно разрешённой serviceDB, forward-only; защищённаяPG5432 не мигрируется и не используется как ETL Target. Wheel содержит готовую Console, sdist включает Alembic/frontend source/lock. Фактическая установленная wheel installation с25hash-lockedruntime dependencies проверена, editable source не использовался.

Ограничения: trusted-local одинAPIworker/active1/queue4, finite scalar/collation/type whitelist, Source snapshot на подключение, один atomicTargetTX без распределённой атомарности. Нет exactly-once/auto retry/resume/CDC/расписаний/publicdeploy/multiuser. Cancel после commit permission может завершиться commit или IN_DOUBT. Внешние triggers/functions/audit не контролируются engine. Memory allocator/RSS polling не гарантируют абсолютный whole-process cap; физическое стирание temp/памяти не обещается. Новая версия UI требует пользовательской оценки перед финальным tagv0.5.0; commit/push/publication не выполнялись. v0.1.0–v0.4.0 сохранены.

---

# DataFlow Manager v0.4.0 — ETL Pipeline Designer

ETL Pipeline Designer добавляет декларативное проектирование потоков по сохранённым метаданным:13 компонентов, Expression Builder, Attribute Mapping, backend validation, immutable versions, logical plan и безопасный SQL Preview. Исполнение ETL, чтение пользовательских записей и запись в целевые PostgreSQL отсутствуют.

Релизная ветка `develop/v0.4`, Python/frontend `0.4.0`. Владелец прямо разрешил release commit, аннотированный tag `v0.4.0` и push в GitHub. Предыдущие стабильные tags сохранены; v0.3.0 — локальный release8dc9ea3. Полная техническая приёмка22/22PASS; release-проверки версии и сборки записаны отдельно от принятых development evidence.

Фактические проверки:853backend tests (771прежних+82новых),55frontend, отдельно22real legacyintegration,11real pipeline storageсценариев, realBrowserlegacyCRUD/Check+offlinePipeline,78screenshots. Финальный статус — [матрица22AC](tests/v04/ACCEPTANCE.md), подробности — [отчёт](tests/v04/REPORT.md), [security/review](docs/v0.4/REVIEW.md), [галерея](tests/v04/index.html).

Для оценки: `uv --cache-dir .uv-cache run python tests/v04/live.py --preview`. Требуются Docker Desktop и установленный frontend/runtime по [runbook](docs/v0.4/RUNBOOK.md). Команда выводит динамический loopbackURL, создаёт собственные UUIDfixtures, собирает метаданные и отключает тестовую SourceDB перед проектированием. Ctrl+C завершает API и очищает собственные fixtures. Контейнер собственного v04стенда сохранён; protected5432/dataflow_pgdata/TASK004 не менялись.

Migration0004 forward-only, только для отдельно разрешённой serviceDB; защищённая БД не мигрирована. Runtime warnings требуют будущих проверок данных; SQL Preview не является движком исполнения. На маленьком viewport при150% используйте maximize/collapse Inspector/palette и горизонтальный toolbar; miniMap скрывается, если перекрывала бы canvas. Открытых технических blocker-дефектов в отчёте нет; release commit/tag и push разрешены новым распоряжением владельца.

---

# v0.3.0 — локальный релиз

Владелец завершил пользовательскую оценку и разрешил локальный release commit/tag v0.3.0 и автономную v0.4. Проверка применимости прежних evidence/source hashes/секретов перед фиксацией PASS. Изменения релизного кода относительно принятого development build ограничены метаданными и отображением версии0.3.0; полная приёмка не повторяется. Релизная сборка и адресные frontend/metadata проверки записываются отдельно, прежние evidence сохранены. Push/публикация не разрешены. Следующий шаг — develop/v0.4, ETL Pipeline Designer, без исполнения ETL/SQL и без внешних подключений при проектировании.

---

# DataFlow Manager v0.3 — кандидат для оценки UI

Development build0.3.0.dev0 /frontend0.3.0-dev.0, develop/v0.3. Реализация M01–M07 и технические проверки завершены; независимый verdict APPROVE,20/20 AC PASS (tests/v03/REVIEW.md). **До оценки нового интерфейса владельцем v0.3.0 tag не создавать. Push/публикация не выполнялись.** Принятые локальные v0.1.0 иv0.2.0 сохранены.

Добавлены read-only metadata collection/schema selection, immutable snapshots/history/refresh/stale, Metadata Explorer/Object Inspector/FK/DDL, comparison версий и объектов разных источников, поиск и безопасный JSON/CSV/Markdown export. Architecture/model/UX/backlog: docs/v0.3/SPECIFICATION.md; contract: docs/v0.3/API.md; migration0003: migrations/versions/0003_metadata_snapshots.py.

Проверки: backend771passed/2warnings, standaloneintegration22passed, frontend38passed. Real PG14.17/18.6 collectors иBrowserE2E PASS; read-only/ChecknoSQL, immutable publication, runningPATCH/DELETE/cancel/dedup/cleanup, deadline/result limits, retention/current/delete/cascade иoffline viewing подтверждены.66PNG×обе темы/scales100/125/150 плюс6contact sheets; реальные изображения просмотрены. Повторяемая frontend сборка, Python/static wheel hashes, sdist иinstalledHTTP smoke PASS. Полный состав/матрица/evidence — tests/v03/REPORT.md иACCEPTANCE.md.

Установка/production/dev/migrations/isolated preview/проверки — docs/v0.3/RUNBOOK.md. Для оценки без изменения защищённой БД: послеbuild `uv --cache-dir .uv-cache run python tests/v03/live.py --preview`; URLдинамическийloopback, Ctrl+Cочищает толькоегоfixture. --preview-smoke фактически выполнен.

Ограничения: trusted local одинAPIworker, без auth/publicdeploy/multi-user/SQL/data/DDL execution/ETL/monitoring. Только проверенные источники14.17/18.6. Metadata completeness ограничена видимостью и доступными usertype details; unknown вместо неподтверждённого удаления. DDL generated/incomplete. Jobs session-local, retentionручной20. Поздний cancel может завершиться атомарным сохранением; неподтверждённый reap закрывает admission до восстановления. Darwin memory ASlimit не заявляется. ЗащищённаяPG5432не мигрировалась; её миграция требует отдельного разрешения, автоматическийdowngrade не предусмотрен.

---

# v0.2.0 — локальный релиз, 03.12.2026

Владелец принял DataOps Console и улучшения масштаба/читаемости, разрешил локальную фиксацию v0.2.0 и автономную разработку v0.3. Повторно выполнены frontend regression: 33 passed и production build: PASS. Прежние backend/live/browser evidence сохранены; backend не менялся. Версии Python package, API и frontend согласованы: 0.2.0. Локальный аннотированный tag v0.2.0 фиксирует этот выпуск; push и публикация в этом цикле запрещены. Следующий шаг — develop/v0.3, Metadata Management по docs/v0.3. Исторические ограничения ниже заменены текущим распоряжением владельца.

---

**Предрелизная поправка UI Scaling & Readability реализована и проверена; ожидается повторная визуальная проверка владельцем. До неё release commit/tag/push запрещены.** [Галерея до/после](tests/ui_scaling/index.html), [результаты](tests/ui_scaling/REPORT.md). Backend не менялся. Техническая приёмка ниже относится к состоянию до этой UI-поправки.

# DataFlow Manager v0.2.0 — DataOps Console

**ACCEPTED / READY FOR LOCAL RELEASE**, 02.12.2026, trusted local macOS profile. Все 15 обязательных критериев PASS; независимый review рекомендует приёмку. Версия подготовлена на `develop/v0.2`; локальный commit/tag v0.2, push и публикация не выполнялись. Принятый `v0.1.0` / `3da93cf9290b9f3a3ea47392a6689b689350d003` сохранён.

## Что доступно
Dashboard, Explorer и каталог PostgreSQL, карточка/CRUD/частичный PATCH, явная смена пароля, явный Connection Check, безопасные результаты текущей сессии, вкладки и dirty guards, resizable/collapsible/maximized panels, поиск/фильтрация/сортировка, темы light/dark/system, плотность и локальные preferences, клавиатура и desktop1024–1920.

Frontend React19/TypeScript strict/Vite8, Query5 server state, Zustand только safe preferences/session UI, RHF forms, Lucide. Native dialogs/table и semantic CSS tokens заменяют необязательные UI dependencies. FastAPI раздаёт встроенный static и API с одного origin; отдельный frontend production server не нужен. Backend dependencies не обновлялись (uv.lock только project0.2 metadata).

## Проверка выпуска
- Backend: **736 passed,21 skipped,2 warnings**; opt-in отдельно **22 passed,1 warning**.
- Frontend: **28 passed**; реальный browser E2E **PASS**, без API mocks/retries, PG18.6 и PG14.17 TLS/SCRAM, wrong password refusal и policy rejection.
- Все 7 основных экранов ×2 темы ×4 viewport: **56 screenshots**, фактически просмотрены, +8 contact sheets и [галерея](tests/v02/screenshots/index.html).
- Clean npm ci, audit0; два идентичных frontend asset manifests; wheel assets match, installed wheel HTTP smoke; sdist без caches/secrets; реальные production8000/dev5173 proxy smoke PASS.
- Независимый [review APPROVE](tests/v02/REVIEW.md); [матрица15/15](tests/v02/ACCEPTANCE.md), [security](tests/v02/SECURITY.md), [итог](tests/v02/REPORT.md).

## Установка и запуск
Python 3.12/uv и Node 24 LTS/npm для сборки. Служебная БД, migrations, Fernet key, CA/allowlist и trusted-local permissions готовятся по прежнему [runbook](docs/RELEASE-RUNBOOK.md).

```bash
uv --cache-dir .uv-cache sync --locked
npm ci --prefix frontend
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache build
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Открыть http://127.0.0.1:8000. Dev/test команды, shortcut semantics и воспроизводимость: [runbook v0.2](docs/v0.2/RUNBOOK.md). .npmrc фиксирует workaround npm10 peer resolver; Node 24 установлен только в frontend dev tools. Production wheel содержит frontend, Node в runtime не нужен.

## Безопасность и ограничения
Только доверенный локальный loopback/same-origin профиль без пользовательской аутентификации. Нет публичного deploy, multi-user, ETL, SQL Workspace, metadata, мониторинга или серверной истории проверок. Same-UID/privileged процесс вне threat model. Проверены macOS 15.7.3/Python 3.12.6/Chromium Playwright; другие платформы/браузеры не объявляются принятыми.

/health — liveness, не readiness БД/ключа/workers. Connection Check относится к одной сохранённой конфигурации и текущей сессии. Серверный classifier не всегда получает SQLSTATE для неверного пароля: UI показывает фактический unknown_error, не придумывает authentication_error. Существующий PATCH без ETag сохраняет last-write semantics для выбранных полей; untouched поля не отправляются.

Пароль не возвращается API, не persist/query-cache/session-output, очищается из формы после завершения/отмены; гарантированное стирание browser memory не обещается. Raw E2E artifacts owner-only; публичные screenshots без заполненного password. Protected PG5432/dataflow_pgdata/TASK004 не использовались. [Реестр ресурсов](docs/v0.2/RESOURCES.md); PG18 exited/PG14 stopped после финального прогона.

---

## Архив release notes v0.1.0

# DataFlow Manager v0.1.0

**RELEASED LOCALLY — 02.12.2026.** Техническая приёмка ACCEPTED. Локальный commit `Release DataFlow Manager v0.1.0` и аннотированный tag `v0.1.0` выполнены по явному разрешению владельца на ветке `master`. Push и публикация не выполнялись. Хеш commit определяется командой `git rev-parse v0.1.0^{commit}`; его нельзя встроить в собственное дерево без изменения этого хеша.

## Состав и приёмка

Локальный API для PostgreSQL-источников: CRUD конфигураций, PostgreSQL/Alembic, Fernet и явная безопасная проверка сохранённого подключения. Check использует точный host/port/CIDR, проверяет все DNS-ответы, фиксирует hostaddr, сохраняет исходную TLS identity и выполняет TLS/SCRAM без SQL. Одноразовые workers ограничивают конкурентные проверки, deadline и восстановление; ошибки и диагностика не раскрывают секреты в проверенных каналах.

[Матрица](tests/RELEASE_AC_MATRIX.md): **30/30 PASS**. TASK-023a/023/024 ACCEPTED. Offline: **717 passed, 21 skipped, 2 warnings**; все opt-in интеграционные сценарии выполнены отдельно: **22 passed**. Real HTTP E2E, runbook, backup/restore PASS; независимый review APPROVE. [Итоговый отчёт](tests/release_acceptance/REPORT.md), [review](tests/release_acceptance/REVIEW.md).

Финализация меняет документацию/описательные метаданные и правила включения файлов. Production-код, миграции, зависимости и принятые критерии сохранены. Полная приёмка повторно не запускалась. [Проверка релизного состава](tests/release_acceptance/release_finalization.json).

## Установка и запуск

Поддержанный проверенный профиль: macOS 15.7.3 x86_64, Python 3.12.6, psycopg 3.3.8/libpq 18.0.6, служебная PostgreSQL 18.6 UTF8 с pg_unicode_fast; целевой PostgreSQL 14.17 проверен. `requires-python >=3.12` в метаданных не означает приёмку всех версий Python/ОС.

Из корня репозитория:

```bash
uv sync --locked
```

Перед запуском подготовьте выделенную служебную БД и роли, выполните миграции с ролью миграции, установите защищённые secret files, локальный CA и TOML allowlist, проверьте deployment preflight. Точные переменные, команда миграции, права и резервирование — в [runbook](docs/RELEASE-RUNBOOK.md). Документация не поставляет рабочие credentials или Fernet-ключи.

```bash
uv run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

`GET /health` — HTTP 200 и `{"status":"ok"}`, liveness без проверки БД и сети. API: `/api/v1/sources` и `/api/v1/sources/{id}/check`. Сервис запускается через указанную команду uvicorn.

## Безопасность и ограничения

- Только доверенная локальная среда и loopback; API без аутентификации. Публичный bind/proxy без отдельного проектирования доступа не поддерживается.
- Защита каталогов, CA, secret sources, привилегий БД и всех журналов/collectors — обязанность оператора. Same-UID/privileged нарушитель вне проверенной модели.
- Ключ Fernet и дамп БД резервируются раздельно в защищённых хранилищах; без ключа сохранённые credentials не восстановить. Off-host backup не заявлен как проверенная гарантия.
- DNS evidence использует контролируемый Python resolver и реальный process-scoped dyld connect observation; это не kernel-wide capture и не приёмка всех системных resolver/сборок.
- Deadline/recovery соответствуют B03/B09 на проверенном профиле, без hard-real-time, RPS или CRUD SLA.
- ETL execution, веб-интерфейс, расписания, публичный deploy, роли API, история проверок и пагинация вне v0.1.0.
- Две offline warnings относятся к deprecation Starlette/httpx и Alembic path_separator. Они не скрывают failed тестов.

## Релизный состав и локальные артефакты

Точный перечень всех файлов дерева релиза — [release_files.txt](tests/release_acceptance/release_files.txt). Включены production, миграции, нормативные документы, необходимые unit/integration/live harness, исследовательские исходники для воспроизводимости принятых evidence и очищенные доказательства приёмки.

Единственный сохраняемый PEM — **публичный синтетический CA** в test fixture для существующего TCP-hang теста; приватного ключа в релизе нет. Это не production trust store. TLS-тесты создают свежие временные CA/ключи.

Сырые локальные реестры PG18/PG14, secret files, приватные сертификаты/ключи, дампы, PostgreSQL data directories, runtime-журналы, кеши и локальные окружения исключены правилами ignore и точным manifest; файлы и инфраструктура не удалялись. [Переносимый снимок ресурсов](tests/release_acceptance/resource_inventory.json) — evidence, не ввод для live gate. Исторические UUID/порты не являются командами подключения. Для live повтора в другом checkout требуется собственный отдельно подготовленный и attested стенд; исходные локальные runtime-реестры не поставляются.

Публичные pytest log/XML и JSON evidence очищены от пользовательских абсолютных путей и имён хоста; результаты, счётчики и границы сохранены. Несанитизированные оригиналы оставлены локально в игнорируемом owner-only каталоге. Поля `${REPO_ROOT}` обозначают заменённый путь и не являются готовыми значениями operational registry.

## Локальная фиксация владельцем

Локальная фиксация выполнена после проверки manifest, staged-состава и секретов. Ниже зафиксированы использованные команды; повторный commit/tag не требуется. Не использовать `git add .`:

```bash
git --literal-pathspecs add --pathspec-from-file=tests/release_acceptance/release_files.txt
git diff --cached --check
git diff --cached --stat
git diff --cached
git commit -m "Release DataFlow Manager v0.1.0"
git tag -a v0.1.0 -m "DataFlow Manager v0.1.0 — accepted local release"
```

Перед созданием tag проверено отсутствие одноимённого tag; после создания подтверждено совпадение tag с release commit. Push/publish отдельно не разрешены этими командами. После фиксации можно обсуждать следующую версию новой задачей владельца; v0.2 не начата.
