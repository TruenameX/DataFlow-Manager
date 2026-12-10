# Установка драйверов v0.5.2

Проверенный локальный профиль: Python3.12, macOS Intel, один API worker с bind127.0.0.1. PostgreSQL остаётся служебной БД. Базовая установка сохраняет только PostgreSQL runtime и не требует Oracle Client, unixODBC, Microsoft ODBC Driver, MySQL client или Connector/C.

```bash
uv --cache-dir .uv-cache sync --frozen
```

Отдельные пакеты устанавливаются по тому же uv.lock:

| Extra | Команда | Реальный Python stack |
|---|---|---|
| Oracle | `uv sync --frozen --extra oracle` | oracledb26.2.0 Thin + certifi2026.7.22 |
| Microsoft SQL Server | `uv sync --frozen --extra mssql` | python-tds1.17.1 + pyOpenSSL26.5.1 |
| MySQL | `uv sync --frozen --extra mysql` | PyMySQL[rsa]1.2.0 |
| MariaDB | `uv sync --frozen --extra mariadb` | PyMySQL[rsa]1.2.0; отдельный server/capability profile |
| Все четыре | `uv sync --frozen --extra relational` | Объединение четырёх групп |
| Все семь коннекторов | `uv sync --frozen --all-extras` | Relational + прежние ClickHouse/S3/Arrow extras |

`uv sync` приводит среду к выбранному набору: для нескольких отдельных extras передайте несколько `--extra`. MySQL и MariaDB используют один пакет PyMySQL; наличие одного extra делает драйвер доступным для обоих descriptor. Их серверная идентификация, metadata и испытания остаются независимыми. Наличие драйвера не заменяет capability/preflight/Target grant/run confirmation. При отсутствии драйвера каталог показывает недоступность; выполнить соответствующую операцию нельзя.

Thin Mode не загружает Oracle Instant Client. Для SQL Server выбран python-tds с отдельно проверенным pinned TLS transport, поэтому ODBC/system libraries не устанавливаются. Integrated/Kerberos/Entra authentication и произвольные TNS/ODBC strings не входят в этот профиль. Системные security настройки, CA store, hosts и TLS verification ради установки не изменяются.

Frontend из исходников: `npm ci --prefix frontend`, затем `uv run --all-extras python scripts/build_release.py`. Wheel содержит готовую Console, sdist — lock, migrations и frontend source. Установка wheel с конкретным драйвером возможна через extra проекта, например `pip install 'dataflow_manager-0.5.2.dev0-py3-none-any.whl[mysql]'`; для воспроизводимой приёмки зависимости сначала экспортируются из uv.lock с hashes, затем wheel устанавливается `--no-deps`. Артефакты development не являются финальным tag/release.

Изолированная матрица каждой группы: `uv run --all-extras python tests/v052/optional_install.py`. Скрипт создаёт только `.release_install_verify/v052-{extra}`, делает frozen export/hash-required sync, устанавливает wheel без editable source, проверяет import каждого драйвера, отсутствие остальных optional stacks и Registry driver status. Он не подключается к серверам. Точный результат и SHA wheel — `tests/v052/optional-install-results.json`. `--prepare-only` отмечает только подготовленные зависимости и явно оставляет wheel verification pending.

## Лицензии и комплект поставки

Версии и license declarations проверены по metadata фактически установленного пакета; первичные исходники доступны по ссылкам:

| Компонент | License declaration | Первичный источник |
|---|---|---|
| python-oracledb26.2.0 | UPL-1.0 OR Apache-2.0 | [Oracle LICENSE.txt](https://github.com/oracle/python-oracledb/blob/main/LICENSE.txt) |
| python-tds1.17.1 | MIT | [pytds LICENSE.txt](https://github.com/denisenkom/pytds/blob/master/LICENSE.txt) |
| pyOpenSSL26.5.1 | Apache-2.0 | [pyca LICENSE](https://github.com/pyca/pyopenssl/blob/main/LICENSE) |
| PyMySQL1.2.0 | MIT | [PyMySQL versioned LICENSE](https://github.com/PyMySQL/PyMySQL/blob/v1.2.0/LICENSE) |
| certifi2026.7.22 | MPL-2.0 | [certifi LICENSE](https://github.com/certifi/python-certifi/blob/master/LICENSE) |

Драйверы разрешаются как optional dependencies и не копируются внутрь приложения. Oracle/SQL Server server images, Oracle Client и Microsoft ODBC binaries не включены в Git, wheel или sdist и не перепубликуются. Условия собственных реальных тестовых образов и точные server profiles зафиксированы отдельно в compatibility/resource evidence. MySQL и MariaDB Community images используются локально; [MySQL image license links](https://github.com/docker-library/docs/blob/master/mysql/README.md), [MariaDB image license links](https://github.com/docker-library/docs/blob/master/mariadb/README.md). Эта установка не предоставляет новых прав на распространение серверных компонентов.

Настройка приложения, serviceDB migration, recovery и управляемые preview profiles описываются действующим RUNBOOK v0.5.2. Protected PostgreSQL127.0.0.1:5432 не является установочным default и не используется как test Target.
