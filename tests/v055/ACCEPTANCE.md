# v0.5.5 · Матрица приёмки

Техническая оценка относится к синтетическому профилю. [Имена и число Python-проверок](regression.json) · [Новые проверки](test_partitions.py) · [UI](frontend.txt) · [Playwright](browser.json) · [Live](live-results.json) · [Сценарии](stand/scenarios.py).

| Критерий | Результат | Первичное свидетельство |
|---|---|---|
| H01.1 Иерархия, NULL, непартиционированные файлы и размеры | PASS | test_mixed_and_nested, test_reject_unsafe_keys |
| H01.2 Границы, инвентарь, неподлинные сведения | PASS | test_bounded_and_no_amplification, test_bad_evidence, test_explicit_multifile_from_explorer_and_reordered_scope |
| H01.3 Навигация, таблица, дерево, фильтры, страницы | PASS | [Тесты UI](../../frontend/tests/partitions.test.tsx), browser.json |
| H02.1 Пять состояний и состав файлов | PASS | test_changes_with_file_evidence, test_metadata_unknown, test_schema_and_composition |
| H02.2 Совместимость и неполные снимки | PASS | test_incompatible, test_partial_and_legacy_no_absence_proof, test_same_logical_subset_different_origin_positions_and_bytes |
| H02.3 Схема и дополнительные свойства | PASS | test_native_schema_and_other_hdfs_attributes, live.compare |
| H03.1 Выбор групп, ветви, страницы и результатов | PASS | partitions.test.tsx, browser.json — 10 выбранных групп |
| H03.2 Сохранение выбора, отказ при устаревании и подмене | PASS | test_bad_indices, test_api_boundary, test_freeze_narrow_and_verify_before_read |
| H03.3 Binding и версия | PASS | browser.json sourceBinding, scenarios.py проверяет GET versions/1 и GET plan |
| H04.1 HDFS Parquet → PostgreSQL без выбора | PASS | live.legacy, два OPEN и COMMITTED |
| H04.2 PostgreSQL → HDFS Parquet | PASS | live.publish, independent_hdfs — PUBLISHED, манифест и две строки |
| H04.3 Отдельные группы, фактическое исключение остальных | PASS | live.added, modified, combined и соответствующие поля reads |
| H04.4 Только добавленные | PASS | added_plan, один файл 696 байт, added_target |
| H04.5 Только изменённые | PASS | modified_plan, два файла 1392 байта, modified_target |
| H04.6 Объединение без расширения области | PASS | combined_plan, три файла 2088 байт, combined_target |
| H04.7 Изменение после Prepare | PASS | drift_after_ready, drift — ноль OPEN, NOT_STARTED |
| H04.8 Несовместимая схема | PASS | bad_schema, negative_targets_unchanged |
| H04.9 Нет разрешения на запись | PASS | denied_legacy и denied_publish, два target_forbidden |
| H04.10 Независимая сверка обоих Target | PASS | SELECT после каждого выбора, Hadoop CLI и PyArrow в scenarios.py |
| H05.1 Ограничения запросов, корня и доступа | PASS | test_partition_body_bounded_duplicate_keys, test_reject_unsafe_keys, v054/test_remote.py |
| H05.2 Отмена, timeout, потеря worker, лимиты | PASS | v05/test_runtime_safety.py, v054/test_resource_limits.py и test_metadata_cleanup.py |
| H05.3 Частичные эффекты, IN_DOUBT, сверка, отсутствие replay | PASS | v05/test_domain.py, v051/test_independent_review.py, v052/test_shared_review.py |
| H05.4 Старые spec, форматы и публикация | PASS | test_existing_filter_and_legacy_read, v054/test_formats.py, test_storage.py, live.legacy и publish |
| H05.5 Интеграция и очистка | PASS | [PG18](integration-results.json), live-results.json cleanup |
| H05.6 Темы, масштабы и UAT-001 | PASS | browser.json и frontend.txt, 6 профилей каталога и 360 профилей геометрии |
| H05.7 Пакеты и независимое ревью | PASS | [Сборка](build.json), [заключение](REVIEW.md) |

H05.2–3 проверены регрессией общего механизма. Аварийное отключение реального кластера, сон компьютера, физический Retina и ручная UAT не проводились.
