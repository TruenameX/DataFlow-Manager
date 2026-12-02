# DataFlow Manager v0.1.0

**RELEASED LOCALLY — 02.12.2026.** Техническая приёмка ACCEPTED. Локальный commit `Release DataFlow Manager v0.1.0` и аннотированный tag `v0.1.0` выполнены по явному разрешению владельца на ветке `master`. Push и публикация не выполнялись. Хеш commit определяется командой `git rev-parse v0.1.0^{commit}`; его нельзя встроить в собственное дерево без изменения этого хеша.

## Состав и приёмка

Локальный API для PostgreSQL-источников: CRUD конфигураций, PostgreSQL/Alembic, Fernet и явная безопасная проверка сохранённого подключения. Check использует точный host/port/CIDR, проверяет все DNS-ответы, фиксирует hostaddr, сохраняет исходную TLS identity и выполняет TLS/SCRAM без SQL. Одноразовые workers ограничивают конкурентные проверки, deadline и восстановление; ошибки и диагностика не раскрывают секреты в проверенных каналах.

[Матрица](tests/RELEASE_AC_MATRIX.md): **30/30 PASS**. TASK-023a/023/024 ACCEPTED. Offline: **717 passed, 21 skipped, 2 warnings**; все opt-in интеграционные сценарии выполнены отдельно: **22 passed**. Real HTTP E2E, runbook, backup/restore PASS; независимый review APPROVE. [Итоговый отчёт](tests/release_acceptance/REPORT.md), [review](tests/release_acceptance/REVIEW.md).

Финализация меняет документацию/описательные метаданные и правила включения файлов. Production-код, миграции, зависимости и принятые критерии сохранены. Полная приёмка повторно не запускалась. [Проверка релизного состава](tests/release_acceptance/release_finalization.json).

## Установка и запуск

Поддержанный проверенный профиль: macOS 15.7.3 x86_64, Python 3.12.6, psycopg 3.3.8/libpq 18.0.6, служебная PostgreSQL 18.6 UTF8 с pg_unicode_fast; целевой PostgreSQL 14.17 проверен. `requires-python >=3.12` в метаданных не означает приёмку всех версий Python/ОС.

Из корня репозитория:

```bash
uv sync --locked
```

Перед запуском подготовьте выделенную служебную БД и роли, выполните миграции с ролью миграции, установите защищённые secret files, локальный CA и TOML allowlist, проверьте deployment preflight. Точные переменные, команда миграции, права и резервирование — в [runbook](docs/RELEASE-RUNBOOK.md). Документация не поставляет рабочие credentials или Fernet-ключи.

```bash
uv run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

`GET /health` — HTTP 200 и `{"status":"ok"}`, liveness без проверки БД и сети. API: `/api/v1/sources` и `/api/v1/sources/{id}/check`. Сервис запускается через указанную команду uvicorn.

## Безопасность и ограничения

- Только доверенная локальная среда и loopback; API без аутентификации. Публичный bind/proxy без отдельного проектирования доступа не поддерживается.
- Защита каталогов, CA, secret sources, привилегий БД и всех журналов/collectors — обязанность оператора. Same-UID/privileged нарушитель вне проверенной модели.
- Ключ Fernet и дамп БД резервируются раздельно в защищённых хранилищах; без ключа сохранённые credentials не восстановить. Off-host backup не заявлен как проверенная гарантия.
- DNS evidence использует контролируемый Python resolver и реальный process-scoped dyld connect observation; это не kernel-wide capture и не приёмка всех системных resolver/сборок.
- Deadline/recovery соответствуют B03/B09 на проверенном профиле, без hard-real-time, RPS или CRUD SLA.
- ETL execution, веб-интерфейс, расписания, публичный deploy, роли API, история проверок и пагинация вне v0.1.0.
- Две offline warnings относятся к deprecation Starlette/httpx и Alembic path_separator. Они не скрывают failed тестов.

## Релизный состав и локальные артефакты

Точный перечень всех файлов дерева релиза — [release_files.txt](tests/release_acceptance/release_files.txt). Включены production, миграции, нормативные документы, необходимые unit/integration/live harness, исследовательские исходники для воспроизводимости принятых evidence и очищенные доказательства приёмки.

Единственный сохраняемый PEM — **публичный синтетический CA** в test fixture для существующего TCP-hang теста; приватного ключа в релизе нет. Это не production trust store. TLS-тесты создают свежие временные CA/ключи.

Сырые локальные реестры PG18/PG14, secret files, приватные сертификаты/ключи, дампы, PostgreSQL data directories, runtime-журналы, кеши и локальные окружения исключены правилами ignore и точным manifest; файлы и инфраструктура не удалялись. [Переносимый снимок ресурсов](tests/release_acceptance/resource_inventory.json) — evidence, не ввод для live gate. Исторические UUID/порты не являются командами подключения. Для live повтора в другом checkout требуется собственный отдельно подготовленный и attested стенд; исходные локальные runtime-реестры не поставляются.

Публичные pytest log/XML и JSON evidence очищены от пользовательских абсолютных путей и имён хоста; результаты, счётчики и границы сохранены. Несанитизированные оригиналы оставлены локально в игнорируемом owner-only каталоге. Поля `${REPO_ROOT}` обозначают заменённый путь и не являются готовыми значениями operational registry.

## Локальная фиксация владельцем

Локальная фиксация выполнена после проверки manifest, staged-состава и секретов. Ниже зафиксированы использованные команды; повторный commit/tag не требуется. Не использовать `git add .`:

```bash
git --literal-pathspecs add --pathspec-from-file=tests/release_acceptance/release_files.txt
git diff --cached --check
git diff --cached --stat
git diff --cached
git commit -m "Release DataFlow Manager v0.1.0"
git tag -a v0.1.0 -m "DataFlow Manager v0.1.0 — accepted local release"
```

Перед созданием tag проверено отсутствие одноимённого tag; после создания подтверждено совпадение tag с release commit. Push/publish отдельно не разрешены этими командами. После фиксации можно обсуждать следующую версию новой задачей владельца; v0.2 не начата.
