# 25.12.2026 · v0.5.7 · Локальная контрольная точка принята

[Решение владельца](tests/v057/CLOSURE.md) завершает локальную стабилизацию. 11 PASS, 7 PARTIAL, AC06 BLOCKED. Программная реализация и локальная проверка Spark PARTIAL. DuckDB по умолчанию. Production Spark заблокирован через infrastructure_acceptance_pending. Ручная UAT не проводилась. Релиза нет.

---

# 24.12.2026 · v0.5.7 · PARTIAL

FIN01–FIN07 · Проверен изолированный маршрут ExecutionController с сервисной БД, явным экспортом, Spark Standalone, PostgreSQL Target и историей в браузере. Проверены Parquet, сверка с DuckDB, сохранение права выдачи при замене Gateway и восстановление IN_DOUBT. Обычная установка использует DuckDB. Внешний Submit и релиз закрыты. Остаются общая физическая квота, доказательства защиты внутренних соединений, восстановление активного задания и AC06. [Результаты](tests/v057/REPORT.md) и [порядок запуска](docs/v0.5.7/RUNBOOK.md).

---

# 23.12.2026 · v0.5.7 · PARTIAL

INF01–INF04 · На одном Mac в Docker Desktop выполнены инженерные PostgreSQL и Parquet → Spark → PostgreSQL через runtime.execute, INNER JOIN и COUNT. Два Worker одного физического хоста не закрывают AC06. По умолчанию используется локальный движок. Production Submit закрыт. [Инструкция](docs/v0.5.7/RUNBOOK.md).

---

# 22.12.2026 · DataFlow Manager v0.5.6 · Lakehouse

DataFlow Manager 0.5.6.dev0 позволяет выбирать снимки локальной таблицы Iceberg v2, получать Preview и использовать таблицу в Pipeline. Нужен опциональный extra lakehouse. Поддерживается чтение ограниченного профиля Parquet. [Инструкция](docs/v0.5.6/RUNBOOK.md) · [Ограничения](docs/v0.5.6/SPECIFICATION.md).

---

# DataFlow Manager · 0.5.5.dev0

В версии разработки доступно управление партициями HDFS. Откройте сохранённый Dataset, сравните снимки, выберите группы и сохраните выбор как новый Source для Pipeline. Список файлов фиксируется в версии. Сравнение опирается на метаданные, повторный append может дублировать строки.

[Инструкция](docs/v0.5.5/RUNBOOK.md) · [Контракты](docs/v0.5.5/SPECIFICATION.md) · [Технический отчёт](tests/v055/REPORT.md). Ниже сохранена история предыдущих профилей.

---

# DataFlow Manager · 0.5.4.dev0

21.12.2026 · [ST06 ACCEPTED WITH LIMITATIONS](tests/v054/st05/st06/UAT_DECISION.md). Владелец принял технические результаты C без полной ручной UAT. UAT-001 исправлен, обязательный ручной повтор отменён. Физический Retina — NOT PERFORMED. AC31 PARTIAL, AC36 PASS в доверенном изолированном профиле. Стенды B и C остановлены, очистка подтверждена. Релиз не разрешён.

[Контрольная точка C](tests/v054/st05/CHECKPOINT.md) · [Результаты проверки](tests/v054/st05/st06c/RETEST.md). Сборка остаётся development.

Object & File Storage для DataOps Console. 13 проверенных профилей в документированных границах, Teradata закрыта. Локальный релиз v0.5.3 зафиксирован в ecc4892 с прежними ограничениями. Финальный тег 0.5.4 не создавался.

[Установка и синтетический preview](docs/v0.5.4/RUNBOOK.md) · [Возможности](docs/v0.5.4/SPECIFICATION.md) · [Результаты](tests/v054/REPORT.md) · [Приёмка](tests/v054/ACCEPTANCE.md)

---

# DataFlow Manager — MPP & Analytical Connectors v0.5.3

**READY FOR RELEASE WITH DOCUMENTED LIMITATIONS**

**Ограниченный состав v0.5.3 — 10 проверенных коннекторов.** Greenplum, Vertica и StarRocks прошли реальные испытания. Семь ранее принятых профилей прошли регрессию. Teradata **NOT VERIFIED**. Установка драйвера не открывает подключения и ETL.

