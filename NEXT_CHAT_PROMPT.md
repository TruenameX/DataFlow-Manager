# Продолжение DataFlow Manager v0.1

**DataFlow Manager v0.1.0 — RELEASED LOCALLY.** Локальный release commit и аннотированный tag `v0.1.0` фиксируют принятый снимок. Push и публикация не выполнялись.
Работай по-русски в репозитории. Прочитай AGENTS.md и PROJECT_HANDOFF.md. v0.1 принята 02.12.2026: TASK-023a/023/024 ACCEPTED, 30/30 AC PASS в проверенном локальном профиле. Финальная регрессия 717 passed/21 opt-in skipped; отдельно live integration22 passed, real HTTP E2E/runbook/backup PASS. Независимый review и evidence — tests/release_acceptance/REPORT.md и REVIEW.md.

Приёмочных блокеров нет. Не начинать новую архитектуру или повтор принятых задач без конкретного дефекта/новой задачи владельца. ETL и UI вне v0.1. Приёмка не означает публикацию: локальный release commit/tag выполнены по отдельному разрешению владельца, push не выполнялся.

Сохраняй незакоммиченные/untracked изменения. Не трогай защищённый PostgreSQL 127.0.0.1:5432, dataflow_pgdata, TASK-004, чужие данные/credentials; секреты не выводить, destructive Git не выполнять. Тестовые PG18 e401/PG14 остановлены и очищены от процессов/listeners. Для повторного live запуска заново attest registry/container/динамический loopback порт и SQL identity; не использовать старый endpoint вслепую. Старый TLS cert PG14 истёк; harness создаёт свежие owner-only UUID TLS файлы через postgres -c без изменения retained config.

Ограничения выпуска и обязанности оператора — PROJECT_HANDOFF.md и docs/RELEASE-RUNBOOK.md. Дополнительного технического согласования для завершённого цикла приёмки не требуется; будущая работа определяется новым запросом владельца.

Релизная финализация завершена: v0.1.0 RELEASED LOCALLY, техническая приёмка ACCEPTED. См. RELEASE_NOTES.md, CHANGELOG.md и tests/release_acceptance/release_files.txt. Release commit и аннотированный tag `v0.1.0` уже созданы. Не повторять commit/tag, не выполнять push автоматически. Переносимый resource_inventory.json не заменяет локальный operational registry; секреты и runtime-реестры не входят в commit. Следующую версию не начинать без нового запроса.
