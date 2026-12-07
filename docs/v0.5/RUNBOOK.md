# v0.5 — установка, запуск и проверка ETL

Кандидат `0.5.0.dev0` / frontend `0.5.0-dev.0`, ветка `develop/v0.5`. Требуются Python 3.12, uv, Node 24/npm. Docker Desktop и локальный PostgreSQL 14.17 нужны только для зарегистрированного синтетического preview/испытаний. Lock-файлы обязательны. DuckDB 2.0.1 — единственная новая backend-зависимость; PyArrow/Pandas и дополнительные серверы не используются.

## Установка из checkout

Из корня репозитория, с Node 24 в PATH:

```bash
uv --cache-dir .uv-cache sync --frozen
npm ci --prefix frontend --cache .npm-cache
uv --cache-dir .uv-cache run python scripts/build_release.py
```

Сборка копирует frontend в Python package. Production использует один FastAPI origin; Node/Vite не нужны во время работы приложения. Browser zoom не блокируется; масштаб Console 90–150% независим от zoom графа и плотности.

## Служебная БД и настройки

Используйте **отдельную явно разрешённую** служебную PostgreSQL и прежние параметры `DFM_DB_*`, `DATAFLOW_FERNET_KEY_FILE`, `DATAFLOW_NETWORK_POLICY`, `DATAFLOW_SOURCE_CA` по [базовому runbook](../RELEASE-RUNBOOK.md). Пароль БД задавайте через `DFM_DB_PASSWORD_FILE`; Fernet key — owner-only файлом, не аргументом процесса. CA должна подтверждать имена внешних PostgreSQL; allowlist отдельно разрешает DNS/IP/port. Служебная БД запрещена как Source/Target execution.

Миграции запускаются из checkout или распакованного sdist, после проверки имени/порта/identity разрешённой БД:

```bash
uv --cache-dir .uv-cache run alembic upgrade head
```

Head `0005_execution` добавляет `execution_target_grants`, `execution_runs`, `execution_nodes`, `execution_target_outcomes`, `execution_events`. Runtime-role нужны SELECT/INSERT/UPDATE/DELETE на этих пяти таблицах; trigger запрещает UPDATE неизменяемой спецификации запуска. Как и принятые исторические migrations, downgrade намеренно запрещён: rollback приложения требует согласованного backup/restore. **Не направляйте миграции, preview или ETL на защищённую 127.0.0.1:5432.** В этом цикле мигрирован только зарегистрированный новый тестовый PG18.

Execution включается явно:

