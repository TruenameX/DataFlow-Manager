# DataFlow Manager 0.5.3.dev0 · 12 декабря 2026

**Первичный отчёт до решения об ограниченном составе.** [Актуальное решение](CLOSURE.md). [Матрица 40 критериев](ACCEPTANCE.md) содержит 32 PASS, 4 частичных результата и 4 NOT VERIFIED. Доступны 10 из 11 типов при установке драйверов. Существующий SDK, служебная PostgreSQL, планировщик, локальный DuckDB и DataOps Console используются всеми профилями. Локальный аннотированный v0.5.2 указывает на 4aef22a. Пользовательская оценка v0.5.3 не проводилась в рамках этих проверок.

| Блок | Реализация и проверка |
|---|---|
| A01 | [Контракты и архитектура](../../docs/v0.5.3/SPECIFICATION.md), [решения по операциям](capability-matrix.json), [миграция 0009](migration-results.json) с сохранением исторических записей |
| A02 | [Greenplum 7.1.0](greenplum-results.json), psycopg 3.3.8, 18 проверок и [8 дополнительных](greenplum-edge-results.json). COPY, транзакции, Upsert для heap |
| A03 | [Teradata](teradata-availability.json), teradatasql 20.0.0.76. Пройден [тест транспорта](teradata-transport-results.json). Официальная загрузка Express требует входа. Локального дистрибутива нет. Создание отключено. FastLoad, рабочие сессии и ETL не подтверждены |
| A04 | [Vertica 25.4.0-0](vertica-results.json), vertica-python 1.4.0, 25 проверок. COPY NO COMMIT, MERGE и подтверждение rollback |
| A05 | [StarRocks 4.0.18-bebaa45](starrocks-results.json), PyMySQL 1.2.0, 16 проверок. Отдельный HTTPS-шлюз внутри стенда. Stream Load для DUP_KEYS и полнострочный Upsert для PRIMARY_KEYS. Отдельная строка обратная косая черта + N и управляющие символы отклоняются |
| A06 | [Типы и границы](../../docs/v0.5.3/TYPES.md), 121 пара decimal(18,6) на уровне SDK. Нативные свойства хранения и распределения отделены от общих полей |
| A07 | [Greenplum pushdown](greenplum-pushdown-results.json), 9 проверок. Для остальных новых профилей подтверждена проекция при чтении в доступных системах. Остальная обработка локальная либо отклоняется |
| A08 | [Потоки Greenplum и Vertica](cross-platform-results.json), [StarRocks](starrocks-cross-results.json), [браузер](browser-results.json), [галерея](index.html) |
| A09 | [Сборка](build.json), [базовая установка](base-install-results.json), [пять наборов зависимостей](optional-install-results.json), [полная установка](install-results.json), [review](INDEPENDENT_REVIEW.md), [реестр](RESOURCES.md) |

## Потоки и проверка назначения

Проверены 11 из 16. Для каждого выполнена сверка значений независимым чтением SQL или Parquet. Сценарии 1–2, 5–8 охватывают оба направления между PostgreSQL и Greenplum, Vertica, StarRocks. Прошли также 9 Greenplum → Vertica, 11 Oracle → Greenplum, 13 Parquet → Vertica, 14 Greenplum → Parquet, 16 Vertica + PostgreSQL → ClickHouse. Последний сценарий объединяет проекции id и amount и проверяет MIN и COUNT в трёх группах, включая NULL. SUM с приведением к ограниченному decimal и полный набор текстовых полей не прошли ограничения этого плана. Отдельно проверены три Upsert и исполнение Filter на Greenplum.

Не выполнены 3–4 Teradata ↔ PostgreSQL, 10 Teradata → StarRocks, 12 SQL Server → Teradata, 15 Greenplum + Teradata → Join → StarRocks. Для продолжения нужен разрешённый локальный экземпляр Teradata с проверяемым TLS. [Профиль](../../docs/v0.5.3/TERADATA.md) остаётся закрытым до проверки реального сервера.

## Испытания

По 10 005 синтетических строк на стенд, с проверкой значений и хешей. Greenplum 6 пакетов за 0,414 с, RSS клиента 47 599 616 байт. [Vertica](vertica-resource-results.json) 21 пакет за 2,3247 с, RSS 37 756 928 байт. StarRocks 6 пакетов за 1,066 с, RSS 45 727 744 байта. Измерения относятся только к указанным профилям. Потеря подтверждения после фактической записи не вызывает повторную загрузку. У StarRocks подтверждённые пакеты сохраняются при отмене или частичном результате. Восстановление после падения процесса на каждой возможной границе каждого нового адаптера отдельно не проверялось.

[Backend](backend.xml) 1362 PASS, два предупреждения об устаревании. Ещё две проверки добавлены после общего прогона и прошли в составе 28 адресных тестов. [Frontend](ui-unit-results.json) 80 PASS и production build. [Прежние integration](integration-results.json) 22 PASS. Повторены [13 компонентов PG14/18](scenarios-results.json), [PG18 Append и Upsert 30 005](pg-regression-results.json), [ClickHouse и MinIO](adapter-results.json), [6 потоков](legacy-storage-cross-results.json), [MySQL и MariaDB](mysql-live-results.json), [Oracle](oracle-results.json), [SQL Server](mssql-results.json). Для Oracle повторный прогон на заполненной таблице получил отказ уникальности. Итоговый тест использовал новую таблицу с последующим удалением.

Installed Browser 9/9 в трёх профилях. В каждом проверены создание реального подключения и запуск ETL, визуальный сценарий и отказ для Teradata. Отказ API проверялся по классу HTTP 4xx. [96 снимков](visual-results.json) просмотрены через контактные листы, у StarRocks дополнительно открыты оба оригинала Retina. При 150% широкая таблица допускает внутреннюю прокрутку.

## Безопасность

При диагностике Vertica в вывод попал временный приватный ключ NMA тестового стенда. [Ротация](vertica-management-security.json) заменила CA и ключи управления. Старый сертификат отвергнут, verify-full работает, SQL-учётные данные не менялись. [Проверка состава и известных секретов](integrity-results.json) охватывает Git-видимые файлы и распакованные архивы. Поиск совпадений байтов не охватывает все возможные секреты. [Независимый review](INDEPENDENT_REVIEW.md) одобрил проверенный код после исправления проверки точной версии StarRocks.

[Установка](../../docs/v0.5.3/INSTALLATION.md) · [Запуск](../../docs/v0.5.3/RUNBOOK.md) · [Возможности](../../docs/v0.5.3/CAPABILITIES.md)
