# Oracle — проверенный профиль v0.5.2

Проверены Oracle AI Database 26ai Free **23.26.0.0.0**, Linux amd64 в Docker Desktop Intel, Python 3.12/macOS Intel и **python-oracledb 26.2.0 Thin**. Это единственная разрешённая версия исполнения текущего descriptor. Другие Oracle releases, Thick Mode, RAC, Autonomous Database и облачные authentication profiles не проверены.

Установка: `uv sync --frozen --extra oracle`. Oracle Instant Client не требуется. Общие команды приложения и управляемых стендов: [INSTALLATION](INSTALLATION.md), [RUNBOOK](RUNBOOK.md). Точный digest официального образа и собственные ресурсы находятся в [oracle-reference.json](../../tests/v052/oracle-reference.json); активный стенд использует полный образ с orapki, 3 GiB RAM/2 CPU, внешний TCPS только на loopback. Старый lite container не является подтверждением TCPS.

## Подключение и безопасность

Конфигурация: host, port, обязательный service_name, optional schema_name; username/password хранятся отдельно. SID, произвольные TNS descriptors, pooling, failover и redirects не поддержаны. Обязательны TCPS, доверенная CA, проверка сертификата и исходного hostname, TLS ≥1.2. Выбор IP проходит действующую allowlist; lifetime socket guard допускает только закреплённый адрес и порт. SSLContext принудительно сохраняет проверку имени, которую внутренний транспорт драйвера иначе меняет. Локальный профиль ограничен одним изолированным worker: одновременно открыть несколько Oracle sessions в одном процессе нельзя. Guard восстанавливается при close; системные DNS/hosts/CA settings не меняются.

Application user имеет CREATE SESSION и необходимые права на выбранные объекты; DBA права для catalog/read/write не нужны. Администратор используется только для создания и удаления собственных синтетических fixtures. В metadata сохраняются доступные сведения, а неполнота определений/прав обозначается явно.

## Dataset и исполнение

Иерархия: Source → Schema → Table/View/Materialized View → Columns. Discovery группирует ALL_OBJECTS до pagination, поэтому storage table материализованного представления не создаёт дубликат Dataset. ALL_* catalog содержит PK/unique/FK/check/index, comments, sequences и ограниченные доступные определения views/MV. Снимки неизменяемы, просмотр и сравнение сохранённых metadata не подключаются к Oracle.

Поддержаны ограниченные batch read, projection pushdown, native projection SQL Preview, Append и Upsert в обычные таблицы с явным Target grant и run confirmation. Filter/Join/Aggregate pushdown не объявлены эквивалентными; поддержанные операции выполняются локальным runtime. View/MV — только Source. Произвольный SQL и автоматический DDL отсутствуют.

Append берёт ROW EXCLUSIVE NOWAIT; Upsert — SHARE ROW EXCLUSIVE NOWAIT и MERGE по полному validated nonnullable unique key с проверенной семантикой типа. Metadata повторно проверяется после lock. Дубликаты входного ключа, включая разные batches, отклоняются. Ни DML, ни неопределённый commit автоматически не повторяются. Commit ACK подтверждает native affected rows; потеря ACK означает IN_DOUBT, а не rollback. Cancel требует подтверждённого rollback; уже попытанный commit нельзя считать отменённым.

## Типы и границы

[Native Type Matrix](NATIVE_TYPES.md) отделяет adapter support от более узкого ETL runtime. NUMBER(p,s) остаётся Decimal; NUMBER без определённой precision/scale и Oracle FLOAT не преобразуются в float. DATE содержит время с точностью секунды. TIMESTAMP WITH TIME ZONE/LOCAL TIME ZONE явно читаются в UTC; offset/zone label не сохраняется как отдельное свойство значения. Precision >6 отклоняется исполнителем. Пустая строка Target отклоняется, чтобы Oracle не скрыто превратил её в NULL; CHAR/NCHAR требуют точной длины. LOB ≤1 MiB/cell, материализованный batch ≤8 MiB, API batch ≤10000 rows; адаптивный driver fetch ≤128. Переполнение, rounding и скрытая временная truncation запрещены. INTERVAL/LONG/native JSON и непроверенные типы остаются явно unsupported.

## Фактическая проверка и лицензии

Реальные результаты: [основные 14 сценариев](../../tests/v052/oracle-results.json), [7 edge scenarios](../../tests/v052/oracle-edge-results.json), [materialized view exact-data/cleanup](../../tests/v052/oracle-metadata-extras-results.json). Проверены limited-user metadata, TCPS, отрицательный hostname/auth, Decimal/Unicode/NULL/binary/LOB/UTC, Append/composite Upsert, constraint rollback, cancellation, schema drift, concurrent lock и потеря commit ACK. Общие межплатформенные ETL/Browser/приёмка учитываются отдельными evidence; этот профиль не присваивает им автоматический PASS.

python-oracledb доступен по [UPL-1.0 или Apache-2.0](https://raw.githubusercontent.com/oracle/python-oracledb/v26.2.0/LICENSE.txt). Локальное внутреннее тестирование Oracle Free выполняется по [Oracle Free Use Terms](https://www.oracle.com/downloads/licenses/oracle-free-license.html). Server image, Oracle Client, wallet и credentials не включаются в Git/wheel/sdist и не перепубликуются; приложение не предоставляет права на распространение Oracle компонентов.
