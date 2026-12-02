# DataFlow Manager v0.1.0 — актуальный checkpoint

**DataFlow Manager v0.1.0 — RELEASED LOCALLY.** Локальный release commit и аннотированный tag `v0.1.0` фиксируют принятый снимок. Push и публикация не выполнялись.
Обновлено 02.12.2026. **TASK-023a / TASK-023 / TASK-024 ACCEPTED. v0.1 готова к релизу в проверенном локальном профиле.** Техническая приёмка выполнена по запросу владельца FINAL RELEASE ACCEPTANCE. После отдельного разрешения владельца выполнена локальная Git-фиксация; push и публикация не выполнялись.

## Итог и доказательства

- [30/30 AC PASS](tests/RELEASE_AC_MATRIX.md), [итоговый отчёт](tests/release_acceptance/REPORT.md), [независимый review](tests/release_acceptance/REVIEW.md).
- Frozen regression вне sandbox: **717 passed, 21 skipped, 2 warnings**, 64,73 с. Все 21 skip — opt-in integration; отдельно **22 passed, 1 warning**. [Offline log/XML](tests/release_acceptance/final_offline.log), [live summary](tests/release_acceptance/live_summary.json).
- [DNS/IP](tests/DNS_POLICY_PRODUCTION_RESULTS.md): 14 сценариев mixed/rebinding/mapped/literals/нет политики/host/port; реальные libc connect и loopback TCP/TLS positive controls, observer PID каждого production worker, matching/wrong TLS name и cleanup. Все PASS; [JSON](tests/release_acceptance/dns_evidence.json). Область: controlled Python resolver и process-scoped dyld, не системный DNS/kernel-wide capture.
- Real HTTP E2E PG18→PG14 TLS/SCRAM, success/wrong-password/PATCH/no-SQL — PASS, первая проверка 0,067 с. Runbook и synthetic backup/restore — PASS. [Live summary](tests/release_acceptance/live_summary.json).
- Независимый reviewer не реализовывал изменения, проверил 30 AC, DNS14, offline XML/live evidence и production hashes; блокирующих замечаний в scope нет.

## Изменения и прежние отказы

Production-код не менялся в цикле приёмки: все 23 SHA256 совпали. Усилены DNS fixture/C observer; тестовые TLS сертификаты теперь свежие временные; E2E/backup bootstrap ждёт собственный postmaster PID и pg_isready, не просто открытый TCP. Production retries не добавлялись, зависимости не менялись.

Прежние 11 sandbox failed воспроизведены с PermissionError bind/ps (702 passed/11 failed/21 skipped). Вне sandbox выявлены дополнительно: пересечение изменения формата test observer с baseline запуском и истёкший TLS cert auth-hang fixture. Исправлены assertions numeric getaddrinfo и fixture TLS; выявленная гонка старта PG14 устранена в harness. Все промежуточные отрицательные результаты сохранены; [классификация](tests/release_acceptance/failure_classification.json). Окончательная регрессия успешна.

## Ресурсы и восстановление

Тестовые PG18 e401 и PG14 остановлены, процессы/группы/listeners освобождены; [финальная проверка](tests/release_acceptance/final_integrity_cleanup.json). e401 [реестр](tests/release_acceptance/resource_inventory.json), full container ID заканчивается `501aca`; последний endpoint 127.0.0.1:50939, IP 172.20.0.2. Docker назначает порт динамически: перед повтором обязательно заново attest full ID/labels/image/volume/network/loopback port, обновить реестр только собственных ресурсов и проверить SQL identity существующим gate. Состояние `exited` не означает работающую БД. Старые [835](tests/release_acceptance/resource_inventory.json) и [f0](tests/release_acceptance/resource_inventory.json) сохранены и не запускались.

Старый синтетический PG14 server.pem истёк 26.11.2026; его и конфигурацию не меняли. Harness использует owner-only UUID TLS каталоги с postgres -c overrides. Синтетические backups/ключи/журналы сохранены в owner-only private test directory, значения не выводить. Временная restore UUID БД удалена. Защищённые PostgreSQL 127.0.0.1:5432, volume dataflow_pgdata, TASK-004, чужие данные и административные credentials не изменялись.

## Граница выпуска и следующий шаг

Проверен macOS 15.7.3 x86_64 / Python 3.12.6 / psycopg 3.3.8 / libpq 18.0.6, служебная PG18.6 и target PG14.17. B11 фиксирует существующий scope: доверенная локальная среда, loopback без auth, без CRUD RPS/SLA; B03/B09 задают бюджеты проверки/восстановления без hard-real-time гарантии. Другие сборки/ОС автоматически не приняты. Защищённые файлы/CA/ключи/collector/audit и раздельный backup ключа и БД — ответственность оператора; same-UID/privileged процессы вне модели. /health не readiness. ETL и UI вне v0.1.

Запуск и настройка — [runbook](docs/RELEASE-RUNBOOK.md), [README](README.md). Приёмочные блокеры закрыты; дальнейшие действия только по новой задаче владельца. Сохранять локальные исключённые материалы. До release commit исходный HEAD был 93a3c48; принятый снимок теперь определяется аннотированным tag `v0.1.0`. Последующие commit/push и destructive Git operations не выполнять без отдельной задачи/разрешения.

Исторические результаты принятой приёмки 023b/c/d, SPIKE-001 и resource constraints сохранены в [предыдущей контрольной точке](tests/release_acceptance/checkpoint_before_acceptance.md) и исходных evidence; повторять достаточные проверки без изменений не требуется. [Промпт до приёмки](tests/release_acceptance/prompt_before_acceptance.md) — история, не текущие инструкции.

## Финализация v0.1.0

Состояние: **RELEASED LOCALLY**; техническая приёмка ACCEPTED сохраняется. [Release notes](RELEASE_NOTES.md), [changelog](CHANGELOG.md), [точный состав commit](tests/release_acceptance/release_files.txt), [проверка релизного состава](tests/release_acceptance/release_finalization.json). Release commit и аннотированный tag `v0.1.0` созданы по явному разрешению владельца; push не выполнялся. Подготовительный audit JSON ниже отражает состояние до локальной фиксации. Production и зависимости сохранены; итоговая приёмка не повторялась.

Ссылки на реестры выше ведут на переносимый resource inventory. Реальные absolute-path реестры оставлены локально и исключены из релиза; для повторного live запуска используйте локальный реестр после новой attestation. Исторические данные не разрешают запуск на старом порту вслепую. Публичные evidence санитизированы, исходные локальные копии сохранены в игнорируемом owner-only `tests/release_acceptance/.local-originals/`.

Локальная фиксация завершена на ветке `master`. Идентификатор принятого release commit: `git rev-parse v0.1.0^{commit}`. Повторный release commit/tag не требуется. Подготовка следующей версии возможна только по новой задаче; работа над v0.2 не начата.
