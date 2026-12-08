# DataFlow Manager — Universal Data Connector Framework v0.5.1

DataOps Console: PostgreSQL, ClickHouse и S3-compatible Object Storage (проверен MinIO), native metadata и визуальные межплатформенные ETL. C01–C09 технически реализованы на `develop/v0.5.1`, кандидат `0.5.1.dev0`; финальный tag ожидает пользовательской оценки. Baseline v0.5.0 — local842dffb/annotatedtag, предыдущие релизы сохранены.

[Установка/запуск/preview](docs/v0.5.1/RUNBOOK.md) · [архитектура/SDK/types/capabilities/новый коннектор](docs/v0.5.1/SPECIFICATION.md) · [отчёт](tests/v051/REPORT.md) · [30AC](tests/v051/ACCEPTANCE.md) · [48screenshots](tests/v051/index.html) · [review](docs/v0.5.1/REVIEW.md).

Python3.12/uv, Node24. Базовый профиль: `uv --cache-dir .uv-cache sync --frozen`. Для трёх коннекторов добавьте `--all-extras`; затем `npm ci --prefix frontend` и `uv run --all-extras python scripts/build_release.py`. Wheel содержит готовую Console, sdist — migrations/frontend/lock. Проверены отдельные installedwheel с extras и без них.

Preview на зарегистрированных собственных стендах: `uv --cache-dir .uv-cache run --all-extras python tests/v051/cross_platform.py --preview --installed`. Команда сначала выполняет6синтетических проверок, затем выводит loopbackURL и оставляет6готовых pipelines. Для повторного запуска в UI нужны grant конкретного Target и подтверждение Start. Ctrl+C завершает собственный preview/UUID fixtures. Полная инструкция и безопасный lifecycle — RUNBOOK.

Работа только в trustedlocal/loopback; protectedPG127.0.0.1:5432 не используется. PostgreSQL сохраняет perTargetTX/Append/Upsert; ClickHouse — только испытанный MergeTree Append с batchACK без rollback/retry; MinIO — create-only conditional objects и manifest без обещания глобальной транзакции. Execution выключен по умолчанию, метаданные/импорт ничего не исполняют. Ограничения типов/версий/форматов/partialunknown/recovery опубликованы в отчёте. AmazonS3 и другие engines не заявлены испытанными.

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
