# Native Type Mapping Matrix v0.5.2

Сгенерировано из фактических Type Mapper функций. Nullable хранится отдельно на каждом поле; длина/precision/scale/timezone/signedness не извлекаются из похожести названий. Native metadata и nullable сохраняются и для unsupported типов. Canonical support не означает исполнение всех выражений.

| Коннектор | Native / параметры | Canonical | Существенные параметры | Local runtime type |
|---|---|---|---|---|
| Oracle | `NUMBER` {'precision': 18, 'scale': 6} | decimal | `{'precision': 18, 'scale': 6}` | `numeric(18,6)` |
| Oracle | `NUMBER`  | unsupported | `{}` | `unsupported` |
| Oracle | `FLOAT`  | unsupported | `{}` | `unsupported` |
| Oracle | `BINARY_FLOAT`  | floating_point | `{'bits': 32}` | `unsupported` |
| Oracle | `BINARY_DOUBLE`  | floating_point | `{'bits': 64}` | `unsupported` |
| Oracle | `VARCHAR2` {'length': 80} | string | `{'length': 80}` | `text` |
| Oracle | `NVARCHAR2` {'length': 80} | string | `{'length': 80}` | `text` |
| Oracle | `CHAR` {'length': 4} | string | `{'length': 4}` | `text` |
| Oracle | `NCHAR` {'length': 4} | string | `{'length': 4}` | `text` |
| Oracle | `DATE`  | timestamp | `{'precision': 0, 'unit': 's'}` | `timestamp(0) without time zone` |
| Oracle | `TIMESTAMP(6)`  | timestamp | `{'precision': 6, 'unit': 'us'}` | `timestamp(6) without time zone` |
| Oracle | `TIMESTAMP(9)`  | timestamp | `{'precision': 9, 'unit': 'ns'}` | `unsupported` |
| Oracle | `TIMESTAMP(6) WITH TIME ZONE`  | timestamp_with_timezone | `{'precision': 6, 'timezone': 'UTC', 'unit': 'us'}` | `timestamp(6) with time zone` |
| Oracle | `TIMESTAMP(6) WITH LOCAL TIME ZONE`  | timestamp_with_timezone | `{'precision': 6, 'timezone': 'UTC', 'unit': 'us'}` | `timestamp(6) with time zone` |
| Oracle | `CLOB`  | string | `{}` | `text` |
| Oracle | `NCLOB`  | string | `{}` | `text` |
| Oracle | `BLOB`  | binary | `{}` | `unsupported` |
| Oracle | `RAW` {'length': 16} | binary | `{'length': 16}` | `unsupported` |
| Oracle | `INTERVAL DAY TO SECOND`  | unsupported | `{}` | `unsupported` |
| SQL Server | `TINYINT`  | unsigned_integer | `{'bits': 8}` | `smallint` |
| SQL Server | `SMALLINT`  | signed_integer | `{'bits': 16}` | `smallint` |
| SQL Server | `INT`  | signed_integer | `{'bits': 32}` | `integer` |
| SQL Server | `BIGINT`  | signed_integer | `{'bits': 64}` | `bigint` |
| SQL Server | `DECIMAL(18,6)`  | decimal | `{'precision': 18, 'scale': 6}` | `numeric(18,6)` |
| SQL Server | `NUMERIC(38,12)`  | decimal | `{'precision': 38, 'scale': 12}` | `numeric(38,12)` |
| SQL Server | `MONEY`  | decimal | `{'precision': 19, 'scale': 4}` | `numeric(19,4)` |
| SQL Server | `SMALLMONEY`  | decimal | `{'precision': 10, 'scale': 4}` | `numeric(10,4)` |
| SQL Server | `FLOAT`  | floating_point | `{'bits': 64}` | `unsupported` |
| SQL Server | `REAL`  | floating_point | `{'bits': 32}` | `unsupported` |
| SQL Server | `BIT`  | boolean | `{}` | `boolean` |
| SQL Server | `VARCHAR(80)`  | string | `{'length': 80}` | `text` |
| SQL Server | `NVARCHAR(80)`  | string | `{'length': 80}` | `text` |
| SQL Server | `CHAR(4)`  | string | `{'length': 4}` | `text` |
| SQL Server | `NCHAR(4)`  | string | `{'length': 4}` | `text` |
| SQL Server | `DATE`  | date | `{}` | `date` |
| SQL Server | `TIME(6)`  | time | `{'precision': 6, 'unit': 'us'}` | `unsupported` |
| SQL Server | `DATETIME`  | timestamp | `{'precision': 3, 'unit': 'ms'}` | `timestamp(3) without time zone` |
| SQL Server | `DATETIME2(6)`  | timestamp | `{'precision': 6, 'unit': 'us'}` | `timestamp(6) without time zone` |
| SQL Server | `DATETIME2(7)`  | timestamp | `{'precision': 7, 'unit': 'ns'}` | `unsupported` |
| SQL Server | `DATETIMEOFFSET(6)`  | timestamp_with_timezone | `{'precision': 6, 'timezone': 'offset', 'unit': 'us'}` | `timestamp(6) with time zone` |
| SQL Server | `UNIQUEIDENTIFIER`  | uuid | `{}` | `unsupported` |
| SQL Server | `VARBINARY(16)`  | binary | `{'length': 16}` | `unsupported` |
| SQL Server | `XML`  | string | `{}` | `text` |
| SQL Server | `ROWVERSION`  | binary | `{'length': 8}` | `unsupported` |
| MySQL / MariaDB | `tinyint(1)`  | signed_integer | `{'bits': 8}` | `smallint` |
| MySQL / MariaDB | `smallint`  | signed_integer | `{'bits': 16}` | `smallint` |
| MySQL / MariaDB | `mediumint`  | signed_integer | `{'bits': 32}` | `integer` |
| MySQL / MariaDB | `int`  | signed_integer | `{'bits': 32}` | `integer` |
| MySQL / MariaDB | `bigint`  | signed_integer | `{'bits': 64}` | `bigint` |
| MySQL / MariaDB | `bigint unsigned`  | unsigned_integer | `{'bits': 64}` | `numeric(20,0)` |
| MySQL / MariaDB | `decimal(38,12)`  | decimal | `{'precision': 38, 'scale': 12}` | `numeric(38,12)` |
| MySQL / MariaDB | `float`  | floating_point | `{'bits': 32}` | `unsupported` |
| MySQL / MariaDB | `double`  | floating_point | `{'bits': 64}` | `unsupported` |
| MySQL / MariaDB | `bit(5)`  | binary | `{'length': 1}` | `unsupported` |
| MySQL / MariaDB | `char(4)`  | string | `{'length': 4}` | `text` |
| MySQL / MariaDB | `varchar(80)`  | string | `{'length': 80}` | `text` |
| MySQL / MariaDB | `text`  | string | `{}` | `text` |
| MySQL / MariaDB | `blob`  | binary | `{}` | `unsupported` |
| MySQL / MariaDB | `date`  | date | `{}` | `date` |
| MySQL / MariaDB | `datetime(6)`  | timestamp | `{'precision': 6, 'unit': 'us'}` | `timestamp(6) without time zone` |
| MySQL / MariaDB | `timestamp(6)`  | timestamp_with_timezone | `{'precision': 6, 'timezone': 'UTC', 'unit': 'us'}` | `timestamp(6) with time zone` |
| MySQL / MariaDB | `time`  | unsupported | `{}` | `unsupported` |
| MySQL / MariaDB | `year`  | signed_integer | `{'bits': 16}` | `smallint` |
| MySQL / MariaDB | `enum('a','b')`  | string | `{}` | `text` |
| MySQL / MariaDB | `set('a','b')`  | unsupported | `{}` | `unsupported` |
| MySQL / MariaDB | `json`  | json | `{}` | `unsupported` |
| MySQL / MariaDB | `geometry`  | unsupported | `{}` | `unsupported` |

