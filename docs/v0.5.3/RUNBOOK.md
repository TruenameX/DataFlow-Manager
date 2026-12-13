# Запуск и проверка v0.5.3

Текущий статус и точный release gate — [40AC](../../tests/v053/ACCEPTANCE.md), [checkpoint](../../PROJECT_HANDOFF.md). Установка — [INSTALLATION](INSTALLATION.md). Технические профили: [Greenplum](GREENPLUM.md), [Teradata](TERADATA.md), [Vertica](VERTICA.md), [StarRocks](STARROCKS.md). Не запускать команды миграции против защищённого127.0.0.1:5432.

## Приложение

Используйте собственную служебную PostgreSQL БД и credentials через owner-only files; исходные credentials не передаются в argv/URL. Стандартные настройки DFM_DB_*, DATAFLOW_FERNET_KEY_FILE, DATAFLOW_NETWORK_POLICY, DATAFLOW_SOURCE_CA и opt-in execution profile сохранены из v0.5.2. Новый head Alembic —0009_analytical_connectors, он расширяет allowlist и не переписывает неизменяемые версии. Пример installed migration с синтетического v0.5.2: tests/v053/migration-results.json. Произвольные driver options/DSN/TNS/ODBC strings не принимаются.

```sh
uv run --all-extras python scripts/verify_release.py
uv run --all-extras python tests/v053/install.py
uv run --all-extras pytest --ignore=tests/integration --junitxml=tests/v053/backend.xml -q
npm --prefix frontend test -- --run
uv run --all-extras python tests/v053/legacy_integration.py
```

Существующий `dataflow-manager`/uvicorn запуск сохраняется; production wheel содержит готовую Console, sdist migrations/locks/docs/frontend. `verify_release.py` дважды проверяет assets и соответствие wheel Python/static. Запускайте приложение только loopback. Установленный сервер не делает скрытых ETL при создании источника, импорте или offline metadata.

## Собственные стенды и последовательные профили

Registry references: tests/v053/{greenplum,vertica,starrocks}-reference.json, прежние refs tests/v05/v051/v052. Фактический port перечитывается из registry после каждого restart: Docker может назначить новый random loopback port. Никогда не создавать новый стенд вместо повторного использования без необходимости. Не вызывать bootstrap/setup/create_db для preserved Vertica. Проверять purpose/run label/container identity перед lifecycle-операцией.

StarRocks: `uv run --all-extras python tests/v053/starrocks_stand.py start|stop|status` — lifecycle только собственного persistent контейнера. Greenplum/Vertica тяжёлые профили поднимаются по существующему reference; Greenplum native readiness — greenplum_stand.py (без --create). Для Vertica management NMA/vcluster требуется strict TLS management certificate под own CA с актуальным IP SAN; повторный bootstrap и отключение verify-full не допускаются. Секреты только password-file. Точный resume регистрируется в resources evidence.

Не держать все тяжёлые servers одновременно. PostgreSQL/ClickHouse/MinIO и MySQL/MariaDB tmpfs ресурсы сохраняются; последние не перезапускать без отдельного backup. Собственные Oracle/SQLServer persistent контейнеры можно временно останавливать после сохранения evidence. Protected5432/dataflow_pgdata/TASK004 не входят ни в один профиль.

## Installed Browser / preview

После активации выбранного собственного native сервера:

```sh
uv run --all-extras python tests/v053/browser.py --profile starrocks --installed
uv run --all-extras python tests/v053/browser.py --profile gp --installed
uv run --all-extras python tests/v053/browser.py --profile vertica --installed
uv run --all-extras python tests/v053/browser.py --profile gp --preview --installed
```

Для двух готовых конвейеров одновременно используйте `--profile bridge --preview --installed` при работающих Greenplum и Vertica. Последняя команда удерживает только собственные synthetic fixtures и выводит текущий URL; окончание Ctrl+C выполняет адресный cleanup. Альтернативные preview profiles: vertica/starrocks. Готовый сохранённый PostgreSQL→native Upsert demo запускается **только** явными Prepare/Start/confirmation. Native preflight harness может выполнить отдельные проверочные потоки до публикации URL, но показанный demo Target создаётся отдельно пустым. Термин "profile" выбирает fixtures, не автоматически перезапускает серверы. Одновременно только один EngineHarness/API execution owner. Не использовать исторические URL из старых checkpoints.

Browser создаёт реальное подключение, Check/discovery/snapshot/offline compare/export, запускает сохранённый pipeline и независимо сверяет значения native назначения. Screenshots обеих тем100/125/150+Retina не содержат заполненных credentials. Teradata показывается NOT VERIFIED, create disabled; backend тоже отклоняет создание. Preview не может обещать рабочую Teradata без настоящего разрешённого сервера.

Native/cross suites: greenplum_live.py/greenplum_edges.py/greenplum_pushdown_live.py, vertica_live.py/vertica_edges.py/vertica_resources.py, starrocks_live.py/starrocks_cross.py, cross_platform.py --profile gp|vertica|bridge|oracle|storage|aggregate. Для каждого только собственные attested resources, exact value assertions, output tests/v053. Cleanup никогда не удаляет чужие buckets/prefixes/таблицы; retained preview fixtures перечисляются отдельно.
