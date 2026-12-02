# DataFlow Manager v0.1.0 — финальная приёмка 02.12.2026

**TASK-023a ACCEPTED · TASK-023 ACCEPTED · TASK-024 ACCEPTED.** v0.1 готова к релизу в проверенном доверенном локальном окружении. [Матрица 30/30 AC](../RELEASE_AC_MATRIX.md), [независимый review](REVIEW.md). Публикация, commit и push не выполнялись.

## Сетевые испытания TASK-023a

| Сценарий | Фактическое поведение | Итог |
|---|---|---|
| Mixed A/AAAA | `127.0.0.1` + `::1` при разрешённом только IPv4 → network_policy_denied; 0 connect, никакого выбора разрешённой части/fallback | PASS |
| DNS rebinding | первый resolver ответ `127.0.0.1`, последующий настроен на `::1`; вызов ровно один, реальный connect только pinned `127.0.0.1` | PASS |
| TLS при pinning | matching исходное имя + доверенный CA достигают StartupMessage; wrong-name с тем же сертификатом — EOF до Startup, без fallback | PASS |
| IPv4-mapped IPv6 | разрешённый mapped канонизирован к IPv4; исключающий IPv4 CIDR и mixed-mapped полностью запрещают connect; literal также проверен | PASS |
| Политика/литералы | unlisted host/port, empty applicable policy, literal IPv6 и mapped deny: 0 connect; IPv4/mapped permit достигают TLS peer | PASS |

Всего **14 случаев**, адресный pytest **1 passed in 13.88s**. [Сценарии/PID/адреса/результаты/cleanup](dns_evidence.json), [pytest](dns.log), [подробный DNS отчёт](../DNS_POLICY_PRODUCTION_RESULTS.md).

Наблюдение не сводится к mock connect или предполагаемому hostaddr: C interposition вызывает настоящий libc connect и фиксирует PID/назначение/rc/errno. `EINPROGRESS` подтверждается реальным accepted TCP socket и TLS Startup положительного контроля. Constructor observer проверен в каждом admitted worker, включая отрицательные случаи; проверены все перехваченные connect. Подключения происходят только к контролируемому loopback. Наблюдение process-scoped под macOS/dyld; resolver контролируется на Python boundary, а не системным DNS-сервером. Числовой getaddrinfo pinned IP допустим, символический повтор запрещён. Разрешённый synthetic peer намеренно отклоняет auth; успешный PostgreSQL check доказывается отдельным E2E.

## Регрессия и реальные испытания

| Проверка | Итог | Evidence |
|---|---|---|
| Окончательный полный pytest вне sandbox | **717 passed, 21 skipped, 2 warnings**, 64,73 с; 0 failed/errors | [log](final_offline.log), [JUnit](final_offline.xml) |
| Отдельная opt-in PG18 integration | **22 passed, 1 warning** | [live summary](live_summary.json), [attempt2](live_attempt2.json) |
| Real production HTTP E2E PG18→PG14 TLS/SCRAM | PASS; success/wrong password/PATCH/no SQL; первый check **0,067 с** | [post-fix live](live_results.json) |
| Runbook | PASS: identity/preflight/owner-only secret sources/loopback/CRUD/restart/refused DB/health/shutdown | [live summary](live_summary.json) |
| Synthetic backup/restore | PASS: custom dump, ключ отдельно, revision/decrypt, restored HTTP CRUD/check, UUID restore DB удалена | [post-fix live](live_results.json) |
| Fresh TLS и bootstrap readiness tests | 4 passed; включены в окончательные 717 | `tests/unit/test_release_tls_fixture.py` |

Команда окончательной регрессии:

```bash
.venv/bin/python -m pytest -q --tb=short --junitxml=tests/release_acceptance/final_offline.xml
```

Запуск выполнен разрешённым механизмом вне sandbox с loopback/process access. Все 21 skipped — opt-in integration без разрешающего environment; их live-сценарии выполнены отдельно с full identity gate. Driver: `tests/release_acceptance/run_live_acceptance.py`; перед live запуском attest только собственный e401, динамический loopback endpoint и SQL identity. Integration/runbook от успешной attempt2 применимы: последующее исправление касалось bootstrap PG14 в E2E/backup, повторённых после него.

Две warnings обычного прогона — Starlette/httpx deprecation и Alembic path_separator deprecation; одна live warning — Starlette/httpx. Это не пропущенные критерии безопасности. Новые зависимости не добавлены. [Точные версии](runtime.json), [102 durable SHA256](tested_files_sha256.json), [исходные production hashes](production_baseline.json). Все 23 production Python-файла неизменны относительно начала цикла. Две автоматически созданные временные launcher/sitecustomize записи исключены из durable manifest с сохранением [коррекции](manifest_correction.json); durable drift отсутствует.

## Причины прежних отказов

Исторический 697/11/21 raw traceback недоступен. Повтор на текущих файлах воспроизвёл те же 11 test identities: **702 passed / 11 failed / 21 skipped**. Для каждого сохранена [классификация](failure_classification.json) и [sandbox XML](sandbox.xml).

