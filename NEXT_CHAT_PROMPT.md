# v0.2.0 — локальный релиз, 03.12.2026

Владелец принял DataOps Console и улучшения масштаба/читаемости, разрешил локальную фиксацию v0.2.0 и автономную разработку v0.3. Повторно выполнены frontend regression: 33 passed и production build: PASS. Прежние backend/live/browser evidence сохранены; backend не менялся. Версии Python package, API и frontend согласованы: 0.2.0. Локальный аннотированный tag v0.2.0 фиксирует этот выпуск; push и публикация в этом цикле запрещены. Следующий шаг — develop/v0.3, Metadata Management по docs/v0.3. Исторические ограничения ниже заменены текущим распоряжением владельца.

---

# GitHub delivery authorization — 03.12.2026

Владелец разрешил обычный commit/push реализованных v0.2+UI Scaling изменений в develop/v0.2 на origin TruenameX/DataFlow-Manager. При продолжении сначала проверь Git status/log/remote: доставка могла уже завершиться. Не создавать повторный commit без изменений и не push в master. Release tag v0.2.0 и публикация релиза не разрешены; визуальная проверка владельцем по-прежнему требуется перед выпуском. Предыдущие запреты push ниже — история до нового прямого распоряжения, а не блокер этой доставки.

# Продолжение DataFlow Manager v0.2 — визуальная проверка

Работай по-русски в репозитории. Прочитай AGENTS.md, актуальный верх PROJECT_HANDOFF.md, docs/v0.2/UI-SCALING.md и tests/ui_scaling/REPORT.md. Владелец принял концепцию Console и запросил читаемость; реализация завершена, ожидается его повторная визуальная проверка.

Новые text16/aux14/table15/h28/20, controls40/42, rem scale90/100/110/125/150 default100+quick125, independent3densities, legacy-safe prefs, scale-aware panels/tooltips/menus/dialogs. Frontend33 passed, strict build/wheel match PASS, real CRUD/check при125% PASS.288 main screenshots обеих тем/трёх scales/шести CSS viewport фактически просмотрены, +DPR2/Output/context menu (291PNG),4before samples, галерея tests/ui_scaling/index.html. Полная backend acceptance не повторялась:27 backend/config/lock hashes unchanged. Evidence tests/v02 сохранены как история прежней приёмки.

Не commit/tag/push до повторной визуальной проверки владельцем; не начинатьv0.3. Ветка develop/v0.2, изменения предыдущей и текущей задачи НЕ закоммичены. v0.1.0 tag3da93cf9290b9f3a3ea47392a6689b689350d003 immutable. Сохраняй все файлы. Не повторяй достаточные проверки без нового изменения/дефекта.

Protected PG127.0.0.1:5432/dataflow_pgdata/TASK004/чужие процессы и credentials не трогать. Disposable e401 PG18 и PG14 после UI tests stopped; перед повтором attestation, не старый порт вслепую. Owner-only private logs/certs/reports не выводить. Raw browser artifacts в private stand dir, trace/video/failure screenshot выключены. Команды запуска/пересборки — docs/v0.2/RUNBOOK.md; после build_release и refresh перейти Настройки→Внешний вид→125%.
