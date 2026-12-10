# Microsoft SQL Server — проверенный профиль v0.5.2

Проверены SQL Server 2022 Developer **16.0.4335.5**, Linux amd64, Python 3.12/macOS Intel, **python-tds 1.17.1 + pyOpenSSL 26.5.1**. Выбран pure Python TDS transport с проверенным закреплённым socket; Microsoft ODBC Driver/unixODBC не нужны. Другие версии, Azure routing, Always On failover, Integrated/Kerberos/Entra authentication не проверены и не объявлены поддержанными.

Установка: `uv sync --frozen --extra mssql`; [общая установка](INSTALLATION.md), [запуск и preview](RUNBOOK.md). [Resource reference](../../tests/v052/mssql-reference.json) фиксирует официальный mcr image digest, версию и loopback port. Изолированный Developer fixture имеет 3 GiB RAM/2 CPU; администратор используется только для подготовки собственных объектов.

## Безопасность и metadata

Конфигурация принимает host/port/database/schema_name и password authentication, а не произвольную ODBC string. Доступен только policy-approved pinned endpoint. Передаётся уже открытый socket; изолированные копии функций драйвера запрещают routing, повторное подключение и альтернативные sockets без глобального monkey patch. TLS ≥1.2 требует доверенной CA и точного DNS/IP SAN; TrustServerCertificate и невалидные сертификаты не допускаются. Proxy/failover не входят в профиль.

Иерархия: Source → Database → Schema → Table/View → Columns. Доступные sys.* catalog раскрывают PK/FK/unique/check/index, defaults, identity, computed, comments, triggers, sequences и определения объектов с явной ограниченностью. Для app user подтверждены только SELECT/INSERT/UPDATE/VIEW DEFINITION в синтетической schema; он не sysadmin и не db_owner. Отсутствие видимости не превращается в утверждение об отсутствии native property. Сохранённые snapshots доступны offline.

## Чтение, запись и транзакции

Поддержаны batch read, projection pushdown, соответствующий native SQL Preview, Append и Upsert. Filter/Join/Aggregate pushdown выключены: применяются только совместимые локальные операции. Target — обычная rowstore table, явное разрешение записи и подтверждение запуска. Memory-optimized/temporal/external/columnstore destinations не входят в проверенный write profile; views не являются Target. Identity/computed/rowversion нельзя заполнять как обычные колонки.

Запись использует session SERIALIZABLE и XACT_ABORT ON, сохраняя глобальные настройки сервера. Upsert сначала проверяет существование по validated nonnullable unique key с UPDLOCK/HOLDLOCK, затем UPDATE или INSERT в той же транзакции; MERGE не используется. Ключи ограничены exact numeric/date типами из-за collation/trailing-space семантики строк. Дубликаты входного ключа между batches отклоняются. Deadlock не вызывает автоматический повтор DML. Constraint/cancel требуют реального rollback ACK; неопределённый commit остаётся IN_DOUBT без автоматической перезагрузки. При triggers или неизвестном native rowcount число подтверждённых affected rows может быть неизвестно.

## Типы и ограничения

[Native Type Matrix](NATIVE_TYPES.md) сохраняет native precision/scale/Unicode/timezone свойства. DECIMAL/MONEY — Decimal, TINYINT — UInt8, ROWVERSION — generated binary(8), DATETIMEOFFSET — timezone-aware instant. NVARCHAR проверяется по UTF-16 units. Precision 7 для temporal отклоняется до усечения Python datetime; legacy DATETIME требует точной представимости. Непроверенные VARCHAR codepages не обещают Unicode equivalence. UUID/binary/XML доступны только в пределах конкретного adapter/runtime профиля; canonical mapping не означает поддержку всех локальных выражений.

До 128 проецируемых полей, 10000 rows/request, 8 MiB materialized write batch и 1 MiB/cell. Catalog text ограничен до 64 KiB с признаком неполноты; oversized LOB проверяется SQL-side до передачи полного значения. Все ресурсы закрываются; cleanup затрагивает только идентифицированные собственные fixtures.

## Evidence и лицензии

Реальные результаты: [основные 15 сценариев](../../tests/v052/mssql-results.json), [7 security/cancel/deadlock сценариев](../../tests/v052/mssql-extended-results.json), [native types](../../tests/v052/mssql-types-results.json), [catalog bounds](../../tests/v052/mssql-metadata-bounds-results.json), [sequence limited-user metadata](../../tests/v052/mssql-metadata-extras-results.json). Проверялись точные значения назначения, а не только row counts. Общие Browser и cross-platform evidence имеют отдельную приёмку.

Драйвер [python-tds распространяется по MIT](https://github.com/denisenkom/pytds/blob/master/LICENSE.txt). SQL Server Developer предназначен для [разработки и тестирования, не production](https://learn.microsoft.com/en-us/sql/sql-server/editions-and-components-of-sql-server-2022?view=sql-server-ver17); fixture принимает условия Microsoft для собственного тестового контейнера. Server binaries/images и проприетарные компоненты не включаются в приложение и не перепубликуются. Общий license inventory — [INSTALLATION](INSTALLATION.md).
