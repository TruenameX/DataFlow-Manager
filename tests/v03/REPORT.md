# DataFlow Manager v0.3 — техническая валидация

**M01–M07 технически приняты:20/20 AC PASS, independent APPROVE.** Новый интерфейс передаётся на оценку владельцу; v0.3.0 tag/push/publication не выполнялись. Baseline v0.2.0 локально зафиксирован commit3b5dd46 и annotated tag; v0.1.0/3da93cf сохранён.

## Реализованный продукт

Отдельный metadata engine использует фиксированные catalog queries PG14/18 в REPEATABLE READ READ ONLY, без пользовательских записей и SQL пользователя. Isolated one-shot worker сохраняет Fernet/policy/pinned hostaddr/verify-full/SCRAM/clean environment. Его admission/deadline/statement/lock/CPU/FD/result caps и независимый SIGALRM58s при потере API-родителя и cancellation/reap отделены от неизменённого no-SQL Connection Check. Server-side cursors fetchmany(1) и byte/enum limits ограничивают накопление больших результатов. Локальные metadata SQL также ограничены statement5s/lock2s.

Снимки сохраняются атомарно под source row lock с повторной revision check, DB UPDATE trigger обеспечивает неизменяемость. Current/history/stale/manual retention20/delete/cascade доступны через repository/API. Ошибка, недоступность, лимит или конкурентный PATCH/DELETE не заменяют прежний успешный current. Jobs наблюдаемы/cancellable, session-local, без raw driver diagnostics/credential payload.

Metadata section использует прежнюю оболочку, навигацию, темы/scale/density/tabs/panels. Lazy Explorer и Inspector читают repository; открытие веток не подключается к источнику. Columns/Keys/Constraints/Indexes/FK/Definition, явно generated incomplete DDL, snapshot/object comparison, scoped global/object search и безопасный export реализованы. Source/configuration credentials в snapshot не записываются; потенциально чувствительные comments/default/definitions исключены из export по умолчанию.

## Фактические проверки

- Unit/domain/API/cancellation review suite:36passed после streaming UTF8/enum caps. Финальная общая backend-регрессия:771passed/2warnings/0skip за66.45s, backend.xml; tests/integration явно исключены и проверены отдельно.
- Отдельная реальная прежняя repository/API integration на новом UUID PG18 со свежей миграцией0003:22passed. Factory aggregate проверен независимо; старый e401 stand не изменялся.
- Frontend:38passed/0failed (включая recovery job404 после restart API), frontend-results.json; strict TypeScript/Vite production build PASS.
- Real collector PG14.17 иPG18.6 под **nonadmin** roles, одинаковые имена разных схем, quoted/Unicode/backslash и case, составные PK/FK/unique/check/expression index, identity/generated/default/comments, enum/domain/composite, views/matviews/partitioned tables/sequences; скрытая таблица отфильтрована. Query audit read-only/no user rows; Check no SQL. Native result assertions в live.py, aggregate live-results.json.
- Real HTTP workers обеих версий, immutable DB trigger, snapshot added/removed/modified comparison с scoped visibility proof, wrong-password update failure/previous current/stale, real in-flight PATCH/DELETE, cancel/repeated cancel/dedup/connection cleanup, statement-lock timeout/hard deadline, oversized catalog comment/result limit и сохранение current; offline repository и отдельный browser-просмотр при выключенном PG14 (persistedColumnVisible=true, sourceRequests=0). Runtime credentials не печатаются.
- Retention20/21st refusal, history deletion/current fallback и source CASCADE проверены с реально сохранёнными snapshot rows из уже полученного PG18 payload, без20 ненужных network collections.
- Real Browser E2E (legacyCRUD/Check +Metadata,2tests/no skips; отдельноoffline probe): explicit schema collection, lazy tree without source requests, search/filter, object tabs/no duplicates, Inspector/FK, snapshot/object cross-source compare, safe/sensitive export, UI preferences/keyboard/storage.66 PNG:10metadata screens×2themes×3scales+5responsive;1440×900 и1024/1280/1536/1792/1920 CSS widths. Gallery index.html, browser-summary.json. Не подменяет физическую оценку Retina владельцем.
- Reproducible2frontend builds, embedded static/wheel/sdist и installed wheel HTTP smoke:build.json. Последняя сборка дополнительно сверяет каждый Python module wheel с текущим src. Это development build, не опубликованный release.
- Документированный isolated preview прошёл --preview-smoke:preview-results.json, после остановки fixtures/source rows/API/PG14/новыйPG18 очищены. Preview не использует защищённую БД.

