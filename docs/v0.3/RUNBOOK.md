# Metadata Management v0.3 — запуск и эксплуатация

Рабочая версия `0.3.0.dev0` (frontend SemVer `0.3.0-dev.0`). Это кандидат для оценки UI, без release tag. Принятые локальные tags v0.1.0 и v0.2.0 сохранены. Только доверенный loopback/same-origin профиль. PostgreSQL14.17/18.6 проверяются как источники; служебная БД остаётся PG18.6. Остальные версии не объявляются проверенными.

## Установка и сборка

Требуются Python3.12/uv, Node24/npm для сборки. Точные lockfiles сохранены, backend dependencies не обновлялись. Production Node не использует.

```bash
uv --cache-dir .uv-cache sync --locked
npm ci --prefix frontend
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache build
```

Существующие параметры служебной БД, Fernet key, CA и allowlist — по [основному runbook](../RELEASE-RUNBOOK.md). Ни пароль, ни ciphertext UI не возвращает. Metadata Collection использует те же TLS verify-full, pinned hostaddr и policy; отдельное разрешение на произвольный SQL не появляется. Connection Check остаётся без SQL.

## Миграция

Новая ревизия `0003_metadata_snapshots` после `0002_host_policy`: public.metadata_snapshots, FK CASCADE, индекс source/time и UPDATE-reject trigger. Runtime роли нужны **SELECT, INSERT, DELETE**, UPDATE снимков не требуется. Имена ролей зависят от выделенной установки, миграция не угадывает их и не выдаёт grants всем пользователям.

Процедура явного migration connection в основном runbook сохраняется: для **разрешённой выделенной БД** заменить target command.upgrade на `0003_metadata_snapshots`, затем выдать три указанных права runtime роли. Production/защищённая БД127.0.0.1:5432 в этой работе **не мигрировалась**. Не запускать миграцию на ней по этой инструкции: требуется отдельное разрешение владельца. Проверенный migration target этого цикла — только новый UUID-стенд из [реестра](../../tests/v03/stand-reference.json). Downgrade автоматически не выполняется; rollback — согласованный backup вместе с ключом, по основному runbook.

## Запуск подготовленной установки

```bash
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Открыть http://127.0.0.1:8000/metadata. Для dev — отдельный `npm run --prefix frontend dev`, http://127.0.0.1:5173 с контролируемым proxy. `/health` остаётся только liveness, не утверждает готовность БД/CA/ключа/источников.

## Изолированный preview для владельца

После локальной сборки и при работающем Docker Desktop:

```bash
uv --cache-dir .uv-cache run python tests/v03/live.py --preview
```

Команда проверяет новый v0.3 UUID-стенд и stopped PG14 fixture, поднимает только их, создаёт собственные синтетические схемы/источники/снимки и выводит `PREVIEW http://127.0.0.1:<dynamic-port>/metadata`. Выберите Metadata PG14/PG18 в списке. URL не содержит credentials. Служебные синтетические секреты читаются только из owner-only private registry; их не нужно вводить в UI. Ctrl+C завершает preview, удаляет только его UUID-объекты и строки, останавливает собственный API/PG14/новый PG18. Одновременно запускать preview и live harness нельзя. Защищённая БД и e401 stand не используются. Preview рассчитан на сохранённые локальные disposable ресурсы, не входит в runtime wheel.

## Использование

Раздел Метаданные → источник → «Загрузить / обновить» → доступные схемы → «Собрать выбранные схемы». Список схем тоже явная сетевая операция. Раскрытие дерева/Inspector/история/поиск/сравнение/экспорт читают служебное хранилище и работают без доступности источника. Таблица/дерево ограничены страницами; исторический снимок выбирается явно. Source PATCH делает прошлую revision устаревшей, без фонового обновления.

Снимки неизменяемы. До20 на источник, retention ручной:21-й сбор не заменит прежний current; удалите ненужные снимки. Удаление текущего выбирает предыдущий сохранившийся снимок, с его собственной датой/областью/stale. Удаление источника удаляет его снимки CASCADE. Никаких изменений внешней PostgreSQL эти операции не выполняют.

Сравнение не угадывает переименования. Добавление/удаление доказывается только для scope/kind с catalog coverage; недоступное/неполное — unknown. Доступные определения и DDL читаются/копируются; реконструкция явно generated/incomplete. Индексы и другие детали не превращаются в исполняемый migration script.

Экспорт JSON/CSV/Markdown по умолчанию исключает комментарии/default/определения/enum labels. Их включение требует явного checkbox. CSV защищён от formula injection. Пользовательские записи и сохранённые credentials не экспортируются. Не помещайте потенциально чувствительные определения в публичные документы.

## Лимиты и recovery

На процесс API максимум2 активные metadata операции, одна на источник, без очереди/retry. Worker deadline60s включая cleanup reserve2s; statement10s, lock1s, connect10s; Служебные metadata SQL ограничены statement5s/lock2s (отдельно от внешнего worker budget); независимый child SIGALRM58s при потере API-родителя; CPU30s/FD64, Linux AS1GiB, Darwin ограничивается временем, FD и caps результата (не заявляется RLIMIT_AS). Максимум100 схем,5000 объектов,20000 строк catalog projections,8MiB JSON, один текстовый catalog value16KiB. При превышении выберите меньшую область. Каталоги могут быть неполны из-за прав/доступности/частичных сведений пользовательских типов — UI не выдаёт их за полную БД.

Cancel убивает/reap собственный worker. Если сохранение уже началось, операция дожидается атомарного commit и возвращает его истинный outcome; cancel может быть поздним. При неподтверждённом reap после cleanup budget runner закрывает admission и продолжает владеть reaper, не переиспользует слот. Перезапуск после безопасного shutdown восстанавливает runner. Jobs (до32 summaries) живут только в текущем API-процессе, исчезают при restart; сохранённые снимки остаются. Запускать один API worker в принятом локальном профиле.

## Проверки

```bash
npm run --prefix frontend test
uv --cache-dir .uv-cache run pytest -q tests --ignore=tests/integration
uv --cache-dir .uv-cache run python scripts/verify_release.py --evidence tests/v03/build.json
uv --cache-dir .uv-cache run python tests/v03/live.py
```

Live harness разрешён только с его registry/identity gates; требует Docker, loopback/process permissions и stopped fixtures. Создание нового стенда — `tests/v03/create_stand.py` только при необходимости нового изолированного ресурса, не перед каждым тестом. Повторный запуск factory создаёт ещё один UUID, поэтому для обычных повторов используется live.py. Raw diagnostics приватны, trace/video/failure screenshot отключены; публичные screenshots сделаны без password forms. Evidence: [отчёт](../../tests/v03/REPORT.md), [матрица](../../tests/v03/ACCEPTANCE.md), [галерея](../../tests/v03/index.html).
