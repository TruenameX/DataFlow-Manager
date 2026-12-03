# DataFlow Manager v0.2 — итог приёмки

02.12.2026 · **ACCEPTED / READY FOR LOCAL RELEASE** · 15/15 AC PASS · independent review APPROVE. Реализация на develop/v0.2, без commit/tag/push/publish v0.2. Baseline v0.1.0/3da93cf9290b9f3a3ea47392a6689b689350d003 и принятые evidence не изменены.

## Реализованные блоки
| Блок | Итог |
|---|---|
| B01 Foundation | React/strict TS/Vite, semantic tokens, light/dark/system, семь зон Console, router/API client |
| B02 Sources | Реальные CRUD, Explorer/table/detail/forms, частичный PATCH, explicit password opt-in, search/filter/sort |
| B03 Connection Workspace | Явный check, API categories, no retries/duplicate checks, updated_at association/stale/late/delete, safe session output |
| B04 Workspace | Tabs/dirty/browser POP guards, panels resize/collapse/maximize, Dashboard, shortcuts, density/preferences/settings |
| B05 Integration & Security | Same-origin static внутри wheel, loopback Host/Origin/Fetch Metadata guard, CSP/headers, no permissive CORS, credential lifecycle |
| B06 Validation & Release | Component/unit/integration/browser E2E,56 screenshots, real PG18/PG14 TLS, regression/build/runbook, independent review, документы |

## Фактическая архитектура
Модульный React frontend: app shell/routes, API/Query server state, feature components и RHF формы, safe Zustand preferences/session UI, semantic CSS tokens. Backend остаётся источником бизнес-правил; SourceRead не содержит credentials. RHF password существует только в форме/необходимом запросе, mutation variables не кладутся в TanStack cache. Сохраняются только allowlisted preferences.

PATCH выбирает поля относительно стабильного baseline формы; не отправляет untouched пароль/другие поля. Check дедуплицируется per id и сверяет конфигурацию после ответа через GET; updated_at отличает stale result. Поздние CRUD responses обновляют catalogue/cache/events, но не закрытый workspace. Native dialog даёт focus/escape, separators работают pointer/keyboard. CSS/native table/dialog выбраны вместо дополнительных Tailwind/shadcn/Radix/Table/Zod dependencies: нужные сценарии реализованы без отдельного framework.

FastAPI обслуживает packaged static и REST с одного origin; checkout frontend/dist используется при отсутствии packaged assets. SPA fallback ограничен известными UI routes, не перехватывает API/health/docs/assets. Новая browser-защита отдельным ASGI middleware; CRUD/services/SQL/schema/migrations/Fernet/TLS/network policy/workers/recovery сохранены. Backend lock diff — только project version0.2.0.

## Проверки и evidence
| Проверка | Реальный результат | Evidence |
|---|---|---|
| Backend regression вне sandbox | 736 passed /21 opt-in skipped /2 warnings,67.06s | backend.xml |
| Live integration | 22 passed /1 warning | integration-summary.json, v0.2 probe ledger |
| Frontend unit/component + independent regressions | 28 passed | frontend-results.json |
| Browser E2E без mocks/retries | PASS, реальный FastAPI/PG18.6/PG14.17 TLS/SCRAM | live_results.json, browser-summary.json |
| Browser user flow | CRUD, password/refusal, policy denied, dirty-close/delete cancellation, preferences reload, search/filter/sort, keyboard/pointer resize, output filter/clear/max, Alt+KeyN fallback, Host/Origin | frontend/tests/e2e/console.spec.ts |
| Visual | 7 экранов ×2 темы ×4 viewport =56 PNG,8 contact sheets; просмотрены, blockers нет | screenshots/index.html, REVIEW.md |
| Clean install/audit | npm ci PASS, npm audit0; uv sync --locked PASS | checkpoint, lockfiles |
| Production assets | Два идентичных manifests, wheel static match, installed wheel HTTP smoke, sdist без caches/secrets | build.json, scripts/verify_release.py |
| Runbook | Literal uv run uvicorn --host127.0.0.1 --port8000 и npm run dev5173/proxy PASS | runbook.json, runbook_smoke.py |
| Independent review/security | APPROVE, R1–R5 fixed и независимо перепроверены | REVIEW.md, SECURITY.md |