## Визуальный и независимый review

Фактически просмотрены6contact sheets всех60principal screenshots и originals laptop125%, narrow150%, columns/dialog/DDL. Найдены и исправлены table flex collapse/overlap при125%, повторное открытие обработаннойschema-dialog после возвратаSettings и checkbox alignment. Все66PNG сохраняются в галерее. Reviewer также просмотрел6sheets+4originals. Blocking visual defects в просмотренном scope не выявлены.

Промежуточный REQUEST CHANGES сохранён в REVIEW-INTERIM.md. R01–08 (timestamp, repeated cancellation publication/reap, row budget, pg_ wildcard, quoted search, exact FK lookup, late comparison) исправлены. Независимые6 lifecycle regressions в test_review.py фактическиPASS; delayed reap закрывает admission и удерживает ownership до reap. Финальный verdict — REVIEW.md: APPROVE, новых блокирующих замечаний нет; AC20 PASS.

## Ресурсы и границы

[resources.json](resources.json), [stand-reference.json](stand-reference.json), [stand-final-state.json](stand-final-state.json). Новый PG18 a951…8255 создан только дляv0.3. PG14 прежний disposable fixture стартовал с fresh TLS overrides. UUID schemas/role/source rows/snapshots удалены; PG18exited/PG14stopped/APIstopped, cleanup_errors[]. Raw browser/DB diagnostics owner-only в игнорируемом .pg18_<UUID>; trace/video/failure screenshot off. Protected PG5432/dataflow_pgdata/TASK004/старые credentials и чужие процессы не использовались.

Полнота: visibility-limited каталоги, scoped absence_proof только при полном catalog coverage/count match; unknown при неподтверждённом отсутствии/неполных атрибутах. Пользовательские типы — доступные сведения, без обещания полного pg_dump. Generated DDL не исходный CREATE и не execution feature. Jobs не долговременная история; retention ручной20. Только trusted local singleAPIworker/macOS/Python3.12/Chromium, без public deployment/SQL/data/ETL/monitoring. Darwin RLIMIT_AS не обещается. Сбор может завершиться commit при поздней отмене — UI показывает фактический outcome.

Команды установки, migration permissions и запуска: [RUNBOOK](../../docs/v0.3/RUNBOOK.md). Финальный tagv0.3.0 запрещён до пользовательской оценки нового интерфейса.


## Итог и release gate

Все20технических AC PASS. Independent review APPROVE; финальные source/build/live hashes совпадают, accepted v0.1/v0.2 evidence и прежние security modules неизменны. Последние UI fixes включают восстановление после job404, root catalog/object tab switching, сброс фильтров/страниц при смене scope/snapshot и явное предупреждение о snapshot CASCADE при удалении источника. Worker имеет независимый SIGALRM58s при потере API-родителя (реальный OS-signal regression с ускоренным тестовым clock).

Ветвь develop/v0.3 остаётся с незакоммиченными изменениями. Owner UI assessment — следующий конкретный шаг. Финальный release commit/tagv0.3.0/push/publication в этом цикле не выполняются. [Changed files](changed-files.txt), [security](SECURITY.md), [resources](resources.json), [integrity](integrity.json), [runbook](../../docs/v0.3/RUNBOOK.md).