```bash
export DATAFLOW_EXECUTION_ENABLED=true
export DATAFLOW_EXECUTION_ROOT="$PWD/.execution"
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Один API process/worker. Root — постоянный owner-only каталог на локальном диске с достаточным свободным местом; не меняйте его между перезапусками до завершения recovery. Session advisory lock обеспечивает единственного execution owner. По умолчанию execution выключен, прежние CRUD/Connection Check/Metadata/Designer продолжают работать. `/health` — только liveness; `/api/v1/execution/capabilities` отдельно сообщает enabled/barrier.

Для разработки: `npm run dev --prefix frontend` с прежним контролируемым loopback proxy. Публичный deploy и дополнительные Uvicorn workers не входят в профиль.

## Полный синтетический preview

На этой рабочей станции уже зарегистрированы **два собственных v0.5 стенда** в `tests/v05/stand-reference.json` и `pg14-reference.json`. Команда проверяет identity, loopback и TLS; при необходимости продлевает TLS только этих ресурсов. Не запускайте несколько harness/preview одновременно.

```bash
uv --cache-dir .uv-cache run python tests/v05/live.py --preview
```

Команда создаёт новые UUID SourceDB PG14/PG18, TargetDB PG18 и минимальные роли, собирает синтетические метаданные, сохраняет версию демонстрационного pipeline всех 13 компонентов и выводит `PREVIEW_URL`. Пароли/ключи остаются в игнорируемом owner-only каталоге. Target сначала пуст и **не разрешён для записи**.

1. Откройте напечатанный URL. В Designer нажмите «Подготовить запуск» и выберите сохранённую версию.
2. Проверьте endpoint, схему `etl`, таблицу `result` и режим Upsert. Явно разрешите эту синтетическую таблицу, подтвердив назначение.
3. Нажмите подготовку. Дождитесь состояния «Подготовлен», откройте Physical Plan. Prepare читает системные каталоги, но не пользовательские записи и не пишет в Target.
4. Отдельно нажмите запуск, подтвердите перечисленные Target и возможные эффекты. Только это действие разрешает фактический ETL.
5. В «Выполнение» проверьте SUCCEEDED, физические стадии, метрики, события и Target Transactions. Должны быть подтверждены 2 строки назначения.
6. Во втором терминале проверьте фактические данные:

```bash
uv --cache-dir .uv-cache run python tests/v05/verify_preview.py
```

Ожидается `PASS actual synthetic TargetDB rows: (x,16,4), (y,12,2)`. До запуска verifier сообщает, что Target пуст. Он проверяет marker/owner/UUID именно активного синтетического TargetDB, выполняет только фиксированный read-only запрос с LIMIT и не принимает произвольный SQL/имя БД.

Ctrl+C в терминале preview завершает собственный API/worker и удаляет только его UUID fixtures/роли. Стенды сохраняются для повторной оценки. `--preview --smoke` проверяет startup/cleanup без ожидания. При прерывании запроса внешний PostgreSQL может завершать уже начатый read до statement timeout; cleanup harness ждёт только сессии своих БД, не выполняет массовый terminate или FORCE DROP.

Если пригодные v0.5 ресурсы отсутствуют, `tests/v05/create_stand.py` и `create_pg14.py` создают **новые** зарегистрированные стенды. Это не повседневные команды: не повторяйте без необходимости и не подменяйте ими старые принятые ресурсы.

## Установка wheel и выполнение по установленному пакету

```bash
uv --cache-dir .uv-cache run python scripts/verify_release.py
uv --cache-dir .uv-cache run python tests/v05/install.py
uv --cache-dir .uv-cache run python tests/v05/live.py --installed
uv --cache-dir .uv-cache run python tests/v05/live.py --installed --preview
```

`install.py` создаёт отдельную `.release_install_verify/v05env`, устанавливает runtime зависимости с hashes из uv.lock и готовый wheel без editable source. `--installed` запускает API и ETL worker именно этим Python. Browser E2E выполняет явный grant/prepare/start и сверяет реальные Target rows; production static берётся из wheel. Wheel содержит готовую Console, sdist — также frontend source/lock, Alembic и инструкции. Общий production install wheel: `uv pip install --python /path/to/venv/bin/python dist/dataflow_manager-0.5.0.dev0-py3-none-any.whl` в подходящем isolated venv с lock-проверенными зависимостями.

## Отмена и восстановление

Закрытие браузера не отменяет ETL. Кнопка отмены отменяет очередь или просит остановить worker. До разрешения commit ожидается подтверждённый rollback; после разрешения возможны SUCCEEDED/PARTIAL/IN_DOUBT. Не повторяйте Append после сетевой ошибки нажатия Start: тот же idempotency key возвращает прежний run, новый key не является безопасным retry.

IN_DOUBT означает неизвестный исход хотя бы одной Target transaction. Новые запуски заблокированы; рестарт не снимает барьер и не повторяет ETL. Сверьте конкретные endpoint/schema/table/run/время/backend PID/target outcome с владельцем внешней БД. Engine не контролирует внешний аудит и не может вывести исход commit из факта отключения клиента. Не удаляйте history/temp root для обхода barrier.

После внешней сверки оператор может явно использовать `POST /api/v1/execution/runs/{run_id}/resolve`:

```json
{
  "run_confirmation": "UUID именно проверяемого запуска",
  "external_effects_verified": true,
  "outcomes": [
    {"node_id": "target", "state": "COMMITTED", "rows_committed": 2}
  ]
}
```

Передаются **все** Target outcomes. Допустимы COMMITTED, ROLLED_BACK, NOT_STARTED; для неподтверждённого commit число может быть null, для остальных состояний оно null. Известные engine outcomes нельзя переписать. Attestation помечается отдельно от наблюдения engine и не выполняет DML/retry. Живой worker/чужой root/неподтверждённый cleanup не обходятся операторским флагом. Восстановите прежний root, если путь поменялся. Детали — [спецификация](SPECIFICATION.md).

## Проверки и ограничения

Команды обязательной регрессии и реальных сценариев — [отчёт испытаний](../../tests/v05/REPORT.md). Runtime profile намеренно ограничен: unsupported combinations отклоняются до Target DML; структура VALID не обещает успешное исполнение на значениях. Один Target — одна транзакция, несколько Target не имеют распределённой атомарности. Нет exactly-once/автоматического retry/resume/CDC/расписаний. История сохраняется без автоматического purge; события ограничены 2000/run. Локальные временные пользовательские данные удаляются после reap, физическое стирание диска не обещается. Внешние views/functions/triggers/audit требуют доверенной deployment-среды; engine не отключает их и не гарантирует отсутствие внешних побочных эффектов.
