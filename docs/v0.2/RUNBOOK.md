# DataOps Console v0.2 — локальный запуск

v0.1 эксплуатационные правила БД/Fernet/TLS/allowlist остаются в [RELEASE-RUNBOOK](../RELEASE-RUNBOOK.md). Подготовьте выделенную БД и настройки по нему. Не используйте test registry как production config. Public network deployment не поддерживается.

## Установка
Python 3.12 и uv; Node 24 LTS/npm (системный Node23 не входит в поддерживаемый профиль Vitest5). Версии exact в frontend/package-lock.json. Локальный devDependency node24 позволяет npm scripts работать на LTS без изменения системного Node.

```bash
uv --cache-dir .uv-cache sync --locked
npm ci --prefix frontend
```

.npmrc фиксирует legacy-peer-deps из-за воспроизведённого внутреннего сбоя npm10 resolver; все React19/Vite8/Vitest5 peers проверяются build/tests, не игнорируются при приёмке.

## Development
Два терминала, предварительно настроенные backend env/secret files:

```bash
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
npm run --prefix frontend dev
```

Открыть http://127.0.0.1:5173. Vite proxy сохраняет browser Host и Origin (changeOrigin=false), поэтому они остаются точным same-origin и проходят backend middleware. Production использует единый origin без proxy.

## Production build и запуск

```bash
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache build
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Открыть http://127.0.0.1:8000. Generated static входит в wheel; frontend/dist — checkout fallback. Нельзя использовать --host 0.0.0.0, внешний reverse proxy или wildcard Host. /health означает только liveness API, не readiness БД/ключа/check worker.

## Проверки

```bash
npm run --prefix frontend test
npm run --prefix frontend build
uv --cache-dir .uv-cache run pytest
PLAYWRIGHT_BROWSERS_PATH=frontend/.browsers frontend/node_modules/.bin/playwright install chromium
uv --cache-dir .uv-cache run python tests/v02/run_live.py integration e2e
```

Последняя команда только для сохранённых собственных изолированных стендов e401/PG14 с локальными закрытыми registry. Она не переносима на чужие ресурсы и fail-closed проверяет identity. Для другого checkout нужен собственный аттестованный стенд. Raw browser diagnostics могут содержать значения формы: ignored private report, без trace/video/screenshots при ошибке; screenshots делают только до ввода или после закрытия пароля.

## Клавиатура и session state

Ctrl/Cmd+K — поиск; Ctrl/Cmd+Shift+N — создание, **Ctrl/Cmd+Alt+N** — альтернатива, когда браузер резервирует Shift+N для private window; Ctrl/Cmd+S — сохранить форму; Ctrl/Cmd+Enter — проверить открытый сохранённый источник; Ctrl/Cmd+B/J — Explorer/Output; Escape — диалог/поиск. Глобальные команды не мешают вводу в поля (кроме явного сохранения и поиска). Для separator: focus Tab, стрелки меняют размер.

Темы/плотность/панели сохраняются; вкладки, результаты проверок и история операций живут только в текущем загруженном приложении. После reload нет серверной истории проверок. Переключение из изменённой формы требует подтверждения потери ввода. Удаляется только конфигурация Manager; внешняя БД не удаляется.

## Читаемость и масштаб

Настройки → Внешний вид: theme, scale90/100/110/125/150, density compact/standard/comfortable, restore defaults. Для laptop можно сразу нажать «Установить125%». Default после обновления100%; scale не изменяет выбранную плотность. Старые UI preferences сохраняются, отсутствующее поле scale получает100%.

После изменения frontend пересоберите статические ресурсы перед production запуском (`uv --cache-dir .uv-cache run python scripts/build_release.py`); FastAPI предпочитает packaged static прежнему dist. Полная backend acceptance для CSS/preferences изменений не нужна. Новый UI gate: владелец должен повторно визуально проверить приложение до release commit/tag/push. Screenshots и сравнение: tests/ui_scaling/index.html.

UI-only real browser проверка (существующий attested disposable стенд): `uv --cache-dir .uv-cache run python tests/ui_scaling/run_live.py e2e`. Она сохраняет evidence отдельно от прежней приёмки, не выполняет полный backend suite.