Все 15 критериев: [ACCEPTANCE.md](ACCEPTANCE.md). В regression warnings сохранились deprecation Starlette/httpx и Alembic path_separator. Opt-in skipped не считаются passed; реальные22 integration выполнены отдельно.

## Screenshots
[Галерея всех экранов](screenshots/index.html). Имена: `{light|dark}-{1920|1440|1280|1024}-{dashboard|catalog|detail|create|edit|check|settings}.png`. Исходные PNG — реальные screenshots браузера; contact sheets — только обзор. Снимки без заполненных password; raw diagnostics owner-only и не входят в release.

## Исправленные дефекты
Independent review нашёл R1 browser Back без dirty guard, R2 refetch добавлял untouched поля в PATCH, R3 удаление B закрывало dirty A, R4 поздний CRUD менял закрытый/новый workspace, R5 недостаточно закрытые browser diagnostics. Все исправлены; review6 regressions включая доказательство AC6 на3 строках. Visual QA выявил Explorer overlay на1024 — исправлен default collapse/backdrop; table actions закреплены справа. Screenshot loop ждёт loaded rows.

Первые E2E iterations не объявлялись PASS: неверное ожидание authentication category исправлено по фактическому contract (unknown_error допустим), accessible labels настроек исправлены, overlay исправлен, loading screenshot синхронизирован. Первоначальный sandbox regression имел11 permission failures и1 testserver Host; Host исправлен, обязательная regression выполнена вне sandbox. Один повтор tests был сорван ошибочным одновременным npm ci; после этого clean install/test/build выполнены последовательно. Raw logs сохранены private; итоговая матрица использует только окончательные успехи.

## Установка/запуск и ресурсы
Проверенные команды и настройка: [runbook v0.2](../../docs/v0.2/RUNBOOK.md), [README](../../README.md). Python wheel/sdist: dist/dataflow_manager-0.2.0-*. Node 24 нужен для build/test, production работает одним FastAPI. Служебная БД/Fernet/CA/allowlist задаются оператором по прежнему runbook.

[Реестр](../../docs/v0.2/RESOURCES.md), resource-final.json: использованы только зарегистрированные disposable e401 PG18 и PG14 fixture, UUID TLS overrides и собственные loopback API/browser processes. PG18 exited/PG14 stopped после финального E2E; runtime certs/audit/private reports retained owner-only. Защищённые PG127.0.0.1:5432/dataflow_pgdata/TASK004 и посторонние процессы не изменялись. Полный operational ledger сохранён private, v0.2 delta отдельно; публичный v0.1 ledger восстановлен byte-for-byte, последующие runs пишут explicit v0.2 ledger.

## Изменённые файлы
Точный перечень: [changed-files.txt](changed-files.txt). Основные группы: frontend/src+tests/config/lock; backend main/browser_security/frontend serving; build/verify scripts; browser/live/runbook harness; existing HTTP tests только supported loopback Host; integration ledger profile; нормативная спецификация, README/AGENTS/handoff/prompt/changelog/release notes и evidence. git staging/commit/push отсутствуют.

## Границы и готовность
Готово к локальной release-фиксации в проверенном macOS 15.7.3/Python 3.12.6/Chromium профиле. Trusted local loopback без auth, без public deployment. Нет ETL/SQL/metadata/monitoring/server check history/multi-user/mobile editor. /health — liveness. Неверный пароль может дать unknown_error по реальному classifier; UI не придумывает причины. PATCH сохраняет existing last-write semantics выбранных полей без ETag. Same-UID/privileged процесс вне threat model; гарантированное стирание browser memory не обещается. Другие ОС/браузеры не объявляются проверенными. Открытых acceptance blockers нет.
