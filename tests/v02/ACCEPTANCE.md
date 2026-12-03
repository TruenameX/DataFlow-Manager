# v0.2 — Acceptance Matrix

02.12.2026. Только 15 обязательных критериев владельца. **Техническая приёмка: ACCEPTED, 15/15 PASS.** Локальная Git-фиксация и публикация v0.2 не выполнялись. Доказательства v0.1 не заменяют проверки v0.2.

| AC | Критерий | Evidence | Статус |
|---|---|---|---|
| 1 | Все основные экраны в обеих темах | screenshots/: 7 экранов × 2 темы × 4 viewport; review просмотрел все 8 contact sheets и 4 originals | PASS |
| 2 | Изменяемые/сворачиваемые панели | Browser E2E keyboard separators, persisted sizes, toggles; <=1050 default collapsed, overlay backdrop | PASS |
| 3 | Вкладки объектов | component tests, review R1/R3/R4 regressions; real E2E dirty-close cancel и deletion | PASS |
| 4 | CRUD через реальный backend | live_results.json real FastAPI/PG18; browser create/name PATCH/password PATCH/delete/cancel | PASS |
| 5 | Connection Check real PostgreSQL | PG14.17 TLS/SCRAM success; wrong password failed (фактическая unknown_error); native HTTP success/PATCH/no-SQL, длительность в live_results.json | PASS |
| 6 | Поиск/фильтр/сортировка | browser search/filter/header sort + независимый component6 с differentiated status filters, name и numeric port order на3 строках | PASS |
| 7 | Безопасные ошибки | component категория auth/TLS/policy/timeout/DNS/network/unknown/unavailable, no-retry; backend closed catalogue regression | PASS |
| 8 | Секреты не persist/cache | source form tests, real browser local/session storage checks; mounted/reset lifecycle; review R5 private diagnostics | PASS |
| 9 | Browser security | test_browser_security.py, real HTTP Host/Origin checks, CSP/no CORS/type checks, React escaping | PASS |
| 10 | UI preferences | real reload сохраняет theme/density, component persistence allowlist; sessions не persist | PASS |
| 11 | Browser E2E | live_results.json / browser-summary.json: browser E2E real FastAPI/PG18/PG14 PASS, retries=0, no mocks | PASS |
| 12 | Backend regression | backend.xml 736 passed/21 opt-in skipped; отдельно integration-summary.json22 passed | PASS |
| 13 | Воспроизводимая сборка | build.json: clean npm ci, два идентичных manifests, wheel static match и installed HTTP smoke | PASS |
| 14 | Проверенные инструкции | build.json/runbook.json: установка, production8000/dev5173 proxy smoke фактически PASS | PASS |
| 15 | Независимый review | REVIEW.md: независимый итоговый APPROVE, R1–R5 fixed, code/visual/build/evidence проверены | PASS |

## Покрытие пользовательских сценариев
Frontend component/review tests: empty/loading/API error, required validation/create, partial PATCH/password opt-in/error cleanup, no auto check, no retry/dedup, stale/delete late replies, tabs/dirty browser POP, concurrent refetch, deletion другого объекта, late CRUD after unmount, preference safe persistence. Browser: actual backend CRUD/check, password change/refusal, cancel delete/close, search/filter/sort, light/dark/reload/density, panels/shortcuts, screenshots and browser boundary. Backend: принятая регрессия v0.1 плюс browser boundary/static routing. Mocks используются только в component tests; реальный E2E не подменяет API.

Известные ограничения: trusted local macOS profile; same-UID/privileged процесс вне threat model; проверенный Chromium, полноценная мобильная среда вне scope. API не предоставляет ETag/conditional PATCH: выбранное пользователем поле может быть перезаписано конкурирующим клиентом по существующей last-write semantics; untouched поля не отправляются (R2 regression). Нет серверной истории проверок. Неверный пароль не всегда классифицируется как authentication_error драйвером: UI показывает фактический unknown_error. /health только liveness.
