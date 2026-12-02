# Release AC: текущая сверка

Состояние 02.12.2026; PASS ограничен проверенным macOS/Python/psycopg/libpq и изолированными PG18/PG14. `T01–T05` — [сводка](RELEASE_EVIDENCE_T01_T05.md); сетевые результаты не расширяются на другие платформы.

| AC | Evidence | Статус |
|---|---|---|
| 001.1 | T01 real PG18 create/get | PASS |
| 001.2 | T02 параллельные commit/конфликт | PASS |
| 001.3 | T13 live target listener, runbook restart | PASS |
| 002.1 | T01 live list, T05 secret checks | PASS |
| 002.2 | API tests и T13 live target listener | PASS |
| 003.1 | T01 live get, T05 | PASS |
| 003.2 | API/unit и F02/F03 unknown/deleted без сети | PASS |
| 004.1 | T03 live PATCH/сохранение token | PASS |
| 004.2 | F02 текущий снимок и следующий auth failure; ciphertext | PASS |
| 004.3 | T03 rollback/concurrent conflict | PASS |
| 005.1 | runbook restart/delete, T01 | PASS |
| 005.2 | live T13, F03 | PASS |
| 006.1 | real E2E и F02/F03 | PASS |
| 006.2 | actual wrong-auth и driver notice positive control | PASS |
| 006.3 | [SPIKE](SPIKE001_CURRENT_MATRIX.md), recovery/F01; controlled injection, без hard real-time | PASS в проверенном профиле |
| 006.4 | F02/F03: TLS proxy frontend frames, Q/P/B/E positive controls, check только p/X; сохранённый snapshot | PASS в проверенном профиле |
| 006.5 | F03 и API tests | PASS |
| 007.1 | DTO/API validation | PASS |
| 007.2 | live PATCH rollback и validation | PASS |
| 008.1 | live ciphertext и real check | PASS |
| 008.2 | crypto/key-loss tests и synthetic backup/restore | PASS |
| 008.3 | T05 crash/notice/HTTP/logs и preflight; граница доверенной локальной среды | PASS в проверенном профиле |
| 009.1 | [DNS/IP](DNS_POLICY_PRODUCTION_RESULTS.md): production worker: unlisted host/port, no policy, literal deny | PASS в проверенном профиле |
| 009.2 | [DNS/IP](DNS_POLICY_PRODUCTION_RESULTS.md): production worker: mixed A/AAAA, mapped permit/deny, literals | PASS в проверенном профиле |
| 009.3 | [DNS/IP](DNS_POLICY_PRODUCTION_RESULTS.md): production worker: mixed/mapped, rebinding pinning + TLS name controls | PASS в проверенном профиле |
| 009.4 | policy fail-closed и API/unit tests | PASS в проверенном scope |
| 010.1 | SPIKE003 actual connector CA/name/no TLS; локальная сборка | PASS в проверенном профиле |
| 010.2 | SPIKE003 неверное имя/CA/expired и safe classification | PASS в проверенном профиле |
| 011.1 | runbook Uvicorn loopback и clean env | PASS |
| 011.2 | `docs/RELEASE-RUNBOOK.md` | PASS |

TASK-023a и TASK-023 ACCEPTED 02.12.2026 после подтверждённого запуска и независимого review; [DNS/IP](DNS_POLICY_PRODUCTION_RESULTS.md). TASK-023d принята в проверенном профиле после TLS proxy protocol controls; доказательство ограничено наблюдёнными потоками. TASK-024 ACCEPTED 02.12.2026: 30/30 PASS в указанном профиле, окончательный pytest 717 passed/21 skipped/2 warnings, отдельный live 22 passed; E2E/runbook/backup PASS. [Итоговый отчёт](release_acceptance/REPORT.md), [независимый review](release_acceptance/REVIEW.md). Оператор отвечает за защищённые локальные файлы, актуальный deployment preflight, администрирование audit hooks и отдельные backup ключа и БД; off-host носитель не добавлен как новое AC.
