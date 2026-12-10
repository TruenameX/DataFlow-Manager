# MySQL и MariaDB — фактический профиль R04/R05

10.12.2026. Реальные независимые серверы: **MySQL 8.4.13** и **MariaDB 11.4.14-MariaDB-ubu2404**, linux/amd64, Docker Desktop на Intel. Драйвер **PyMySQL 1.2.0**, pure Python; отдельные extras mysql/mariadb и relational pack формирует основной модуль проекта. Системный MySQL client или Connector/C не требуется. Эти результаты не распространяются автоматически на другие серии/плагины/engines.

## Transport и authentication

Выбрана одна allowlisted host/port/database конфигурация. PyMySQL получает заранее открытый socket к числовому policy-pinned IP через `Connection(...,defer_connect=True).connect(sock=...)`, а исходный hostname остаётся в TLS SNI и hostname verification. SSLContext требует CERT_REQUIRED/check_hostname/minimum TLS1.2; plaintext fallback отсутствует. Production не патчит socket/DNS globally. В реальном тесте logical DNS имя разрешилось один раз; неверное имя сертификата отвергнуто. Ни TNS/ODBC strings, ни proxy/failover/default config files/LOCAL INFILE/auto reconnect не принимаются.

PyMySQL поддерживает такой socket entry point и использует configured host при TLS wrapping: [версионированный исходник 1.2.0](https://raw.githubusercontent.com/PyMySQL/PyMySQL/v1.2.0/pymysql/connections.py). Разрешён фиксированный password plugin allowlist mysql_native_password/caching_sha2_password/sha256_password; другие authentication switch запросы отклоняются до отправки ответа. Фактически MySQL испытан с caching_sha2_password, MariaDB — с mysql_native_password. Это не обещание integrated/ed25519/plugin-extensibility через JSON. [MySQL authentication profile](https://dev.mysql.com/doc/refman/8.4/en/caching-sha2-pluggable-authentication.html).

Обычный app user имеет только SELECT/INSERT/UPDATE/SHOW VIEW на synthetic.*; readonly user отдельно. fixture_admin нужен только тестовому коду для CREATE/ALTER/DROP собственных UUID fixtures и не используется как Source/Target credential. Root password передан entrypoint через `_FILE` mount; пароль не входит в process arguments/URL/public registry. Private parent directory0700, auth files0600; TLS/init files доступны container UID через read-only mounts, host parent остаётся0700.

## Transaction / cancellation

Append и Upsert разрешены только на InnoDB base tables. AutocommitFalse; isolation меняется только для отдельной target transaction на SERIALIZABLE. Metadata lock удерживается SELECT projection LIMIT0 до завершения target TX, структура повторно сравнивается. Нет DDL, constraint отключения, глобальных session/server изменений, implicit reconnect или write retry.

Upsert использует native INSERT ON DUPLICATE KEY UPDATE только если каталог подтверждает **ровно один полный уникальный индекс**, все выбранные key columns NOT NULL и integer (составные поддержаны). Prefix/functional/multiple unique indexes, nullable/collation-sensitive keys, изменение key fields и неоднозначные дубликаты входных keys отклоняются. Seen-key set ограничен100000. Конкурентный same-key Upsert и настоящий two-transaction deadlock реально испытаны. Оба вендора описывают опасность неоднозначных нескольких unique indexes: [MySQL ODKU](https://dev.mysql.com/doc/refman/8.4/en/insert-on-duplicate.html), [MariaDB ODKU](https://mariadb.com/docs/server/reference/sql-statements/data-manipulation/inserting-loading-data/insert-on-duplicate-key-update).

`write_batch` возвращает native affected rows (ODKU insert1/update2/unchanged0), не число distinct destination records. Только COMMIT acknowledgement подтверждает эти counts. Утраченный ответ после настоящего COMMIT даёт unknown_write_result; rollback не заявляется, повтор запрещён. Constraints/duplicate input/deadlocks до commit допускают только явно подтверждённый rollback. Cancellation отправляет KILL QUERY только известному owned handshake thread ID через второе pinned TLS соединение того же аккаунта, затем исходная сессия подтверждает rollback. Административные права не нужны: [MySQL KILL](https://dev.mysql.com/doc/refman/8.4/en/kill.html), [MariaDB KILL](https://mariadb.com/docs/server/reference/sql-statements/administrative-sql-statements/kill). Ответ KILL сам по себе не считается подтверждением rollback.

## Native Type Mapping Matrix

| Native | Canonical / read-write rules | Ограничения |
|---|---|---|
| TINYINT/SMALLINT/INT/BIGINT signed/unsigned | INT/UINT8/16/32/64, exact Python integer | TINYINT(1) не считается автоматически BOOLEAN; range validated |
| MEDIUMINT signed/unsigned | canonical32 + native24bit bounds | overflow отклоняется до DML |
| DECIMAL(p,s) | exact Decimal, precision/scale retained | float input/rounding отклоняются; runtime bound отдельно |
| FLOAT/DOUBLE | canonical float32/64, finite | FLOAT32 write требует exact representability, не implicit narrowing |
| CHAR/VARCHAR/TEXT | Unicode string, native length/charset/collation | CHAR trailing-space input отвергнут, чтобы не скрыть trimming |
| BINARY/VARBINARY/BLOB | bytes, native lengths | binary introducer; fixed BINARY input exact length; cell<=1MiB |
| BIT(n) | bytes + bit width in native | bits beyond n отвергнуты |
| DATE | Python date | zero/special dates read отклоняются; write year>=1000 |
| DATETIME(fsp) | naive timestamp, precision0–6 retained | timezone-aware input rejected; no temporal truncation |
| TIMESTAMP(fsp) | UTC-aware timestamp, session UTC | naive input rejected; native bounds checked by strict server |
| TIME | unsupported duration descriptor | negative/>24h не выдаются за time-of-day |
| YEAR | INT16 with year semantics in native | write0 or1901–2155; no two-digit reinterpretation |
| ENUM | Unicode string + original native value declaration | strict server checks members |
| SET/spatial/UUID/INET extensions | unsupported native preserved | no fake canonical equivalence |
| MySQL JSON | canonical JSON + raw native JSON representation | JSON-valid text on native writes; runtime does not implicitly stringify |
| MariaDB JSON alias | catalog LONGTEXT + JSON_VALID constraint retained | origin alias нельзя доказать только по type name; no false MySQL binary JSON equivalence |

MariaDB independently exposes LONGTEXT+check JSON semantics: [MariaDB JSON](https://mariadb.com/docs/server/reference/data-types/string-data-types/json). Metadata preserves original native types, nullable/defaults/AUTO_INCREMENT/generated expressions, engines/collations/comments, PK/unique/index prefix details, composite FK and CHECK constraints; views expose only definitions permitted by rights. Dataset path database→table/view; fake schemas не вводятся. MariaDB sequence/RETURNING/spatial/other auth extensions не объявлены рабочими ETL capabilities в этом профиле.

## Изолированные ресурсы / reproducibility

[Public registry](mysql-stand-reference.json) содержит точные container IDs, server versions и image digests. Private credentials/TLS/initialization SQL/raw diagnostics находятся только по ignored registry path. MySQL image digest32e5836c…; MariaDB221c31c8…; каждый1CPU/1GiB, tmpfs768MiB, bind только127.0.0.1. Base servers retained для root cross-platform acceptance/preview; `mysql_stand.py` без --create повторно использует registry, не пересоздаёт ресурсы.

Actual native evidence: [mysql-live-results](mysql-live-results.json), **26 проверок каждого сервера**, независимые exact tuples (UInt64max/Decimal38p12/Unicode/binary/date/timezone/NULL), cancellation/constraint/duplicate/deadlock/unknown outcomes и cleanup только UUID-owned tables. Pure contracts: test_mysql_contracts.py — **37 PASS**. Engine/Browser tests и offline snapshots выполняются основным acceptance harness; этот файл не приписывает им преждевременный PASS.

## License / distribution

Installed package metadata PyMySQL1.2.0 declares MIT; [upstream LICENSE](https://github.com/PyMySQL/PyMySQL/blob/v1.2.0/LICENSE). Community servers использованы локально из Docker Official Images: [MySQL image documentation/license links](https://github.com/docker-library/docs/blob/master/mysql/README.md), [MariaDB image documentation/license links](https://github.com/docker-library/docs/blob/master/mariadb/README.md). MySQL Community и MariaDB Server используют GPLv2, image components имеют собственные licenses. Образы и server binaries не включены в Git/wheel/sdist и не перепубликуются; proprietary Enterprise components не устанавливались. MariaDB Foundation документирует официальный image и amd64 profile: [MariaDB containers](https://mariadb.com/docs/server/server-management/automated-mariadb-deployment-and-administration/docker-and-mariadb).
