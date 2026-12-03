# v0.2.0 — локальный релиз, 03.12.2026

Владелец принял DataOps Console и улучшения масштаба/читаемости, разрешил локальную фиксацию v0.2.0 и автономную разработку v0.3. Повторно выполнены frontend regression: 33 passed и production build: PASS. Прежние backend/live/browser evidence сохранены; backend не менялся. Версии Python package, API и frontend согласованы: 0.2.0. Локальный аннотированный tag v0.2.0 фиксирует этот выпуск; push и публикация в этом цикле запрещены. Следующий шаг — develop/v0.3, Metadata Management по docs/v0.3. Исторические ограничения ниже заменены текущим распоряжением владельца.

---

# GitHub delivery — 03.12.2026

Владелец прямо распорядился: «Добавь изменения в github». Разрешены обычный commit и push текущих изменений в develop/v0.2 на origin (TruenameX/DataFlow-Manager). Это доставка ветки разработки, не выпуск релиза: master и tag v0.1.0 сохраняются, release tag v0.2.0 и публикация релиза не выполняются. Повторная визуальная проверка владельцем остаётся release gate. Это разрешение заменяет прежний запрет commit/push только для указанной доставки. Фактический commit и remote state определяются Git history/status.

Проверено перед фиксацией: текущие frontend/backend hashes совпали с сохранённым UI evidence; frontend33 passed и build/E2E PASS — ранее выполненные проверки, в этом Git-only цикле тесты не повторялись. git diff --check PASS; secret scan и cross-check26 локальных runtime credential values не нашли совпадений в отправляемых файлах. Игнорируемые credentials, private logs/reports, node_modules, браузеры и build artifacts в commit не входят. Screenshots и санитизированные evidence включены.

# UI Scaling & Readability — готово к визуальной проверке владельцем

**IMPLEMENTED / VERIFIED — OWNER VISUAL REVIEW PENDING.** Дизайн DataOps Console сохранён. До повторной визуальной проверки владельцем не выполнять release commit/tag/push; v0.3 не начинать.

Результат: базовые text16/aux14/table15, headings28/20; icons22/nav24; button40/input42/tab40; table row token46 (actual47); header56/activity60/status36. Scale90/100/110/125/150 default100 + quick125; density compact/standard/comfortable независимо. Legacy preferences сохраняются, отсутствующий scale100. Rem/tokens без transform:scale и без device-specific rules, browser zoom не блокируется.

Проверено: frontend33 passed, production strict TS/Vite build PASS, wheel static match. Реальный CRUD/check PG18/PG14 TLS при125% PASS; all5scales, reload/fresh context, density independence, pointer Explorer/Output, keyboard, tooltip PASS. Full matrix288 principal screenshots (8screens×2themes×3scales×6viewport) просмотрена через12contact sheets + оригиналы laptop125/narrow150/dialog/Output; DPR2 дополнительно. Targeted menu lower-edge test выявил перекрытие toggle — исправлено flip-up, повтор PASS. Всего291 дополнительных PNG,4before samples. Галерея tests/ui_scaling/index.html, отчёт REPORT.md, измерения visual-summary.json, frontend-results/build/integrity/live_results/full-matrix-live-results.json.

Backend/API/dependencies не изменены:27 source/config/lock hashes совпадают с baseline. Полная backend acceptance не повторялась; прежние tests/v02 evidence сохранены. После последнего прогона PG18 exited/PG14 stopped, собственные API/workers/browser и source rows очищены. PG5432/dataflow_pgdata/TASK004 не использовались. Raw diagnostics owner-only в прежнем private stand directory.

Запуск: uv --cache-dir .uv-cache run python scripts/build_release.py, затем uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000 (см. docs/v0.2/RUNBOOK.md). В UI: Настройки → Внешний вид → Установить125%. Если API уже работает, после сборки достаточно обновить страницу. Физический MacBook/display comfort оценивает владелец; автоматизация использовала CSS viewports и эмуляцию DPR2.

Следующий шаг: визуальная проверка владельцем на его MacBook. Без неё никакой Git release. Точная спецификация UX/design — docs/v0.2/UI-SCALING.md и SPECIFICATION.md. Текущая ветка develop/v0.2; tagv0.1.0/3da93cf сохранён. Все старые checkpoints ниже — история до этой поправки.

## История

# UI Scaling & Readability — активная поправка v0.2

Владелец принял концепцию Console и запросил увеличение читаемости перед release commit. Backend/API/палитра/навигация не меняются. Текущий статус: IMPLEMENTED / VISUAL VALIDATION. Release commit/tag/push запрещены до повторной визуальной проверки владельцем; v0.3 не начинать.

