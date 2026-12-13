# StarRocks Compatibility Profile v1

Реально испытан **4.0.18-bebaa45**, PyMySQL1.2.0, linux/amd64, macOS Intel client. Registry принимает только эту точную версию, не похожий prefix. Официальный allin1-ubuntu image pinned digest записан в tests/v053/starrocks-reference.json. Apache2; образы не включены в distribution проекта.

## Transport / threat model

SQL: native FE TLS, pinned предварительно проверенный адрес, исходное имя сертификата, CA/CERT_REQUIRED, TLS≥1.2; plaintext downgrade отклоняется до credentials. HTTP load: отдельный явно разрешённый HTTPS endpoint с собственной проверкой DNS/IP/CA/hostname. Никаких ambient proxy, automatic redirect/retry, непроверенного FE→BE/CN discovery. Native HTTP8040 не публикуется на host.

Испытанный профиль использует TLS gateway, размещённый в **том же изолированном контейнере**, с фиксированными upstream127.0.0.1 FE8030/BE8040. Gateway — явная доверенная часть стенда; это не утверждение о native HTTPS на8040. Только whitelist health/load/status routes, bounded8MiB request/64KiB response/2 slots, no access logging, no automatic redirects. Credentials передаются только проверенному TLS endpoint. Произвольный внешний FE с динамическими redirects не поддерживается. Открытые host ports только loopback; защищённый PG5432 не используется.

Security proof: readiness6 настоящих TLS/hostname checks; gateway12 tests; native wrongpassword/ordinary-role DDL denial; resource audit loopback/args/env/log secrets. Shared DNS mixed-address/rebinding/IPv4-mapped checks сохраняются из MySQL pinned transport. Наличие HTTP200 не означает успешную публикацию.

## Metadata / Dataset

Source→default_catalog→database→table/view→columns. Другие catalogs не заявлены. Native SHOW CREATE, columns, table model, partition/distribution/buckets/storage сохраняются отдельно. information_schema ENGINE=StarRocks нормализуется в OLAP только при подтверждённом ENGINE=OLAP в DDL. Native сортировочные/aggregate keys не превращаются в реляционные unique constraints.

Все четыре native модели испытаны. **DUP_KEYS**: Append; **PRIMARY_KEYS**: full-row Upsert с nonnullable integral≤64 composite key. UNIQUE_KEYS/AGG_KEYS и несовместимые режимы отклоняются. Partial updates не реализованы. Нет DDL, auto-create Targets, DELETE/TRUNCATE, изменения partition/distribution. Dataset version/digest повторно проверяется до загрузки.

## Values / SQL

Native integers/Decimal/Unicode/NULL/date/DATETIME microseconds проверены независимо по значениям назначения. Общий ETL runtime decimal≤38/signed≤64; metadata сохраняет LARGEINT128/Decimal256/complex descriptors, не обещая исполнение. BITMAP/HLL/MAP/специализированные типы — unsupported. DATETIME — native spelling с precision6; не DATETIME(6) DDL.

Stream Load v1: UTF8 tab-separated CSV, LF rows, RFC4180 doubled quotes, `enclose="`, **без escape header**. NULL — unquoted `\N`, пустая строка отдельно. Целая строка `\N` и control characters явно отвергаются до HTTP: реальный parser иначе скрытно превращает marker в NULL. Остальные кавычки/embedded backslash/Unicode проверены. Native bounded read использует LENGTH как byte-count (LENGTH('中')=3, CHAR_LENGTH=1 реально проверено). SQL Preview — quoted projection; недоказанные Filter/Join/Aggregate/etc используют существующий local runtime, а не MySQL SQL по предположению.

## Publication / recovery

Каждый bounded batch≤10000 rows/8MiB получает UUID load label, не более250 loads/run. В worker history label и SUBMITTED/UNKNOWN сохраняются **до** PUT с durable checkpoint ACK. Success принимается только с проверенными native status/total/loaded/filter counts и совпадающим label, если сервер его вернул. Строгий профиль `strict_mode=true,max_filter_ratio=0`.

Publish Timeout не вызывает повторную отправку. Status query может подтвердить visibility; счётчики не подменяются успешными, если успешный отчёт не получен. Потеря ответа после реальной публикации — IN_DOUBT; ранее подтверждённые пакеты сохраняют partial effects. Отмена между пакетами сохраняет уже опубликованные эффекты. Label не даёт обещания exactly-once; нет rollback общего запуска и распределённой атомарности. Native query cancellation KILL QUERY испытана отдельно; отмена запроса не считается rollback публикации.

History содержит только closed label/TxnId/counters/status, без Message/ErrorURL/пользовательских записей. Cleanup удаляет только идентифицированные fixture objects; production writer не удаляет таблицы. Session query_timeout30s/exec_mem_limit256MiB/parallel_fragment1 относятся к собственным соединениям и не обещают абсолютного контроля remote cluster.

## Evidence

tests/v053/starrocks-results.json:16 native checks,10005 rows/6 batches, exact independent digest; benchmark около1.1s, фактическая память сервера около1.144GiB, client peak45.7MB. Эти числа относятся только к synthetic проверенному профилю. starrocks-cross-results.json:2 обязательных межплатформенных потока и full-row Upsert, независимые native SELECT. browser-results.json: installed profile StarRocks,3/3 tests PASS; screenshots обеих тем100/125/150+Retina. Общая40AC acceptance и пользовательская оценка отдельно.

Primary references: [native SQL TLS](https://docs.starrocks.io/docs/administration/user_privs/ssl_authentication/), [Stream Load statuses/CSV semantics](https://docs.starrocks.io/docs/sql-reference/sql-statements/loading_unloading/STREAM_LOAD/), [DATETIME semantics](https://docs.starrocks.io/docs/sql-reference/data-types/date-types/DATETIME/). Подтверждённое поведение определяют реальные local evidence, не только документация.
