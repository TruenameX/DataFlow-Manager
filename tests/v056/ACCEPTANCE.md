# Критерии приёмки v0.5.6 · 22.12.2026

Профиль ограничен [спецификацией](../../docs/v0.5.6/SPECIFICATION.md). Основания — [тесты адаптера](test_lake.py), [регрессия по именам](regression.json), [frontend](frontend.txt), [тесты интерфейса](../../frontend/tests/lakehouse.test.tsx), [реальный браузер](../../frontend/scripts/lake-browser.mjs), [сценарии ETL](scenarios.py) и [live-results.json](live-results.json). Поля live относятся только к operation-624dc9f4141e425989d06f754cc23e42.

| ID | Проверяемый результат | Итог | Свидетельство |
|---|---|---|---|
| L01.1 | Локальный Intel и опциональный пакет | PASS | [dependencies](dependencies.json), [wheel-extra](wheel-extra.json) |
| L01.2 | Рабочая базовая установка без драйвера | PASS | [wheel-base](wheel-base.json), test_absent |
| L01.3 | Контроль URI, корня, ссылок и настроек | PASS | test_boundary, test_reject property / outside / symlink |
| L02.1 | Регистрация по явному пути и поиск по UUID | PASS | live.catalog, POST register и GET каталога, lakehouse.test.tsx |
| L02.2 | Фильтрация и страницы каталога | PASS | paginates registrations and filters the catalog |
| L03.1 | Метаданные без OPEN Parquet | PASS | live.catalog.metadata_opens = 0 |
| L03.2 | Схемы, ID, размеры, активные файлы и manifests | PASS | test_evolution, live.evolution, test_reject broken / missing |
| L04.1 | Разрешение snapshot-log с откатом и истечением | PASS | test_main_rollback_and_expired_log, test_binding_and_time |
| L04.2 | Пустое состояние и неподдерживаемые ссылки | PASS | test_evolution, test_reject branch / expired / version |
| L04.3 | Точные ID в HTTP и UI | PASS | test_api_body и два строковых идентификатора 9223372036854775806/7 в lakehouse.test.tsx |
| L05.1 | Открытие реальной таблицы, UTC, Preview, Enter | PASS | live.browser, 6 профилей |
| L05.2 | Обе темы, 100/125/150%, геометрия | PASS | live.browser font, width, overlaps и frontend.txt 360 профилей |
| L06.1 | Сохранение и повторное открытие версии | PASS | GET versions/1 и сверка ID в scenarios.py, live.historical и repeat |
| L06.2 | Закрепление плана и отказ Iceberg Target | PASS | test_binding_and_time, test_physical_id_mismatch, проверка GET plan |
| L07.1 | Реальные чтение, преобразование и запись | PASS | 16 проверок ниже |
| L08.1 | Бюджеты, ошибочные схемы и Avro | PASS | test_expansion, test_budgets_and_unsafe_uris, test_reject, test_physical_id_mismatch |
| L08.2 | Отмена, потеря worker, Target Effects, IN_DOUBT | PASS | Общая регрессия v05/test_runtime_safety, v054/test_resource_limits, v051/test_independent_review, v052/test_shared_review |
| L08.3 | H01–H05, старые HDFS и Local FS, форматы | PASS | [Hadoop](hadoop/results.json), [браузер HDFS](browser.json), v055/test_partitions, v054/test_storage и test_formats |
| L08.4 | PostgreSQL, очистка и сборка | PASS | [Integration](integration-results.json), [cleanup](cleanup.json), [build](build.json) |
| L08.5 | Независимая проверка | PASS | [APPROVE](REVIEW.md) |

## Обязательные live-сценарии

| № | Сценарий | Итог | Фактическое свидетельство |
|---|---|---|---|
| 1 | Текущий снимок | PASS | current_target содержит только 4 / four |
| 2 | Исторический снимок | PASS | historical добавил 1 / one и 2 / two |
| 3 | Выбор по UTC | PASS | catalog.utc и browser, точное совпадение ID |
| 4 | Iceberg → PostgreSQL | PASS | current, historical, repeat и middle COMMITTED |
| 5 | Iceberg → файловый Target | PASS | publish PUBLISHED, наличие манифеста, file_target |
| 6 | Сохранение и повторное открытие версии | PASS | GET versions/1 проверен перед каждым запуском |
| 7 | Повтор исторической версии | PASS | Одинаковые Pipeline UUID и version, разные run, одинаковые reads |
| 8 | Переименование и добавление nullable | PASS | evolution, старые поля name → label и extra = NULL |
| 9 | Изменение spec | PASS | fixture.py unpartitioned → identity, middle читает оба spec, test_evolution |
| 10 | Отсутствие неактивных файлов | PASS | current.reads содержит только файл полной замены |
| 11 | Отсутствие orphan | PASS | data/orphan.parquet создан, отсутствует в журнале чтения |
| 12 | Неподдерживаемые удаления | PASS | deletes_denied при content=1 в manifest list до исполнения |
| 13 | Утеря исторического файла | PASS | missing FAILED / NOT_STARTED, ноль OPEN |
| 14 | Подмена после Prepare | PASS | drift_after_ready, drift FAILED / NOT_STARTED, ноль OPEN |
| 15 | Отсутствие Grant | PASS | denied_current и denied_publish, два target_forbidden |
| 16 | Независимая проверка Target | PASS | Контрольный SQL SELECT после каждого запуска, прямой PyArrow по Parquet, negative_targets_unchanged |

Приёмка техническая. Отдельные аварийные отключения Iceberg в момент записи, физический сон, Retina и ручная UAT не проводились. Положительные и отрицательные исходы не суммируются с предыдущими прогонами.

Дополнительная регрессия после ревью проверила направление сравнения файлов, переименование по Field ID и сохранение активного снимка. Тест compares the prior manifest and Field IDs прошёл в составе итоговых 108 frontend-проверок. Код приложения не изменялся.
