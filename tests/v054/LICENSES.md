# Реестр установленных зависимостей и тестовых серверов v0.5.4

Срез 13 декабря 2026, macOS Intel, Python 3.12. Источники — локальная установка wheel со всеми extras в `.release_install_verify/v054env`, frontend/package-lock.json, OCI labels локальных образов и вывод версии MinIO. Проверены декларации пакетов. Полный состав вложенных библиотек, условия сторонних компонентов ОС и права на внешнюю поставку здесь не подтверждаются.

## Python

Метаданные importlib.metadata, по порядку полей License-Expression, License и классификатор. Техническая установка драйвера Teradata сохраняет NOT VERIFIED и блокировку. Драйверы и серверы не копируются в дистрибутив.

| Пакет | Версия | Декларация |
|---|---|---|
| alembic | 1.20.1 | MIT |
| annotated-doc | 0.0.5 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.15.1 | MIT |
| backports.zstd | 1.8.1 | PSF-2.0 |
| bcrypt | 4.3.0 | Apache-2.0 |
| boto3 | 1.44.19 | Apache-2.0 |
| botocore | 1.44.19 | Apache-2.0 |
| certifi | 2026.7.22 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.0 | BSD-3-Clause |
| clickhouse-connect | 1.14.0 | Apache-2.0 |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause |
| dataflow-manager | 0.5.4.dev0 | Не задана |
| defusedxml | 0.7.1 | PSFL |
| duckdb | 2.0.1 | MIT License |
| et_xmlfile | 2.0.0 | MIT |
| fastapi | 0.143.0 | MIT |
| fastavro | 1.14.0 | MIT |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| h11 | 0.16.0 | MIT |
| idna | 3.20 | BSD-3-Clause |
| invoke | 3.0.3 | BSD-2-Clause |
| jmespath | 1.1.0 | MIT |
| lz4 | 4.4.5 | BSD License |
| Mako | 1.4.3 | MIT |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| openpyxl | 3.1.5 | MIT |
| opentelemetry-api | 1.45.1 | Apache-2.0 |
| oracledb | 26.2.0 | UPL-1.0 OR Apache-2.0 |
| paramiko | 5.1.0 | LGPL-2.1 |
| psycopg | 3.3.8 | LGPL-3.0-only |
| psycopg-binary | 3.3.8 | LGPL-3.0-only |
| pyarrow | 26.0.1 | Apache-2.0 |
| pycparser | 3.12 | BSD-3-Clause |
| pycryptodome | 4.7.0 | BSD-2-Clause AND Unlicense AND MIT |
| pydantic | 2.14.1 | MIT |
| pydantic_core | 2.50.1 | MIT |
| PyMySQL | 1.2.0 | MIT |
| PyNaCl | 1.6.2 | Apache-2.0 |
| pyOpenSSL | 26.5.1 | Apache-2.0 |
| python-dateutil | 2.9.0.post0 | Dual License |
| python-tds | 1.17.1 | MIT |
| s3transfer | 0.19.3 | Apache License 2.0 |
| six | 1.17.0 | MIT |
| SQLAlchemy | 2.0.57 | MIT |
| starlette | 1.7.0 | BSD-3-Clause |
| teradatasql | 20.0.0.76 | Teradata License Agreement |
| typing-inspection | 0.4.4 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| urllib3 | 2.8.0 | MIT |
| uvicorn | 0.54.0 | BSD-3-Clause |
| vertica-python | 1.4.0 | Apache License 2.0 |

## Frontend

В [lock-файле](../../frontend/package-lock.json) 31 непустой путь пакета без признака dev. MIT — 21, ISC — 9, BSD-3-Clause — 1. Здесь подсчитаны записи зависимостей, включая транзитивные.

## Стенды

Проверялась только метка org.opencontainers.image.licenses у конкретных локальных образов. Прочерк означает отсутствие подтверждения через эту метку. Стендовые образы и исполняемый файл MinIO остаются вне пакета. Все прогоны локальные, синтетические, без покупки подписок. Полнота сведений о лицензиях образов ограничена.

| Стенд | Локальная декларация | Основание |
|---|---|---|
| MinIO | GNU AGPLv3 | Вывод --version проверенного [бинарного файла](minio-results.json) |
| Hadoop HDFS | — | [apache/hadoop](remote-hdfs.json), NameNode и DataNode |
| OpenSSH SFTP | — | [atmoz/sftp](remote-sftp.json), internal-sftp |
| PostgreSQL | — | [postgres:18.6-bookworm](postgres.py) |
| MySQL | — | [mysql:8.4](sql-storage-results.json) |
| MariaDB | GPL-2.0 | [mariadb:11.4](sql-storage-results.json) |
| ClickHouse | — | [clickhouse/clickhouse-server:25.8](sql-storage-results.json) |
| SQL Server 2022 Developer | — | Только тестирование с [ранее проверенным образом](mssql-storage-results.json), [условия профиля](../../docs/v0.5.2/SQL_SERVER.md) |
| Oracle Free | — | [container-registry.oracle.com/database/free](oracle-reference.json) |
| Greenplum | — | [woblerr/greenplum](gp-reference.json) |
| Vertica | — | [opentext/vertica-k8s](vertica-reference.json) |
| StarRocks | — | [starrocks/allin1-ubuntu](star-reference.json) |