[Решение по составу](tests/v053/CLOSURE.md) · [32 PASS, 4 PARTIAL, 4 NOT VERIFIED](tests/v053/ACCEPTANCE.md) · [TERADATA-LIVE-ACCEPTANCE](docs/BACKLOG.md#teradata-live-acceptance) · [Инцидент Vertica](tests/v053/SECURITY_INCIDENT.md)

Кандидат `0.5.3.dev0` в `develop/v0.5.3` ожидает пользовательской оценки.

[Scope/архитектура/SDK/security/bulk/metadata/publication/development guide](docs/v0.5.3/SPECIFICATION.md) · [capabilities11](docs/v0.5.3/CAPABILITIES.md) · [типы](docs/v0.5.3/TYPES.md) · [установка](docs/v0.5.3/INSTALLATION.md) · [запуск и preview](docs/v0.5.3/RUNBOOK.md) · [приёмка40AC](tests/v053/ACCEPTANCE.md) · [screenshots](tests/v053/index.html).

Базовый PostgreSQL stack сохраняется. Optional extras: `greenplum`, `vertica`, `starrocks`, `teradata`, общий `analytical`; прежние `relational`, `clickhouse`, `s3` доступны отдельно. Только синтетические данные и trusted loopback; защищённый PG5432/volume/TASK004 не используются. Новые тяжёлые preview-профили запускаются последовательно на собственных аттестованных resources. Source create/import/offline metadata не запускают ETL. Запись — explicit Target grant, Prepare/Start/confirmation. Push/publication/final tagv0.5.3 не выполняются, v0.5.4 не начинается.

---

## Историческое описание v0.5.2 (состояние до текущего baseline)


Один DataOps Console для PostgreSQL, ClickHouse, S3/MinIO, Oracle, Microsoft SQL Server, MySQL и MariaDB. R01–R09 реализуют native metadata, offline snapshots, типизированный ETL, Append/Upsert и фактические стратегии commit/publication. Ветка `develop/v0.5.2`, кандидат `0.5.2.dev0`; local baseline v0.5.1 — `1f35a6f`/annotatedtag. Финальный tagv0.5.2 ожидает пользовательской оценки; push/public deployment не выполняются.

[Установка и preview](docs/v0.5.2/RUNBOOK.md) · [драйверы](docs/v0.5.2/INSTALLATION.md) · [SDK/архитектура/capabilities/security/новый коннектор](docs/v0.5.2/SPECIFICATION.md) · [типы](docs/v0.5.2/NATIVE_TYPES.md) · [отчёт](tests/v052/REPORT.md) · [35AC](tests/v052/ACCEPTANCE.md) · [screenshots](tests/v052/index.html) · [review](docs/v0.5.2/REVIEW.md).

Python3.12/uv, Node24. Базовая установка `uv sync --frozen` требует только PostgreSQL stack. `--extra oracle`, `--extra mssql`, `--extra mysql`, `--extra mariadb` или `--extra relational` устанавливают выбранные драйверы; `--all-extras` добавляет также ClickHouse и S3/Arrow. Системные OracleClient/MicrosoftODBC не нужны для проверенных профилей. Wheel включает готовую Console, sdist — migrations/frontend/locks/docs.

Синтетический preview: `uv run --all-extras python tests/v052/engine_upsert.py --preview --installed --profile all`. Доступны профили `mysql` (включаетMariaDB), `oracle`, `mssql`, `all`; URL/identity выводятся после readiness. Четыре готовых relationalTargetUpsert pipelines требуют явного Prepare/Start/confirmation для повторного UI запуска. Только один execution harness одновременно. Ctrl+C выполняет адресный cleanup; lifecycle и точный реестр — RUNBOOK/RESOURCES.

Только trusted loopback и явный Target grant. Protected127.0.0.1:5432 не используется. PostgreSQL и новые relationalTargets имеют отдельную nativeTX, ClickHouse — batchACK безrollback, S3 — conditionalobject/manifestpublication. Неопределённый commit — IN_DOUBT без автоматической перезаписи. Доказаны конкретные версии/движки/типы; неизвестные и lossy операции отклоняются. IBM Db2 исключён из действующей roadmap. Пользовательская UI-приёмка не приписывается владельцу.

---

## История v0.5

# DataFlow Manager — ETL Execution Engine v0.5

DataOps Console для PostgreSQL: подключения, сохранённые метаданные, визуальный ETL Designer и фактическое исполнение сохранённых версий pipeline. Ветка `develop/v0.5`, кандидат `0.5.0.dev0`. Поддержаны все13компонентов в ограниченном проверенном профиле: PostgreSQL pushdown и isolated DuckDB2.0.1 для cross-source, пакетный Append/Upsert, явные разрешения Target, отмена, durable history и recovery при неопределённом commit.

Execution выключен по умолчанию. Создание/валидация/сохранение pipeline не запускают ETL. Для записи нужны отдельный grant конкретного назначения и подтверждение Start. Приложение работает только в доверенном локальном профиле; публичное развёртывание не поддерживается. Защищённая БД127.0.0.1:5432 не используется для миграций/испытаний/preview.

[Установка и запуск](docs/v0.5/RUNBOOK.md) · [архитектура/runtime profile](docs/v0.5/SPECIFICATION.md) · [API](docs/v0.5/API.md) · [испытания](tests/v05/REPORT.md) · [28AC](tests/v05/ACCEPTANCE.md) · [screenshots](tests/v05/index.html) · [security/review](docs/v0.5/REVIEW.md).

Из корня репозитория, Python3.12/uv и Node24:

```bash
uv --cache-dir .uv-cache sync --frozen
npm ci --prefix frontend --cache .npm-cache
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache run python tests/v05/live.py --preview
```

Последняя команда использует только зарегистрированные собственные синтетические PG14/18 ресурсы, выводит динамический loopback URL и не пишет в Target без явных действий владельца. Подробный walkthrough, проверка фактических `(x,16,4),(y,12,2)` и Ctrl+C cleanup — в runbook. Production single-origin запуск с отдельно подготовленной разрешённой serviceDB/migration0005/Fernet/allowlist/CA:

```bash
export DATAFLOW_EXECUTION_ENABLED=true
export DATAFLOW_EXECUTION_ROOT="$PWD/.execution"
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Регрессия: backend881passed, frontend61passed, legacy real integration22passed; установленный wheel прошёл2BrowserE2E с реальными PostgreSQL и сверкой Target values. Scope/доказательства/известные ограничения перечислены в отчёте. **Финальный tagv0.5.0, push и публикация не выполняются до пользовательской оценки нового Execution UI.** Релизыv0.1.0–v0.4.0 сохранены. Ниже — история прежних версий; их ограничения относятся к указанным версиям.

---

# ETL Pipeline Designer v0.4 — история

Ветка `develop/v0.4`, релиз `0.4.0`. Конструктор декларативных ETL DAG по сохранённым метаданным:13 компонентов, Expression Builder, Mapping, серверная валидация, неизменяемые версии, логический план и SELECT-only SQL Preview. Исполнение ETL и SQL отсутствует. v0.1.0, v0.2.0 и v0.3.0 сохранены локальными tags; Владелец разрешил release commit/tag `v0.4.0` и push в GitHub.

Установка, single-origin запуск, изолированный preview и проверки — [runbook v0.4](docs/v0.4/RUNBOOK.md). Контракты — [спецификация](docs/v0.4/SPECIFICATION.md), фактическая приёмка — [матрица22AC](tests/v04/ACCEPTANCE.md), текущий checkpoint — [PROJECT_HANDOFF.md](PROJECT_HANDOFF.md). Preview: `uv --cache-dir .uv-cache run python tests/v04/live.py --preview`. Защищённая БД5432 не мигрируется.

## История v0.3

Локальная DataOps Console для PostgreSQL-источников и сохранённых метаданных. В рабочей v0.3 добавлены явный read-only сбор каталогов, неизменяемые снимки, Explorer/Inspector, FK-переходы, сравнение версий и объектов разных источников, поиск и JSON/CSV/Markdown export. Нет пользовательских записей, произвольного SQL, изменений структуры источника, ETL, monitoring или публичного deploy.

Принятые локальные релизы сохранены: v0.1.0 /3da93cf и v0.2.0 /3b5dd46 (DataOps Console с принятым владельцем масштабированием). Работа идёт в develop/v0.3, версия0.3.0.dev0 /frontend0.3.0-dev.0. **Новый release tag не создаётся до оценки UI владельцем. Push/публикация не выполняются.**

После подготовки разрешённой выделенной служебной PG18.6, миграции0003, Fernet/CA/allowlist по [runbook v0.3](docs/v0.3/RUNBOOK.md):

```bash
uv --cache-dir .uv-cache sync --locked
npm ci --prefix frontend
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Открыть http://127.0.0.1:8000/metadata. FastAPI раздаёт frontend и API с одного origin, Node нужен только для build/dev. Настройки тем/scale90–150%/трёх плотностей и панелей сохранены. `/health` только liveness.

Защищённая БД127.0.0.1:5432 в этом цикле не мигрировалась. Для оценки интерфейса без её изменения: `uv --cache-dir .uv-cache run python tests/v03/live.py --preview`. Команда использует только зарегистрированные изолированные ресурсы, выводит динамический loopback URL и очищает собственные fixtures после Ctrl+C; подробности в runbook.

[Спецификация/архитектура/модель/UX/backlog](docs/v0.3/SPECIFICATION.md) · [API](docs/v0.3/API.md) · [проверки](tests/v03/REPORT.md) · [матрица20AC](tests/v03/ACCEPTANCE.md) · [галерея](tests/v03/index.html) · [checkpoint](PROJECT_HANDOFF.md).

Прежние evidence сохранены: [v0.2](tests/v02/REPORT.md), [масштабирование](tests/ui_scaling/REPORT.md), [v0.1](tests/release_acceptance/REPORT.md). Устаревшие статусы в исторических checkpoints не меняют текущий итог.

## История принятой v0.1.0


**DataFlow Manager v0.1.0 — RELEASED LOCALLY.** Локальный release commit и аннотированный tag `v0.1.0` фиксируют принятый снимок. Push и публикация не выполнялись.
Учебный локальный сервис конфигураций PostgreSQL-источников для ETL. В v0.1 доступны CRUD источников и явная проверка сохранённого подключения; исполнение ETL и веб-интерфейс в эту версию не входят.

**v0.1 принята 02.12.2026 в проверенном локальном профиле.** Матрица 30/30 AC, результаты тестов и ограничения — в [отчёте приёмки](tests/release_acceptance/REPORT.md); актуальная контрольная точка — [PROJECT_HANDOFF.md](PROJECT_HANDOFF.md). Сервис предназначен для доверенного локального окружения: API не реализует аутентификацию и не должен публиковаться во внешнюю сеть без отдельного проектирования защиты.

Для локального запуска требуются Python 3.12, uv, подготовленная служебная PostgreSQL и настройки. Порядок подготовки БД, миграций, ключа, политики сети, CA, запуска и резервного копирования — в [эксплуатационной инструкции](docs/RELEASE-RUNBOOK.md).

Установка зависимостей: `uv sync --locked`. Состав версии и команды локальной фиксации — [RELEASE_NOTES.md](RELEASE_NOTES.md), изменения — [CHANGELOG.md](CHANGELOG.md).

После настройки из корня репозитория:

```bash
uv run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

`GET /health` возвращает HTTP 200, `{"status":"ok"}` и `application/json` без обращения к БД. Этот endpoint не подтверждает готовность БД, ключа или проверки подключения.

API: `POST` и `GET /api/v1/sources`, `GET`, `PATCH` и `DELETE /api/v1/sources/{id}`, `POST /api/v1/sources/{id}/check`. Check использует только сохранённые параметры; пароль не возвращается в ответах.

Обычный запуск тестов:

```bash
uv run pytest
```

Проверки с реальной служебной PostgreSQL требуют отдельно идентифицированного стенда и явного integration gate. Пропущенные opt-in тесты не считаются пройденными; результаты последних реальных проверок и их ограничения сохранены в checkpoint.