Сделано: rem/design tokens; body16/aux14/table15/h1 28/h2 20; icons22/nav24; button40/input42/row46/tab40; header56/activity60/status36. Scale90/100/110/125/150 default100, quick125; density compact/standard/comfortable независимо от scale; legacy preferences merge с default100. Панели сохраняют logical baseline units, pointer delta делится на rem factor; responsive effective CSS viewport, native dialog scroll, table scroll/sticky actions. Custom portal tooltips масштабируются.

Frontend regression33passed; production build PASS. Первый real UI E2E PASS сCRUD/check при125%,288screen matrix+HiDPI2, backend PG18 exited/PG14 stopped. После осмотра исправлены пропорции Header brand и ellipsis/full tooltip source names. Второй UI E2E выполняется сactual pixel metrics, fresh-context preferences,90/110 иpointer Output. Evidence только tests/ui_scaling (прежний tests/v02 не перезаписывается). Backend source hashes поtests/ui_scaling/backend-baseline.json совпадают; полная backend acceptance не повторялась.

Следующий шаг: дождаться UI E2E, просмотреть contact sheets/оригиналы обеих тем100/125/150 на6viewport, зафиксировать measured sizes/report, обновить UX/design/CHANGELOG. Передать владельцу gallery «до/после», не выполнять Git release.

## История до поправки UI

# DataFlow Manager v0.2 — финальный checkpoint

**ACCEPTED / READY FOR LOCAL RELEASE · 15/15 PASS · independent APPROVE.** B01–B06 завершены на develop/v0.2. Commit/tag v0.2, push и публикация не выполнялись; v0.1.0/3da93cf9290b9f3a3ea47392a6689b689350d003 и принятые evidence byte-for-byte сохранены.

- Backend:736 passed,21 opt-in skipped,2 warnings; отдельно live integration 22 passed.
- Frontend:28 passed, в том числе независимые review regressions6, creation shortcut и native macOS Dead-key/physical KeyN.
- Real browser E2E PASS: FastAPI/PG18.6/PG14.17 TLS/SCRAM, CRUD, password/refusal, policy denied, settings reload, tabs/dirty/delete cancel, search/filter/sort, keyboard/pointer panels/output, Host/Origin. Финальный повтор после физического KeyN завершён PASS (live_results.json); PG18 exited/PG14 stopped.
-56 основных PNG +8 contact sheets, обе темы и4 viewport; фактически просмотрены, blocking visual defects отсутствуют. Галерея tests/v02/screenshots/index.html. Loaded catalogue дождался данных.
- Clean npm ci/audit0; uv sync --locked; double build идентичен; wheel static и installed HTTP smoke/sdist checks PASS; точные production8000/dev5173 proxy smoke PASS. dist содержит wheel и sdist0.2.0; Node 24 только build/dev tools, runtime один FastAPI.

Итог: tests/v02/REPORT.md, ACCEPTANCE.md, REVIEW.md, SECURITY.md, build.json, runbook.json, frontend-results.json, backend.xml, integration-summary.json, live_results.json, integrity.json. Run commands: docs/v0.2/RUNBOOK.md и README.md. Решения: docs/v0.2/SPECIFICATION.md. Точный состав: tests/v02/changed-files.txt.

Ресурсы: docs/v0.2/RESOURCES.md/resource-final.json. Только зарегистрированные disposable e401 PG18 и PG14 fixture, fresh UUID TLS overrides; после прогона PG18 exited/PG14 stopped. Protected PG5432/dataflow_pgdata/TASK004 не использовались. Raw diagnostics и full audit private owner-only; browser own UUID rows очищает per-run ledger/finally. Публичный v0.1 ledger сохранён, v0.2 probes отдельным explicit profile.

Ограничения: trusted local macOS 15.7.3/Python 3.12.6/Chromium; без public deployment/auth/multi-user/ETL/SQL/metadata/monitoring/server check history/mobile editor. /health только liveness. API classifier может вернуть unknown_error для неверного пароля; PATCH selected fields last-write без ETag. Browser memory erasure не обещается. Open acceptance blockers отсутствуют.

Следующий шаг: отдельное решение владельца о локальном Git release commit/tag v0.2. Автоматически не commit/push/publish и не начинать v0.3. Сохранять локальные private resources. Исторические checkpoints ниже не меняют текущий итог.

## История контрольных точек

# v0.2 — текущая контрольная точка