| Тест | Причина sandbox отказа | Дополнительное уточнение вне sandbox |
|---|---|---|
| `tests.test_sources_access_log::test_real_uvicorn_access_log_redacts_request_targets` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_production_dns_connect_observation::test_production_policy_connects_observed_by_dyld` | запрещён loopback bind | baseline пересёк изменение формата observer; исправлена согласованная fixture, итог DNS14 PASS |
| `tests.unit.test_ready_supervisor::test_stalled_target_deadline_closes_socket_and_reaps_worker` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_ready_supervisor::test_stalled_cancel_forces_real_group_cleanup_before_deadline` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_ready_supervisor_network_hangs::test_production_worker_authentication_hang_closes_tls_peer` | запрещён loopback bind | истёкший TLS cert не допускал SCRAM; свежая fixture, адресный и финальный повтор PASS |
| `tests.unit.test_ready_supervisor_network_hangs::test_production_worker_tcp_backlog_hang_reaped` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_recovery_lifecycle_live::test_owned_recovery_and_external_restart[slow_cleanup]` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_recovery_lifecycle_live::test_owned_recovery_and_external_restart[recovery_budget_exhausted]` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_supervisor_process_security::test_supervisor_children_do_not_inherit_sensitive_environment_or_arguments` | запрещён ps | PASS вне sandbox |
| `tests.unit.test_supervisor_process_security::test_active_worker_crash_does_not_leak_payload` | запрещён loopback bind | PASS вне sandbox |
| `tests.unit.test_supervisor_process_security::test_active_payload_stays_out_of_child_arguments_and_environment` | запрещён loopback bind | PASS вне sandbox |

Были выявлены дополнительные дефекты тестовой инфраструктуры: overly strict assertion на numeric getaddrinfo ([сохранён первый DNS attempt](dns_attempt1.json)) и гонка старта PG14 (открытый TCP до готовности PostgreSQL, [live attempt1](live_attempt1.json)). Вместо TCP-пробы bootstrap теперь требует собственный postmaster PID и pg_isready exit 0. Production retries не добавлялись. После исправлений повторены затронутые live-проверки и весь pytest; ни один тест не исключался ради успешного результата. Sandbox-ограничение не объявляется единственной причиной всех elevated исходов.

## Cleanup и ресурсы

До повтора установлен текущий статус ранее прерванного запуска: тестовых Python/PostgreSQL-процессов и partial DNS каталогов не найдено, registered PG18 остановлены; [preflight](interrupted_run_preflight.json). Это не утверждение о том, стартовал ли исторический прерванный процесс.

DNS tests проверяют отсутствие worker/replenishment/launcher/anchor и принадлежащих групп после каждого случая, закрытие обоих listeners и повторный bind их порта. Live harness подтверждает shutdown собственных процессов, удаление своих source rows и временной restore DB. Synthetic backup/key/evidence оставлены в owner-only test directory. Финальный независимый scan: Python/PostgreSQL-процессы отсутствуют; DNS partial directories отсутствуют; listeners 50939/56641/50615 отсутствуют. [Integrity/cleanup](final_integrity_cleanup.json).

PG18 e401 full ID `413a0ab17cb04c27ce971872d59764ab3db700cdd44b885be24a215f0b501aca` возвращён в `exited`, PG14 в `stopped`. [Реестр](resource_inventory.json) обновлён после динамического переназначения loopback порта; последний — 50939, перед повтором необходима новая attestation. Protected 127.0.0.1:5432, dataflow_pgdata, TASK-004, чужие данные/credentials не изменялись. Чужие процессы не завершались.

## Итоговая приёмка и запуск

Независимый reviewer одобрил TASK-023a по окончательному коду/14 evidence, TASK-023 по всем четырём принятым детям и TASK-024 по 30 AC/DoD, регрессии и live evidence. [Review](REVIEW.md). Существующие достаточные TLS/deadline/recovery/concurrency/no-SQL evidence сохранены; production не менялся, поэтому без основания не повторялись. B11 фиксирует существующий scope PRD/ADR и текущего запроса владельца; новые требования не добавлены.

Настройка служебной БД, миграций, ключа, CA и allowlist — [runbook](../../docs/RELEASE-RUNBOOK.md). После настройки:

```bash
uv sync --locked
uv run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Чистая установка подтверждена прежним принятым runbook evidence; зависимости/lock/build configuration в этом цикле не менялись. Новый runbook live-прогон подтвердил применимость инструкции. Тестовые stands оставлены остановленными, API автоматически не развёрнут.

Граница: доверенная локальная среда без auth; same-UID/privileged процессы и внешние collectors вне модели, защищённые каталоги/CA/секреты/audit и раздельный backup ключа и БД обеспечивает оператор. Проверен macOS 15.7.3 x86_64/Python3.12.6/psycopg3.3.8/libpq18.0.6/служебная PG18.6/target PG14.17. Другие сборки автоматически не приняты. Нет hard-real-time, RPS/CRUD SLA и off-host backup гарантий. `/health` — liveness, не readiness. Исполнение ETL/UI/публичный deploy вне v0.1.

Актуальная точка продолжения: [PROJECT_HANDOFF.md](../../PROJECT_HANDOFF.md); [NEXT_CHAT_PROMPT.md](../../NEXT_CHAT_PROMPT.md). Блокирующих незавершённых критериев в согласованном scope нет.

## Релизная финализация

v0.1.0 — ACCEPTED / READY FOR RELEASE. [Release notes](../../RELEASE_NOTES.md). Результаты приёмки выше относятся к испытанному снимку до документальной финализации. Production-код не менялся; description в pyproject и документы уточнены без изменения версии/зависимостей. Исторический tested_files_sha256.json не переписан под новые описательные метаданные. Публичные логи/XML/JSON санитизированы; локальные исходники evidence сохранены отдельно. Operational registry исключён из релиза, ссылки ведут на переносимый resource_inventory.json. Полная приёмка не повторялась.
