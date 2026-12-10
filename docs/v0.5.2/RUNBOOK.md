# Запуск и воспроизведение v0.5.2

Нормативные контракты: [SPECIFICATION](SPECIFICATION.md), [native types](NATIVE_TYPES.md), отдельные [Oracle](ORACLE.md), [SQL Server](SQL_SERVER.md), [MySQL](MYSQL.md), [MariaDB](MARIADB.md). Итоги проверок — [REPORT](../../tests/v052/REPORT.md), единственная fixed35AC — [ACCEPTANCE](../../tests/v052/ACCEPTANCE.md). Это локальный trusted loopback профиль. Финальный tag и публикация ожидают оценки владельца.

## Установка

Python3.12, uv, Node из frontend lock; PostgreSQL служебной БД. Для приложения не нужен Docker, для воспроизведения реальных серверных испытаний — Docker Desktop x86_64. Установка optional drivers описана в [INSTALLATION](INSTALLATION.md). Базовая установка сохраняет PostgreSQL без остальных драйверов.

```sh
uv sync --frozen --extra relational --extra clickhouse --extra s3
npm --prefix frontend ci
uv run python scripts/verify_release.py
uv run python tests/v052/install.py
```

Служебная DB по-прежнему PostgreSQL. Применять Alembic только к своей явно идентифицированной БД и с её file-based конфигурацией. В этой работе 0008 применена исключительно к зарегистрированному isolated PG18 на49676; защищённый5432 не является стендом и не является Target. Migration0008 расширяет checkallowlist connector_id, не меняет сохранённые rows/secrets/snapshots/pipelines/history. Downgrade при наличии новых коннекторов не предлагается как безопасный rollback данных.

Production entrypoint — `uvicorn dataflow_manager.main:app --host 127.0.0.1 --port <local-port>`. DB password, Fernet key и CA задаются через прежние `DFM_DB_PASSWORD_FILE`, `DATAFLOW_FERNET_KEY_FILE`, `DATAFLOW_SOURCE_CA`; network policy — `DATAFLOW_NETWORK_POLICY`. Execution включается `DATAFLOW_EXECUTION_ENABLED=true` и своим `DATAFLOW_EXECUTION_ROOT`. Секреты не помещать в аргументы/URL/репозиторий. Пример полностью подготовленной конфигурации создаёт preview helper; его private files имеют owner-only доступ.

## Preview с синтетикой

```sh
uv run --all-extras python tests/v052/engine_upsert.py --preview --installed --profile all
```

Управляемые наборы `--profile mysql` (MySQL+MariaDB), `--profile oracle`, `--profile mssql` или `all` выбирают подключения и готовые pipelines. Переключение профиля: Ctrl+C текущему harness, дождаться cleanup, затем запустить нужный. Выбор профиля не останавливает серверы и не меняет Docker Desktop settings. Не запускать два execution harness одновременно. Динамический URL/точные PID/UUID — [preview-reference.json](../../tests/v052/preview-reference.json), только если процесс ещё жив и `/health` отвечает. Не использовать исторические URL как доказательство работы.

Подготовлены PostgreSQL→каждый выбранный relational Target Upsert, неизменяемая version2; исходные данные и цели только синтетические. Helper сначала исполняет одну проверку точных значений, после запуска UI новое исполнение требует Prepare → Проверить готовность → Запустить ETL → явное подтверждение. Upsert можно повторять для демонстрации обновления существующих ключей. Доступны saved metadata и история actual transactional_commit. В all также подключены PostgreSQL/ClickHouse/MinIO; семь connector types используют одну Console. Native server password не вводится в чат или CLI.

Ctrl+C завершает только собственный API/harness и его UUID service/PG/native/object fixtures. Базовые зарегистрированные серверы остаются для оценки. ClickHouse/MySQL/MariaDB используют tmpfs: их restart потеряет fixture data; preview helper не делает restart. Нельзя применять blanket prune/drop/kill. Реестр: [RESOURCES](../../tests/v052/RESOURCES.md).

## Воспроизведение проверок

Все команды из repository root. Скрипты читают свои reference→private registry, проверяют identity и не обращаются к5432. Стенды уже созданы; повторять `*_stand.py create` для обычного прогона не нужно. Запуск серверов из готовых registry требует сохранённых private credentials, которые не входят в sdist/evidence.

```sh
uv run --all-extras pytest --ignore=tests/integration --junitxml=tests/v052/backend.xml -q
npm --prefix frontend test -- --run
uv run --all-extras python tests/v052/legacy_integration.py
uv run --all-extras python tests/v052/migration.py
uv run --all-extras python tests/v052/pg_regression.py
uv run --all-extras python tests/v052/legacy_cross.py
uv run --all-extras python tests/v052/mysql_live.py
uv run --all-extras python tests/v052/oracle_live.py
uv run --all-extras python tests/v052/oracle_edges.py
uv run --all-extras python tests/v052/oracle_metadata_extras.py
uv run --all-extras python tests/v052/mssql_live.py
uv run --all-extras python tests/v052/mssql_extended.py
uv run --all-extras python tests/v052/mssql_types_live.py
uv run --all-extras python tests/v052/mssql_metadata_bounds.py
uv run --all-extras python tests/v052/mssql_metadata_extras.py
uv run --all-extras python tests/v052/cross_platform.py
uv run --all-extras python tests/v052/cross_platform.py --oracle
uv run --all-extras python tests/v052/cross_platform.py --storage
uv run --all-extras python tests/v052/cross_platform.py --mssql
uv run --all-extras python tests/v052/engine_upsert.py --browser --installed
uv run --all-extras python tests/v052/gallery.py
uv run --all-extras python tests/v052/resource_audit.py
uv run --all-extras python tests/v052/integrity.py
```

Реальные TCP/TLS/browser/Docker проверки требуют OS sandbox permissions; EPERM при bind до handshake не означает дефект адаптера и не считается PASS. Native failures/raw driver diagnostics остаются в ignored `.private`; публичный результат содержит closed code и synthetic fixture identity. При проверке CSV/JSONL/Parquet регрессии используется прежний contract/live suite, а не новый отдельный файловый runtime.

## Разработка следующего коннектора

Использовать существующие `Connector`, Descriptor, Operation/CapabilityDecision, Dataset/TypeMapper и optional TransactionalDataWriter; не создавать отдельное relational ядро. Config schema strict и versioned; authentication write-only; драйвер только доверенная optional dependency. Native discovery возвращает настоящую hierarchy/kind, immutable snapshots отделяются от текущих подключений. Canonical types сохраняют native parameters; неизвестное/unsupported не превращается в отсутствующее.

SQL compiler принимает прежний Expression AST и quoted identifiers, никаких произвольных SQL/connection strings. Доказывать pushdown отдельно от похожего синтаксиса. DataReader ограничивает bytes/rows до материализации; DataWriter не commit внутри write_batch. Native TX commit получает durable permission, потеря ACK даёт IN_DOUBT без автоматической перезаписи. Обязательны exact destination values, реальные ограниченные права, TLSidentity/pinning, cancellation/rollback/unknown outcome, schema drift, package и Browser. Новый driver может считаться установленным до проверки, но доступный native profile объявляется только после live evidence.