Ветка develop/v0.2, baseline v0.1.0/3da93cf. B01–B05 реализованы; B06 завершает финальные проверки. Реальный browser E2E PASS с PG18/PG14 TLS, 56 screenshots просмотрены разработчиком и независимым reviewer; код APPROVE, R1–R5 исправлены. Clean npm ci PASS/audit0; frontend25 passed; double production assets build идентичен; wheel содержит static и прошёл installed HTTP smoke; production8000/dev5173 proxy smoke PASS. Evidence: tests/v02/build.json, runbook.json, live_results.json, REVIEW.md, ACCEPTANCE.md. Повторная финальная backend regression и integration/E2E выполняются после packaging/version metadata; не объявлять окончательную приёмку до их результата.

v0.1 tag и tests/release_acceptance immutable. Дописанный runtime integration ledger сохранён целиком owner-only в private stand dir, delta отдельно tests/v02/task005_ledger_*.jsonl; публичные bytes v0.1 восстановлены. Последующие runs используют явный DFM_TEST_LEDGER_PROFILE=v02. Ресурсы и cleanup: docs/v0.2/RESOURCES.md. PG18/PG14 после последнего E2E остановлены. Commit/push/publish не выполнять.

Следующий шаг: дождаться финальной regression, выполнить tests/v02/run_live.py integration e2e, проверить final build/evidence hash и получить независимый итоговый review; обновить acceptance/changelog/release notes.

## Историческая контрольная точка v0.1.0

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

# v0.2 — активная разработка
Новый запрос владельца разрешает B01–B06, зависимости, frontend, backend security, изолированные ресурсы и независимый review без промежуточного согласования. Ветка develop/v0.2 создана от 3da93cf; tag v0.1.0 сохранён. Нормативный scope и матрица: docs/v0.2/SPECIFICATION.md. B01 IN PROGRESS, B02–B06 TODO. Новые тесты ещё не запускались; новые ресурсы ещё не создавались. Следующий шаг: установить frontend exact dependencies и реализовать shell/API.

## v0.2 checkpoint B01–B04, 02.12.2026
Реализация оболочки, design tokens/light/dark/system, strict TS API, CRUD/form/Explorer/catalog/detail, explicit check/session output, tabs/panels/preferences/Dashboard/shortcuts создана. B01–B04 IMPLEMENTED, итоговая acceptance ещё открыта. React 19.3.1, Vite 8.4.1, Query 5.108.4; exact npm lock. Vitest 3 заменён 5.1.2 по audit, audit 0 vulnerabilities; Node 24 установлен только внутри frontend. CSS/native dialog вместо Tailwind/Radix, простой native table вместо TanStack Table (без лишних зависимостей). Backend зависимости не менялись.

B05 IMPLEMENTED: LocalBrowserSecurity ASGI middleware (loopback Host, exact Origin, Sec-Fetch-Site, CSP/security headers), известные SPA маршруты из frontend/dist без перехвата API/health/assets. Tests используют loopback Host вместо testserver без test-only production исключений.

Проверено: production build PASS; frontend 16 passed; backend boundary+HTTP 49 passed; полная регрессия вне sandbox 736 passed/21 opt-in skipped/2 warnings, tests/v02/backend.xml. Sandbox baseline: 724 pass/12 fail (11 bind/process permission + 1 testserver, исправлен). Независимый reviewer выполняет code review; выявленные 3 потери dirty form исправляются/перепроверяются. B06 IN PROGRESS.

Ресурсы: существующий PG18 e401 повторно attest/start для isolated integration (harness tests/v02/run_live.py); защищённые ресурсы не меняются. Chromium скачивается в игнорируемый frontend/.browsers. Новые screenshots/E2E пока не получены. Raw browser reports private/ignored. Следующий шаг: закончить frontend тесты после review fixes, live integration и browser_harness с реальным PG14, просмотреть screenshots и исправить дефекты.

## B06 packaging/runbook checkpoint
Clean npm ci выполнился успешно (132 packages, audit0). Новый frontend suite25 passed (включая review5), report tests/v02/frontend-results.json. Build validation PASS: scripts/verify_release.py проверил два одинаковых asset manifests, wheel static match, installed-wheel HTTP SPA/health/API, отсутствие cache/secrets в sdist. tests/v02/build.json. Реальные documented production8000/dev5173 proxy smoke PASS, owned process groups закрыты (runbook.json). Backend lock diff: только project0.1→0.2. Финальная regression сейчас выполняется; далее final live integration+E2E (последняя успешная версия до дополнительного policy/pointer/output coverage уже PASS). Новые frontend tests дополняют обязательные сценарии, не меняют acceptance criteria.
