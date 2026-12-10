# MySQL — проверенный профиль v0.5.2

Проверены MySQL Community **8.4.13**, Linux amd64, Python 3.12/macOS Intel и **PyMySQL[rsa] 1.2.0**. Обязательный write engine — **InnoDB**. Реальная authentication — caching_sha2_password; TLS session — TLSv1.3. Другие версии/engines/authentication plugins не считаются испытанными только из-за наличия драйвера.

Установка: `uv sync --frozen --extra mysql`; системный MySQL client не требуется. Общие команды: [INSTALLATION](INSTALLATION.md), [RUNBOOK](RUNBOOK.md). [Resource reference](../../tests/v052/mysql-stand-reference.json) содержит отдельный MySQL image digest, версию и loopback port. Стенд ограничен 1 GiB RAM/1 CPU и содержит исключительно синтетические данные.

## Подключение и metadata

Параметры: host/port/database, username/password, TLS CA; driver options и connection strings не принимаются. Socket открывается по policy-approved numeric IP, исходное имя сохраняется для TLS hostname verification. SSLContext требует CERT_REQUIRED, check_hostname и TLS ≥1.2. Проверяются initial server SSL capability и поддержанный authentication plugin. Reconnect/failover/proxy/local_infile/defaults files не разрешены. Процесс не использует cloud credentials, а системный CA store и DNS не изменяются.

Иерархия: Source → Database → Table/View → Columns. Discovery ограничен выбранной database и поддерживает name prefix/cursor; information_schema metadata сохраняет native type/parameters, PK/FK/unique/index/check, defaults, AUTO_INCREMENT, generated columns, comments, charset/collation, engine и доступные view definitions. Generated expressions отличаются от обычного default expression. Недоступные свойства обозначаются явно. Snapshot просмотр/экспорт/сравнение работают offline.

Реальный application account имеет только SELECT/INSERT/UPDATE/SHOW VIEW в synthetic database; обычные операции не требуют администратора. Metadata privileges, capability preflight и явное разрешение Target проверяются отдельно от прав драйвера.

## Исполнение и transaction strategy

Поддержаны ограниченные batch read, projection pushdown, native projection SQL Preview, Append и Upsert. Filter/Join/Aggregate pushdown не объявлены доказанными; совместимые операции выполняет локальный runtime. Пишутся только InnoDB base tables, после Target grant и run confirmation. Автоматический DDL и изменение constraints отсутствуют.

Запись использует отдельную транзакцию SERIALIZABLE; SELECT выбранных полей LIMIT 0 удерживает metadata lock, затем структура перепроверяется. Upsert использует INSERT ON DUPLICATE KEY UPDATE только при единственном полном unique index с nonnullable integer key, в том числе составным. Несколько unique constraints, prefix/functional indexes, nullable/collation-sensitive keys отклоняются. Native ODKU не приравнивается к PostgreSQL ON CONFLICT: affected rows могут быть 1 при insert, 2 при update и 0 без изменения. Обновлять conflict key нельзя; дубликаты ключа между batches отклоняются.

Native affected rows подтверждаются только после commit ACK. Потеря ответа commit оставляет IN_DOUBT: автоматический retry и утверждение rollback запрещены. Cancellation прерывает только известный собственный connection id через второй закреплённый TLS socket с тем же непривилегированным account; затем требуется подтверждённый rollback. Конкурентный Upsert и настоящий deadlock проверены без автоматического повторения DML.

## Типы и ограничения

[Native Type Matrix](NATIVE_TYPES.md) содержит signed/unsigned integers, Decimal, Unicode, binary, dates и native properties. UInt64 не сужается до signed64; MEDIUMINT дополнительно проверяет 24-bit native range. DECIMAL использует Decimal с отказом при rounding/overflow. TIMESTAMP нормализован к UTC, DATETIME остаётся naive; precision ≤6. Session sql_mode строгий, charset utf8mb4, timezone UTC. Zero dates отклоняются. TIME является duration и в этом профиле не выдается за canonical time-of-day. BIT(n) — bytes точной ширины; YEAR проверяет native range; SET/spatial и непроверенные vendor types unsupported. JSON native mapping не означает поддержку JSON expression в локальном runtime. CHAR не должен скрыто терять trailing spaces.

До 128 полей, 10000 rows/batch, 16 MiB materialized write batch, 1 MiB/cell; duplicate-key set ограничен 100000 ключами. Runtime может накладывать более строгие ограничения и отклонять canonical type, который adapter умеет читать напрямую.

## Evidence и лицензии

[Независимые MySQL/MariaDB native results](../../tests/v052/mysql-live-results.json) содержат отдельный MySQL профиль: реальные TLS/auth/network failures, exact UInt64/Decimal/Unicode/NULL/binary/temporal values, quoted identifiers, Append/composite Upsert, non-InnoDB/multiple-unique refusal, constraint rollback, cancellation, schema drift, deadlock и потеря commit ACK. Cleanup удаляет только UUID fixtures. Общие ETL и Browser evidence учитываются отдельно.

Драйвер — [MIT, PyMySQL 1.2.0](https://raw.githubusercontent.com/PyMySQL/PyMySQL/v1.2.0/LICENSE). Community Server предоставляется по [GPL](https://www.mysql.com/products/community/); условия составных компонентов официального image перечислены в [MySQL image documentation](https://github.com/docker-library/docs/blob/master/mysql/README.md). Образ используется локально и не включается в Git/wheel/sdist. Полный dependency inventory — [INSTALLATION](INSTALLATION.md).
