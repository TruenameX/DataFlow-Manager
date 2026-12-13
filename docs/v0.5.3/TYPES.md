# Native Type Mapping — v0.5.3

Это дополнение к Universal Type System в [SPECIFICATION](SPECIFICATION.md), не отдельная модель типов. Все поля сохраняют native spelling, nullable и известные precision/scale/length/timezone. Неизвестный тип становится `unsupported`, без автоматического string/float. Для view Vertica неизвестная nullability отдельно помечена `nullability_known=false`.

| Коннектор / native | Canonical и параметры | Чтение / запись и границы |
|---|---|---|
| Greenplum int2/int4/int8 | signed_integer 16/32/64 | Точные Python int; диапазон проверяется |
| Greenplum numeric(p,s) | decimal(p,s) | Decimal без float; runtime precision≤38; больше — metadata, ETL reject |
| Greenplum bool/text/varchar/bytea/date | boolean/string/binary/date | Native значения; ограничения размера и длины |
| Greenplum timestamp/timestamptz | timestamp / timestamp_timezone, precision≤6 | Наивное время отдельно от UTC instant |
| Greenplum uuid/json/arrays | UUID/JSON/array descriptor | Прежний runtime profile; metadata mapping не означает поддержку всех операций ETL |
| Teradata BYTEINT/SMALLINT/INTEGER/BIGINT | signed_integer8/16/32/64 | Структурный mapper; **native DB NOT VERIFIED** |
| Teradata DECIMAL/NUMBER(p,s) | decimal≤38 | Unconstrained NUMBER unsupported; не float; native NOT VERIFIED |
| Teradata CHAR/VARCHAR/CLOB/BYTE/VARBYTE/BLOB | string/binary + length | Bounded candidate; native NOT VERIFIED |
| Teradata DATE/TIME/TIMESTAMP/TZ/JSON | date/time/timestamp/timezone/JSON | Precision≤6; native NOT VERIFIED; INTERVAL/PERIOD/UDT unsupported |
| Vertica integer aliases | signed_integer64 | Даже TINYINT не считается int8 |
| Vertica NUMERIC(p,s) | decimal≤1024 metadata | Runtime≤38; никаких скрытых округлений |
| Vertica FLOAT/REAL aliases | floating64 | Конечные значения, точность сохраняется в проверенном профиле |
| Vertica BOOLEAN/CHAR/VARCHAR/LONG VARCHAR | boolean/string + length | Native/COPY; NULL, кавычки и control characters испытаны |
| Vertica BINARY/VARBINARY/LONG VARBINARY | binary + length | Бинарные данные, bounded cell/batch |
| Vertica DATE/TIME/TIMESTAMP/TIMESTAMPTZ | date/time/timestamp/timezone≤6 | UTC-aware отдельно от naive; UUID отдельно |
| Vertica INTERVAL/TIMETZ/complex/spatial | unsupported | Native описание сохраняется, ETL отклоняется |
| StarRocks TINYINT/SMALLINT/INT/BIGINT/LARGEINT | signed_integer8/16/32/64/128 | Диапазон точный; LARGEINT128 вне общего runtime |
| StarRocks DECIMAL32/64/128/256 | decimal≤76 metadata | Runtime≤38, Decimal без float |
| StarRocks FLOAT/DOUBLE | floating32/64 | FLOAT32 принимает только точно представимые значения |
| StarRocks BOOLEAN/CHAR/VARCHAR | boolean/string + **byte** length | CHAR padding не угадывается; CSV writer отвергает control chars и целую строку `\N`, чтобы не превратить её в NULL |
| StarRocks DATE/DATETIME | date/timestamp(6), naive | Нативный DATETIME уже имеет microseconds; не генерируется невалидный DATETIME(6) DDL |
| StarRocks JSON/ARRAY/STRUCT | структурные descriptors | Метаданные сохраняются; общий ETL runtime применяет прежние ограничения |
| StarRocks MAP/BITMAP/HLL/PERCENTILE | unsupported | Аналитические состояния не маскируются обычными строками |

Canonical conversion contract остаётся четырёхзначным: EXACT / LOSSY / VALIDATE / UNSUPPORTED. Planner отвергает скрытые lossy conversions; VALIDATE требует проверки фактического значения. UInt64→signed64 проверяет диапазон; decimal→float не объявляется exact; timezone→naive не выполняется скрытно. Составные Upsert keys требуют доказанной уникальности и ненулевых значений. StarRocks v1 Upsert — только полная строка PRIMARY_KEYS с int≤64 ключом; partial update не заявлен.

`tests/v053/test_sdk.py` проверяет 121 пару структурно совместимого decimal(18,6) для всех 11 descriptor mappings. Это проверка SDK, **не доказательство реального исполнения Teradata**. Native и cross-platform evidence имеют отдельные отчёты. Существующие семь mapping profiles и Arrow bridge сохранены; Arrow остаётся optional частью S3/Parquet, не новой обязательной зависимостью.
