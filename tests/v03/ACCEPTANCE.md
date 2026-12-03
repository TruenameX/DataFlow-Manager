# v0.3 — Acceptance Matrix

Техническая проверка AC01–20 выполнена:20/20 PASS, independent APPROVE. Owner UI review/release tag — отдельный gate. PASS только по фактическим evidence.

| ID | Критерий | Статус | Evidence |
|---|---|---|---|
| AC01 | Получение схем и объектов реального PostgreSQL | PASS | live-results.json:collector_pg14/18,http_worker |
| AC02 | Атрибуты и типы | PASS | live-results.json;test_engine.py |
| AC03 | Ключи/ограничения/индексы | PASS | live-results.json:compositePK/FK;fixture;Inspector screenshots |
| AC04 | Представления/определения | PASS | live-results.json:views;DDL screenshots |
| AC05 | Read-only без user rows | PASS | live-results.json:read_only_catalog_audit_check_no_sql |
| AC06 | Неизменяемые снимки | PASS | immutable_snapshot;repository_retention_history_delete_cascade |
| AC07 | Безопасное обновление/ошибки | PASS | comparison_failed_refresh_stale_previous;real_result_limit_previous_preserved |
| AC08 | Конкурентные изменения | PASS | config_publication_race;real_running_patch_delete_races |
| AC09 | Explorer | PASS | browser-summary.json;explorer screenshots |
| AC10 | Inspector/FK | PASS | browser E2E:Inspector,FK;object screenshots |
| AC11 | Сравнение версий | PASS | live-results.json:comparison + added/removed coverage;test_domain.py |
| AC12 | Сравнение объектов разных источников | PASS | browser-summary.json:crossSourceComparison |
| AC13 | Поиск/фильтры | PASS | global_repository_search;raw identifier search;browser filters |
| AC14 | Безопасный экспорт | PASS | test_domain.py CSV/Markdown/JSON;browser real export opt-in |
| AC15 | Сетевые/security контракты | PASS | legacy security modules unchanged;backend.xml;API security tests;realTLS workers |
| AC16 | Bounded lifecycle/cleanup | PASS | real_statement_timeout_deadline_cleanup;real_cancel_dedup_connection_cleanup;test_review.py |
| AC17 | Темы/scale/responsive | PASS | 66screenshots+6contact sheets;100/125/150×both themes;CSS viewports1024–1920 |
| AC18 | Real integration/Browser E2E | PASS | live-results.json;browser-summary.json;isolated PG14.17/18.6 |
| AC19 | Регрессия v0.1/v0.2 | PASS | backend.xml771passed;frontend-results.json38passed;factoryintegration22passed |
| AC20 | Build/docs/independent review | PASS | build.json;docs/v0.3/RUNBOOK.md;preview-results.json;REVIEW.md APPROVE |
