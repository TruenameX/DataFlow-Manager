# v0.4 — установка, запуск и изолированная оценка

Релизная версия Python/frontend `0.4.0`. Требуются Python3.12, uv, Node24/npm, Docker Desktop для изолированных испытаний. Backend dependencies сохранены; frontend добавляет exact `@xyflow/react13.0.3` для управляемого canvas/ports/minimap. Lock-файлы обязательны.

Из корня репозитория:

```bash
uv --cache-dir .uv-cache sync --locked
cd frontend
npm ci
cd ..
uv --cache-dir .uv-cache run python scripts/build_release.py
```

Production single-origin использует существующие безопасные настройки служебной БД, Fernet key, network policy и CA из эксплуатационной инструкции v0.1–v0.3. Сборка статических ресурсов копируется в Python package; отдельный frontend server не требуется:

```bash
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Для отдельной разрешённой служебной БД требуется Alembic `upgrade head` (`0004_pipelines`), затем права runtime-role на `pipelines` SELECT/INSERT/UPDATE/DELETE и `pipeline_versions` SELECT/INSERT/DELETE. Trigger блокирует UPDATE исторических версий даже для владельца таблицы. Миграция forward-only: downgrade намеренно запрещён, чтобы не удалять историю потоков; rollback приложения выполняется через проверенный backup/restore отдельно разрешённой БД. Миграция защищённой БД127.0.0.1:5432 этим заданием не разрешена и не выполнялась. Не направляйте тестовые команды на неё.

Wheel содержит Python и готовую Console; миграции запускаются из checkout или распакованного sdist. Source archive явно включает Alembic migrations/config, frontend source/lock/config и build scripts; локальные БД/credentials/cache исключены allowlist. Используется стандартный [source-include uv build backend](https://docs.astral.sh/uv/concepts/build-backend/).

Development:

```bash
cd frontend
npm run dev
```

Vite использует существующий контролируемый loopback proxy. Production binding только loopback; публичное развёртывание без новой модели защиты запрещено.

Для пользовательской оценки на уже зарегистрированном собственном v04-стенде:

```bash
uv --cache-dir .uv-cache run python tests/v04/live.py --preview
```

Команда проверяет Docker/SQL identity и выводит динамический `PREVIEW_URL`. Создаются новая UUID БД/reader role и два подключения; явно собираются метаданные. Затем исходная БД отключается для новых подключений и создаётся демонстрационный поток14узлов. Конструктор работает по сохранённым снимкам. Credentials и raw diagnostics остаются в игнорируемом owner-only каталоге stand. Ctrl+C завершает API и удаляет собственные fixtures. Не запускайте preview и live одновременно. `--preview-smoke` проверяет startup/cleanup без ожидания владельца. Source Connection Check в preview ожидаемо недоступен после отключения исходной БД.

Новый стенд создаётся только при отсутствии пригодного зарегистрированного v04-ресурса командой `uv --cache-dir .uv-cache run python tests/v04/create_stand.py`. Она всегда создаёт новый UUID-контейнер/volume/network; не выполняйте повторно без необходимости. Старые release stands не используются.

Проверки:

```bash
uv --cache-dir .uv-cache run pytest -q tests/v03 tests/v04
uv --cache-dir .uv-cache run python tests/v04/storage_scenarios.py
uv --cache-dir .uv-cache run python tests/v04/live.py
cd frontend
npm test
npm run build
cd ..
uv --cache-dir .uv-cache run python scripts/verify_release.py --evidence tests/v04/build.json
```

Перед storage-повтором после суток простоя выполните `tests/v04/live.py --preview-smoke` через uv: он обновляет synthetic TLS на аттестованном собственном стенде.

Storage/live требуют Docker и разрешённых loopback listener/процессов; browser использует локальный Chromium `frontend/.browsers`, без trace/video/password screenshots. Формат определения/плана и API — [SPECIFICATION.md](SPECIFICATION.md). Матрица и evidence — `tests/v04`. v0.4 не исполняет ETL, AST или SQL; preview только SELECT-фрагменты/параметры и описание неподдержанных объединений. Runtime validation остаётся обязательной для будущего движка.
