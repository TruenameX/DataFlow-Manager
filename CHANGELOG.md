# Changelog

## [0.1.0] — 2026-12-02

Первый принятый релиз: **RELEASED LOCALLY**, техническая приёмка **ACCEPTED** в доверенном локальном macOS-профиле.

### Реализовано

- API создания, списка, чтения, изменения и физического удаления PostgreSQL-источников.
- Хранение конфигураций в PostgreSQL, миграции Alembic и транзакционные гарантии.
- Шифрование паролей Fernet; доставка ключа и пароля служебной БД через защищённые secret sources.
- Явная проверка сохранённого подключения: точная allowlist, CIDR, fail-closed mixed DNS, pinned hostaddr, TLS verify-full и SCRAM без SQL.
- Одноразовые workers, лимит проверок, deadline, контролируемый cleanup/recovery и безопасные ошибки.
- Read-only deployment preflight, эксплуатационный runbook и процедура backup/restore.

### Проверено

30/30 AC PASS; TASK-023a/023/024 ACCEPTED; offline 717 passed / 21 opt-in skipped / 2 warnings; live integration 22 passed. Real HTTP E2E, runbook, backup/restore PASS; независимый review APPROVE. Подробности и границы — [приёмка](tests/release_acceptance/REPORT.md).

В финализации исправлены только описания релизного состояния и состав репозитория: метаданные уже имели версию 0.1.0, зависимости и production-код сохранены. Локальные секреты и runtime-артефакты исключены, переносимые evidence очищены от персональных абсолютных путей.

Исполнение ETL, веб-интерфейс и публичное развёртывание вне v0.1.0. [Release notes](RELEASE_NOTES.md).

Локальная фиксация выполнена по разрешению владельца: commit `Release DataFlow Manager v0.1.0`, аннотированный tag `v0.1.0`. Push и публикация не выполнялись.
