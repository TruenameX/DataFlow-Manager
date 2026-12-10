# MariaDB — проверенный профиль v0.5.2

Проверены MariaDB Community **11.4.14-MariaDB-ubu2404**, Linux amd64, Python 3.12/macOS Intel и **PyMySQL[rsa] 1.2.0**. Connector id `mariadb`, descriptor, version gate, capabilities и integration results отделены от MySQL. Общий wire-protocol implementation не означает взаимозаменяемость серверов. Обязательный write engine — **InnoDB**; фактически проверены mysql_native_password и TLSv1.3.

Установка: `uv sync --frozen --extra mariadb`. Выбран PyMySQL для переиспользования проверенного закреплённого socket transport; MariaDB Connector/C и Connector/Python не требуются. [INSTALLATION](INSTALLATION.md) описывает lock/extras, [RUNBOOK](RUNBOOK.md) — приложение и управляемые profiles. [Resource reference](../../tests/v052/mysql-stand-reference.json) отдельно фиксирует MariaDB image digest, версию, loopback port и собственный контейнер. Другие server versions, auth plugins и engines не подтверждены.

## Подключение и metadata

Host/port/database и отдельные credentials проходят валидацию; произвольные driver options/connection strings отсутствуют. Socket соединяется с однократно разрешённым policy-approved IP, а TLS сверяет исходное имя и доверенную CA. Обязательны TLS ≥1.2, CERT_REQUIRED и hostname verification. Initial server SSL capability/auth plugin проверяются до обычной работы. Reconnect, redirects/failover, proxy, defaults files и local_infile запрещены. Эти свойства проверены отдельным MariaDB подключением, а не перенесены из результатов MySQL.

Иерархия: Source → Database → Table/View → Columns. Information_schema discovery/metadata учитывают MariaDB native version/catalog отличия: type parameters, PK/FK/unique/index/check, defaults, generated columns, AUTO_INCREMENT, engine, charset/collation/comments и доступные view definitions. Scope ограничен выбранной database; name prefix и cursor обеспечивают ленивую загрузку. App user имеет SELECT/INSERT/UPDATE/SHOW VIEW в synthetic database и не требует DBA. Сохранённые snapshots, native Object Inspector и comparison доступны offline.

## Чтение и запись

Поддержаны batch read, projection pushdown, native projection SQL Preview, Append и ограниченный Upsert. Filter/Join/Aggregate pushdown не подтверждены; применяются только совместимые локальные операции. Target — InnoDB base table с явным grant и подтверждением запуска; неподдержанные нетранзакционные таблицы не маскируются как atomic load.

Write transaction имеет SERIALIZABLE и metadata lock через SELECT projection LIMIT 0 с повторной проверкой структуры. Upsert использует native INSERT ON DUPLICATE KEY UPDATE только при единственном полном unique index с nonnullable integer key. Составной ключ поддержан; несколько unique constraints, nullable/string/prefix/functional conflict keys и изменение ключа запрещены. Дубликаты input keys между batches отклоняются. Affected rows имеют native семантику 1/2/0 и не выдаются за количество различных входных строк.

Commit ACK подтверждает эффекты только данного Target. Неопределённый ответ commit сохраняет IN_DOUBT без автоматической перезаписи или ложного rollback. Cancellation использует только собственный connection id и отдельное pinned TLS подключение того же app account, затем требует actual rollback ACK. Нет distributed atomicity/exactly-once; DDL/DELETE/TRUNCATE/отключение constraints не выполняются адаптером.

## Типы, различия и границы

Подробная [Native Type Matrix](NATIVE_TYPES.md) определяет signed/unsigned integers, MEDIUMINT native24, exact Decimal, utf8mb4, nullable/binary/date/temporal правила. UInt64 overflow, decimal narrowing, zero dates и precision truncation отклоняются. Session timezone UTC, strict sql_mode; TIMESTAMP — UTC instant, DATETIME — naive. BIT(n) имеет точную byte width, TIME-duration не приравнивается к time-of-day. Native SET/spatial/UUID/INET и непроверенные extensions явно unsupported.

MariaDB JSON обнаруживается как native LONGTEXT с JSON_VALID constraint, а не автоматически как MySQL binary JSON; такое [различие определено MariaDB](https://mariadb.com/docs/server/reference/data-types/string-data-types/json). Metadata сохраняет native catalog, не выдумывая type equivalence. Sequences, RETURNING и дополнительные authentication/engine profiles не заявлены реализованными без отдельной проверки. Generated columns не заполняются как обычные Target fields.

До 128 полей, 10000 rows/batch, 16 MiB materialized write batch, 1 MiB/cell, 100000 входных Upsert keys. Применяется более узкий действующий локальный ETL runtime; наличие canonical JSON/binary/float mapping не открывает неподдержанные выражения.

## Evidence и лицензии

[Native integration results](../../tests/v052/mysql-live-results.json) содержат самостоятельные MariaDB version/auth/TLS результаты, exact values, discovery/view/FK metadata, Append/composite Upsert, multiple-unique/non-InnoDB refusal, rollback/cancel/drift и потерю commit ACK. Межплатформенные MariaDB↔MySQL и PostgreSQL потоки учитываются общей ETL evidence. MySQL-only deadlock test не объявляется MariaDB-specific PASS.

PyMySQL распространяется по [MIT](https://raw.githubusercontent.com/PyMySQL/PyMySQL/v1.2.0/LICENSE). MariaDB Community Server — [GPLv2](https://mariadb.org/about/); image component notices доступны в [официальной image documentation](https://github.com/docker-library/docs/blob/master/mariadb/README.md). Серверные образы и credentials не включаются в Git/wheel/sdist и не перепубликуются. Общая упаковка и license inventory — [INSTALLATION](INSTALLATION.md).
