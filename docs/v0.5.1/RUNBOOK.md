# Установка, запуск и synthetic preview v0.5.1

Только trusted local профиль: один API worker, bind127.0.0.1, PostgreSQL service DB. Защищённые127.0.0.1:5432/dataflow_pgdata/TASK004 не мигрировать и не использовать ETL Target. Baseline v0.5.0/842dffb и все стабильные tags сохранены; v0.5.1 tag до пользовательской оценки запрещён.

## Установка

Python3.12 и Node24 из frontend lock. Базовый PostgreSQL профиль не требует новых drivers:

```bash
uv --cache-dir .uv-cache sync --frozen
npm ci --prefix frontend
uv --cache-dir .uv-cache run python scripts/build_release.py
```

Отдельные extras: `uv sync --frozen --extra clickhouse` и `--extra s3`; полная локальная конфигурация: `uv --cache-dir .uv-cache sync --frozen --all-extras`. Проверенные direct versions: clickhouse-connect1.14.0, boto3/botocore1.44.19, PyArrow26.0.1. DuckDB2.0.1. Wheel/sdist: `uv build`; воспроизводимая проверка: `uv run --all-extras python scripts/verify_release.py --evidence tests/v051/build.json`.

Служебное подключение/Fernet/CA/network policy устанавливаются прежними owner-only files из [v0.5 RUNBOOK](../v0.5/RUNBOOK.md). Credentials не передавать в args/URL. Миграции0006/0007 только через явно предоставленное и проверенное SQLAlchemy connection; Alembic по-прежнему не выбирает default DB. `tests/v051/upgrade_owned.py` предназначен исключительно для уже зарегистрированного синтетического stand, не для production.

Пример запуска после настройки файлов: `uv run --all-extras uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000`. Execution отдельно opt-in через DATAFLOW_EXECUTION_ENABLED=true; workspace root0700. Новый источник, импорт и просмотр метаданных ничего не исполняют.

## Синтетический preview

Существующие ресурсы описаны в tests/v051/stand-reference.json и tests/v05/{stand-reference,pg14-reference}. Не создавать новый stand на каждом запуске. MinIO — официальный macOS binary, SHA256 сверена с GitHub release; CH — официальный pinned Docker digest. Все credentials и raw diagnostics только в ignored0700 .private.

```bash
uv --cache-dir .uv-cache run --all-extras python tests/v051/cross_platform.py --preview --installed
```

Команда сначала фактически проверяет шесть синтетических потоков и destination values, затем выводит PREVIEW_URL и DEMO_PIPELINES. Создаются собственные UUID Source/Target DB/roles и service configurations. После открытия доступны все три коннектора, сохранённые снимки и шесть готовых demo pipelines. Все данные синтетические. Повторный запуск требует отдельного Prepare и подтверждения Start; S3 создаёт новый run prefix. В Console Коннекторы можно явно Check/Discover/Collect; snapshots открываются offline.

Ctrl+C завершает только собственный API/harness и очищает UUID fixtures. Не делать массовый kill/drop. Базовые PG/CH/MinIO ресурсы retained для пользовательской оценки. Не запускать одновременно другие execution harness — единственный owner. Preview не считается пользовательской приёмкой автоматически.

## Гарантии и recovery

PG: прежний commit/rollback contract. CH: Append только MergeTree25.8.33.6, synchronous batch acknowledgement; нет upsert/rollback/exactly-once/auto retry. S3: create-only, unique run prefix, conditional PutObject и CompleteMultipartUpload проверяются раздельно на собственном canary. Manifest — engine publication boundary; чужие list-clients могут видеть объекты раньше.

После неизвестного эффекта не повторять run. Pending multipart IDs хранятся durable до Parts. `/api/v1/execution/runs/{id}/object-cleanup` требует exact run_confirmation и confirm_abort_owned_uploads; только после confirmed local reap. Для неизвестного Create response нужен confirm_remote_requests_settled после внешней сверки — zero listing сам по себе не доказывает завершение удалённого запроса. Cleanup abort касается только journal keys в уникальном prefix данного run/node, не объектов пользователя. Затем `/resolve` принимает native ACKNOWLEDGED/PUBLISHED/NO_EFFECT/PARTIAL_EFFECTS с operator provenance; известные outcomes нельзя переписать. Счётчики остаются наблюдениями engine, ручная сверка не создаёт вымышленные точные counts.

## Поддерживаемый профиль

CH metadata сохраняет native Nullable/LowCardinality/UInt/Decimal/DateTime64/FixedString/Array/Tuple. Native batch types проверены отдельно; cross-source expression runtime остаётся bounded scalar profile v05: int/Decimal≤38digits/12scale, ASCII local strings, date/timestamp≤6, NULL. String batch values — rawbytes; явный UTF8 decode в textual local projection. DateTime64>6 Python read отклоняется. Array/struct/UUID/JSON/binary/float могут иметь универсальный descriptor/Parquet metadata, но не получают неподтверждённого обещания всех local expressions.

S3: UTF8 CSV (comma/header/RFC4180 quoting, unquoted \\N NULL, quoted \\N string), JSONL ISO8601 temporal и exact decimal/large integer strings, Parquet structural footer. JSONL/CSV ns precision отклоняется; Parquet сохраняет native Arrow unit/timezone. CSV/JSONL explicit schema либо отдельное подтверждение sampling до64KiB; sample только в памяти, rows не сохраняются, inferred schema может не описывать весь набор. File sets читаются по выбранному published manifest; все parts bounded и ETag/version checked. Нет arbitrary prefix scan пользовательских records.

MinIO path/virtual addressing проверены; virtual test использует controlled local DNS и реальный TLS/server. В пользовательском профиле нужны разрешённый effective bucket.host DNS и соответствующий сертификат. Amazon S3 и иные реализации отдельно не испытаны.
