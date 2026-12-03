# Независимый review DataFlow Manager v0.3

03.12.2026 · develop/v0.3 · baseline v0.2.0. Reviewer не реализовывал production-код, не запускал и не менял Docker/PostgreSQL. Применён engineering:code-review. Проверены спецификация, migration0003, metadata collector/worker/runner/domain/repository/service/API, main lifecycle integration, frontend metadata workspace/inspector/comparison/export и сохранённые evidence.

## Состояние заключения

**APPROVE — рекомендована техническая приёмка текущего v0.3 development build.** Финальные обязательные evidence сохранены и сверены с замороженным production-кодом. Открытых BLOCKER/MAJOR/MEDIUM замечаний в проверенном scope не осталось; AC20 может быть отмечен PASS на основании этого независимого review. Оценка UI владельцем и разрешение release tag остаются отдельными условиями выпуска; это заключение их не отменяет.

## Закрытые замечания промежуточного review

История воспроизведений — REVIEW-INTERIM.md. R01 canonical revision timestamps; R02 повторная отмена публикации; R03 повторная отмена/reap admission; R04 общий row budget; R05 literal pg_ schema prefix; R06 поиск исходных JSON scalar values; R07 exact FK lookup; R08 фиксация comparison selectors на время запроса — исправлены и перепроверены чтением текущего кода. R01 дополнительно сопоставлен с SourceRead serializer. R02/R03 покрыты независимыми pure regressions в test_review.py: повторные DELETE/shutdown, истинный success/failure commit, отмена во время spawn/read, удержание admission до reap, failed-reap quarantine и delayed-reap timeout с сохраняющимся cleanup owner.

Дополнительно закрыты no-child failed-spawn quarantine и main lifecycle isolation: ошибка metadata shutdown не прерывает Check supervisor shutdown/DB dispose/access-filter release. Последнее непосредственно проверено fake lifespan exercise: все три cleanup действия выполнены после metadata cleanup_failed. Live fixtures теперь transactional; guarded cleanup не прерывает независимые этапы, проверяет удаление owned rows/schemas, сохраняет реальные flags/errors. Внешний main-finally закрывает также pre-try Docker start failure path с identity attestation.

## Последние recovery и UI исправления

После первичной сверки финальных evidence дополнительно устранён job404 recovery edge. GET error прекращает polling и отображает явный retry/неподтверждённое состояние; job_not_found очищает только session job id и освобождает start. Это не утверждение об остановке backend; повторный POST по-прежнему защищён backend dedup. Terminal effect проверяет отсутствие error, совпадение job id/source и handled flag. Адресный frontend regression воспроизводит cached running →404 и восстановление действия.

Root Metadata tab сбрасывает active object через selectSnapshot; active highlight остаётся один. При смене snapshot отдельно сбрасываются schema/kind/search/page, Explorer offset также сбрасывается. Эти resets не закрывают поздно полученный schema dialog. Source DELETE warning честно указывает cascade сохранённых снимков и сохранность внешней PostgreSQL. Поведенческие unit/browser assertions этих сценариев присутствуют в последнем проходе.

Independent worker wall fence SIGALRM58s установлен до чтения stdin, с SIG_DFL и ITIMER_REAL: работает и при потере API parent, без Python callback, блокируемого libpq. Runner распознаёт signal exit как timeout; parent deadline/cleanup ownership сохранены. Реальный owned OS-process regression ускоряет только clock и подтверждает SIGALRM termination, без PostgreSQL и ожидания58s. Это POSIX-профиль проекта, не обещание hard-real-time ОС.

## Coverage, сравнение и права

`COVERAGE` считает только pg_catalog поддерживаемых relation/type kinds, не раскрывает имён скрытых объектов. Для существующей группы absence_proof допускается при all_visible и совпадении полного catalog count с реально собранными объектами. Отсутствие группы означает ноль строк того же поддерживаемого schema/kind. Обе проекции читают один REPEATABLE READ catalog snapshot; собранные объекты — subset той же группы. Concurrent grant/revoke не превращает недостающий объект в доказанное отсутствие: mismatch/невидимость сохраняет unknown. Неполные атрибуты дают columns_complete=false и unknown. Полнота пользовательских type details ограничена заявленным scope; сравнение не объявляется полным schema-equivalence или DDL synchronization.

Snapshot publication использует source row lock/revision recheck и не держит service UoW во время внешней сети. UPDATE snapshot запрещён DB trigger; runtime grants не требуют UPDATE. Retention20, отказ 21-го снимка, history/current deletion с fallback и source cascade подтверждены итоговым реальным PostgreSQL evidence; эти выводы не основаны только на чтении кода.

## Resource/security boundary

Worker отделён от Connection Check, credential material передаётся по stdin при очищенном окружении; fixed SQL использует bound schema/OID, TLS verify-full/pinned hostaddr/SCRAM и прежнюю network policy. Внешние SQL — только catalog projections; READ ONLY/search_path/timeouts заданы явно. Последняя правка local_limits задаёт SET LOCAL statement_timeout5s/lock_timeout2s внутри той же короткой служебной транзакции, включая source read и publication row-lock; старый Connection Check не меняется. Лимиты служебной БД отдельно от внешнего worker budget. Streaming collector использует regular cursor для BEGIN/SET и закрываемый named cursor для каждого SELECT, fetchmany(1), cumulative JSON transfer cap; enum array ограничен20001 и учитывается в row budget, text bound — UTF8bytes. Проверена локальная реализация psycopg ServerCursor.close: при failed transaction он не пытается выполнять CLOSE и не маскирует timeout.

