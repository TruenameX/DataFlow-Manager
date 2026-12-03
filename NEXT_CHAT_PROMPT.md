# v0.3.0 — локальный релиз

Владелец завершил пользовательскую оценку и разрешил локальный release commit/tag v0.3.0 и автономную v0.4. Проверка применимости прежних evidence/source hashes/секретов перед фиксацией PASS. Изменения релизного кода относительно принятого development build ограничены метаданными и отображением версии0.3.0; полная приёмка не повторяется. Релизная сборка и адресные frontend/metadata проверки записываются отдельно, прежние evidence сохранены. Push/публикация не разрешены. Следующий шаг — develop/v0.4, ETL Pipeline Designer, без исполнения ETL/SQL и без внешних подключений при проектировании.

---

# Продолжение DataFlow Manager v0.3

Работай по-русски в этом репозитории. Сначала прочитай AGENTS.md и актуальный верх PROJECT_HANDOFF.md, затем tests/v03/REPORT.md, ACCEPTANCE.md, REVIEW.md и docs/v0.3/RUNBOOK.md. Нормативная спецификация и модель — docs/v0.3/SPECIFICATION.md; API — API.md.

v0.3 технически принята: M01–M07 реализованы,20/20 AC PASS, independent APPROVE. Backend771, frontend38, отдельно integration22, metadata suite36; real PG14.17/18.6/live19 сценариев, два Browser E2E и отдельный offline browser PASS. Build/wheel/static/Python hashes и secret/integrity checks PASS.66 screenshots обеих тем100/125/150% и шесть contact sheets фактически просмотрены. Точный scope и ограничения — REPORT/REVIEW, не расширяй эти утверждения.

Следующий шаг — оценка нового интерфейса владельцем. До неё не создавать v0.3.0 tag, не push/publish и не начинать v0.4. Текущая ветка develop/v0.3, изменения не закоммичены. Стабильные локальные tags v0.1.0/3da93cf и v0.2.0/3b5dd46 неизменны. Исторические checkpoints ниже текущего в PROJECT_HANDOFF сохраняются как история; не возобновляй завершённое проектирование и не повторяй достаточные проверки без конкретного изменения/дефекта.

Для изолированной оценки: `uv --cache-dir .uv-cache run python tests/v03/live.py --preview`, после local build и запуска Docker Desktop. URL динамический, команда его напечатает. Ctrl+C очищает только собственные fixtures/processes; preview/live одновременно не запускать. Последний финал ресурсов — PG18 exited, PG14 stopped, API stopped, cleanup_errors=[].

Новый разрешённый v03 stand: run a951449dda4648f9b867e7b223788255, полный container ID и public inventory в tests/v03/resources.json/stand-reference.json. Перед повтором использовать его identity gates и динамический endpoint из private registry. create_stand.py не запускать для обычного повтора: он создаёт новый ресурс. Fresh TLS и flock встроены в live.py. Raw diagnostics и credentials находятся только в owner-only ignored .pg18_<run>, никогда их не выводить.

Protected PostgreSQL127.0.0.1:5432, volume dataflow_pgdata, TASK-004, старый e401 stand и действующие credentials не трогать. Защищённая/production БД не мигрирована; её миграция требует отдельного разрешения. Миграция0003 проверена только на новом изолированном stand. Сохраняй tests/v02, tests/ui_scaling и tests/release_acceptance без изменений.
