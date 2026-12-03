# v0.2.0 — локальный релиз, 03.12.2026

Владелец принял DataOps Console и улучшения масштаба/читаемости, разрешил локальную фиксацию v0.2.0 и автономную разработку v0.3. Повторно выполнены frontend regression: 33 passed и production build: PASS. Прежние backend/live/browser evidence сохранены; backend не менялся. Версии Python package, API и frontend согласованы: 0.2.0. Локальный аннотированный tag v0.2.0 фиксирует этот выпуск; push и публикация в этом цикле запрещены. Следующий шаг — develop/v0.3, Metadata Management по docs/v0.3. Исторические ограничения ниже заменены текущим распоряжением владельца.

---

# Поправка v0.2 — UI Scaling & Readability

Реализовано, frontend/browser проверки пройдены; **ожидается повторная визуальная проверка владельцем до release commit/tag/push**. Дизайн DataOps Console, палитра, API, backend и зависимости сохранены.

- Базовый текст16px, вспомогательный14px, таблицы15px; заголовки28/20px, icons22/nav24px; controls40/42px, tabs40px, header56/activity60/status36px.
- Глобальный scale90/100/110/125/150, default100, quick125; independent compact/standard/comfortable density. Immediate apply/persistence, backward-compatible legacy preferences и reset.
- Rem/token geometry без transform:scale; scale-aware pointer panels и responsive CSS viewport, scrollable dialogs/tables/forms, scalable portal tooltips, ellipsis полного имени.
- Frontend33 passed, production build PASS; real CRUD/check при125%,288 principal screenshots обеих тем/трёх scales/шести viewports, DPR2 и дополнительный Output screenshot. Изображения фактически просмотрены, blocking visual defects не выявлены. Полная backend acceptance не повторялась, hashes27 backend/config/lock совпали.

[Галерея до/после](tests/ui_scaling/index.html), [отчёт](tests/ui_scaling/REPORT.md), [UX/design amendment](docs/v0.2/UI-SCALING.md).

---

# Изменения v0.2.0 — DataOps Console

02.12.2026 · техническая приёмка ACCEPTED, 15/15 PASS. Готово к локальной release-фиксации; commit/tag/push/publish v0.2 не выполнялись.

- React19 / strict TypeScript / Vite8 Console: Dashboard, каталог PostgreSQL, Explorer, карточка, создание/частичный PATCH/явное изменение пароля/подтверждённое удаление.
- Явный Connection Check без retries/дублей, привязка результата к updated_at, stale/late/delete handling, безопасная session Output Panel.
- Вкладки с dirty guards (включая browser Back), изменяемые/сворачиваемые/максимизируемые панели, поиск/фильтр/сортировка, light/dark/system, density, UI preferences, keyboard shortcuts.
- Same-origin production serving из Python wheel; loopback Host/Origin/Fetch Metadata guard, CSP и безопасные headers. Existing REST DTO/SQL/Fernet/TLS/allowlist/workers/recovery сохранены.
- Проверено: backend 736 passed/21 opt-in skipped; отдельно live22 passed; frontend 28 passed; real browser E2E PASS с PG18/PG14 TLS/SCRAM и policy rejection;56 screenshots +8 contact sheets; reproducible assets/wheel и production/dev runbook PASS; независимый review APPROVE.
- Исправлены найденные review дефекты R1–R5 (dirty navigation/refetch/delete/late CRUD и приватность test diagnostics). Исходный v0.1.0 tag/evidence сохранён.

Матрица/evidence: [tests/v02/ACCEPTANCE.md](tests/v02/ACCEPTANCE.md). Ограничения/запуск: [release notes](RELEASE_NOTES.md), [runbook](docs/v0.2/RUNBOOK.md).

---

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