Runner резервирует cleanup budget, при неподтверждённом reap закрывает admission и сохраняет reaper/slot ownership до реального завершения. Повторный cancel не отменяет reaper; no-child spawn failure не закрывает исправный runner. Не заявляется hard-real-time гарантия ОС или публичный сетевой deploy.

Host/Origin/Fetch Metadata guard охватывает новые endpoints. Repository/API проецируют разрешённые поля, ORM Source/credentials не сериализуются. Ответные модели новых API generic, но фактические ручные projections/input validation/client types проверены; это не найденная утечка и не новый критерий приёмки. Export default opt-in=false исключает sensitive fields; JSON/CSV/Markdown не выполняют SQL, CSV нейтрализует formula prefixes, frontend рендерит строки через React escaping. Output не содержит comments/definitions/driver exception text.

## Фактически проверенные evidence

- Reviewer выполнил текущие `uv --cache-dir .uv-cache run pytest tests/v03 -q`: **36 passed**, 1 deprecation warning. Инфраструктура этими тестами не запускается.
- `backend.xml`: tests771/failures0/errors0/skipped0; фактический scope по переданному command — `tests --ignore=tests/integration`, 2 warnings. Это не заявление о запуске opt-in suite в этом command. Отдельная live integration22 выполнена factory на новом0003 UUID-стенде; точная aggregate запись сохраняется в его operational registry.
- Финальный `live-results.json`: все19 фаз PASS, включая PG14/18 nonadmin collectors, production HTTP worker, catalog READ ONLY audit/Check noSQL, immutable trigger, refresh failure/current, running PATCH/DELETE race, cancellation/dedup/connection cleanup, quoted/global search, statement/deadline/reap, streaming/result limit, retention/history/current/cascade, offline repository, real metadata browser E2E, legacy console CRUD/Check browser regression и отдельный browser при stopped PG14 (сохранённые columns видны, source POST отсутствуют). Cleanup_errors=[]; owned schemas+rows removed/API stopped/PG14 stopped/PG18 exited. Reviewer независимо сверил SHA256 всех54 production-файлов с текущим деревом: совпадают.
- `preview-results.json`: все7 фаз PASS на предыдущем snapshot кода, cleanup_errors=[] и те же подтверждённые состояния cleanup. После узких UI/worker правок его hashes ожидаемо отличаются по5 файлам; этот artifact подтверждает preview/harness startup и cleanup, а не текущую runtime-регрессию. Последнюю подтверждает новый live run с совпадающими54 hashes. Fresh-per-run TLS ограничен зарегистрированным disposable stand; resource flock берётся до run. Неуспешный второй lock не входит в outer-finally остановки первого процесса.
- `frontend-results.json`: success=true,38 passed/0 failed/0 pending. Сохранённые frontend results не выдаются за отдельный запуск reviewer.
- `build.json`: deterministic double build/wheel static/sdist/installed HTTP PASS. Reviewer самостоятельно сверил текущие три frontend/dist SHA256 и соответствующие wheel assets с manifest версии0.3.0.dev0; дополнительно все33 Python-модуля wheel и текущего src совпадают с build manifest. Integrity artifact PASS: stable tags/accepted evidence/legacy security/backend dependencies/старые migrations сохранены, credential crosscheck0matches.
- Browser-summary: real backend, cross-source comparison, no page errors, scales100/125/150, themes light/dark, viewport1024–1920; no API mocks.

## Визуальная проверка

Reviewer фактически просмотрел все шесть contact sheets (light/dark ×100/125/150), дополнительно originals dark-150-responsive-1024, dark-125-columns, dark-150-comparison, dark-100-ddl. Диалоги и критические действия доступны; на большом scale длинные inspector pages используют вертикальную прокрутку, таблицы — горизонтальную. Дополнительно просмотрен финальный66-й screenshot offline-saved.png: сохранённые columns доступны при остановленном источнике. Наложений, блокирующих действия, не найдено. Оценку физического дисплея владельцем автоматизация не заменяет.

## Границы заключения

Финальные README, SPECIFICATION/API/RUNBOOK, tests/v03/REPORT и матрица сверены с результатами. Команды установки/сборки/loopback-запуска и isolated preview согласованы с сохранёнными build/HTTP/preview evidence; защищённая БД не мигрировалась. Повторный reviewer запуск tests/v03 после финальных правок:36 passed,1 deprecation warning. Полную регрессию и реальные стенды reviewer повторно не запускал; оценка их результата опирается на сохранённые artifacts, прочитанный harness и независимую проверку hash соответствия.

Техническая рекомендация относится к trusted local singleAPIworker/macOS/Python3.12/Chromium и проверенным PG14.17/18.6, visibility-limited metadata и заявленным caps. Это не гарантия полной реконструкции DDL, поддержки иных PostgreSQL/браузеров или hard-real-time ОС. Owner UI acceptance/tag остаются отдельным gate. Никаких commit/push/tag/publication этот review не выполняет и не разрешает автоматически.