## Правила чтения/записи и преобразований

Все nullable значения проверяются до DML. DECIMAL использует Decimal, никогда float; narrowing/scaleloss/unsignedoverflow отклоняются. FLOAT32 принимает только точно представимые finite значения. Date/time precision не обрезается. Oracle NUMBER без precision/scale не превращается в float. Oracle DATE — timestamp0 с временем; пустая строка target Oracle safe reject, source nativeNULL сохраняется. TSTZ/LTZ читаются через явную UTCprojection, Python-driver naive defaults не используются. LOB ≤1MiB/cell и boundedbatch; localrowlimit может быть ниже.

SQLServer ROWVERSION — binary/generated, не date; DATETIME legacy rounding и precision7 temporal profile failclosed, NVARCHAR сохраняет Unicode с проверкой UTF16units, непроверенная VARCHARcodepage не обещаетUnicode. Fixed CHAR/NCHAR требуют representation checks. MySQLTIME — signed duration, поэтому не canonicaltime-of-day; zero dates/narrowing/invalidUTF не маскируются. MySQL/MariaDB distinct version/auth/sqlmode/engine profiles; MariaDBJSON является LONGTEXT+JSON_VALID native semantics и не автоматически равен binaryJSON MySQL.

Cross-native STRING mappings требуют runtime_validation из-за encoding/padding/emptystring; same canonical kind не гарантирует nativeequivalence. Decimal/int/UInt/temporal differences классифицируются exact/potential_loss/runtime_validation/unsupported существующим conversion(). Seven-way Decimal18p6 matrix49cases плюс boundarytests являются typecontractchecks; реальные16flows и nativeprofiles проверяют конкретные данные, а не все возможные комбинации. Unsupported localbinary/UUID/JSON/time/float/nested expressions не превращаются в string.
