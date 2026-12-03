**03.12.2026: владелец разрешил доставку изменений обычным commit/push в ветку `develop/v0.2` на GitHub. Это не выпуск релиза; tag v0.2.0 и публикация релиза не выполняются. Визуальная проверка владельцем остаётся условием выпуска.**

**Предрелизная поправка UI Scaling & Readability реализована и проверена; ожидается повторная визуальная проверка владельцем. До неё release commit/tag/push запрещены.** [Галерея до/после](tests/ui_scaling/index.html), [результаты](tests/ui_scaling/REPORT.md). Backend не менялся. Техническая приёмка ниже относится к состоянию до этой UI-поправки.

# DataFlow Manager v0.2 — DataOps Console

Локальное веб-приложение управления PostgreSQL-источниками: Dashboard, каталог/CRUD, явный Connection Check, вкладки, изменяемые панели, темы и настройки. React/TypeScript frontend собран в Python-приложение; FastAPI обслуживает Console и API с одного origin. ETL execution и публичное сетевое развёртывание вне scope.

**v0.2 технически принята:15/15 AC PASS, independent APPROVE** в проверенном локальном профиле. Изменения находятся на `develop/v0.2`. Принятая v0.1.0 сохранена tag `v0.1.0` / `3da93cf9290b9f3a3ea47392a6689b689350d003`. Commit/push/tag v0.2 не выполнялись.

Установка и запуск после настройки служебной БД/Fernet/TLS/allowlist по [runbook v0.1](docs/RELEASE-RUNBOOK.md):

```bash
uv --cache-dir .uv-cache sync --locked
npm ci --prefix frontend
uv --cache-dir .uv-cache run python scripts/build_release.py
uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

Открыть **http://127.0.0.1:8000**. Для сборки нужен Node 24 LTS/npm (локальный Node 24 входит в dev tools). Production использует только FastAPI, без Vite. Dev, wheel build, тесты и горячие клавиши описаны в [runbook v0.2](docs/v0.2/RUNBOOK.md).

[Спецификация и архитектура](docs/v0.2/SPECIFICATION.md) · [матрица приёмки](tests/v02/ACCEPTANCE.md) · [независимый review](tests/v02/REVIEW.md) · [security](tests/v02/SECURITY.md) · [ресурсы](docs/v0.2/RESOURCES.md) · [checkpoint](PROJECT_HANDOFF.md).

## История принятой v0.1.0


**DataFlow Manager v0.1.0 — RELEASED LOCALLY.** Локальный release commit и аннотированный tag `v0.1.0` фиксируют принятый снимок. Push и публикация не выполнялись.
Учебный локальный сервис конфигураций PostgreSQL-источников для ETL. В v0.1 доступны CRUD источников и явная проверка сохранённого подключения; исполнение ETL и веб-интерфейс в эту версию не входят.

**v0.1 принята 02.12.2026 в проверенном локальном профиле.** Матрица 30/30 AC, результаты тестов и ограничения — в [отчёте приёмки](tests/release_acceptance/REPORT.md); актуальная контрольная точка — [PROJECT_HANDOFF.md](PROJECT_HANDOFF.md). Сервис предназначен для доверенного локального окружения: API не реализует аутентификацию и не должен публиковаться во внешнюю сеть без отдельного проектирования защиты.

Для локального запуска требуются Python 3.12, uv, подготовленная служебная PostgreSQL и настройки. Порядок подготовки БД, миграций, ключа, политики сети, CA, запуска и резервного копирования — в [эксплуатационной инструкции](docs/RELEASE-RUNBOOK.md).

Установка зависимостей: `uv sync --locked`. Состав версии и команды локальной фиксации — [RELEASE_NOTES.md](RELEASE_NOTES.md), изменения — [CHANGELOG.md](CHANGELOG.md).

После настройки из корня репозитория:

```bash
uv run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000
```

`GET /health` возвращает HTTP 200, `{"status":"ok"}` и `application/json` без обращения к БД. Этот endpoint не подтверждает готовность БД, ключа или проверки подключения.

API: `POST` и `GET /api/v1/sources`, `GET`, `PATCH` и `DELETE /api/v1/sources/{id}`, `POST /api/v1/sources/{id}/check`. Check использует только сохранённые параметры; пароль не возвращается в ответах.

Обычный запуск тестов:

```bash
uv run pytest
```

Проверки с реальной служебной PostgreSQL требуют отдельно идентифицированного стенда и явного integration gate. Пропущенные opt-in тесты не считаются пройденными; результаты последних реальных проверок и их ограничения сохранены в checkpoint.
