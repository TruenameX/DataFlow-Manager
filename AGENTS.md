# 25.12.2026 · Ограниченная контрольная точка v0.5.7

Владелец принял [контрольную точку](tests/v057/CLOSURE.md) и разрешил один локальный контрольный коммит на develop/v0.5.7. Стабилизация закрыта. Сохранить DuckDB по умолчанию, infrastructure_acceptance_pending, все ограничения ресурсов и защиту данных. Без push, merge, тегов и релиза. [Единое предложение v0.6](docs/ROADMAP.md) ожидает решения. Реализация, миграции и смена ветки не разрешены. Ниже история.

---

# v0.5.7 · Distributed Execution

Владелец утвердил вариант B, D01–D10 и AC01–AC19 из docs/v0.5.7/PROPOSAL.md. Только develop/v0.5.7, без commit, push, merge, тегов и публикации. Сохранить изоляцию и Resource Limits. Не устанавливать глобально Spark и Java, не менять миграции. Новые хосты и бюджет требуют отдельного решения. Ниже исторические распоряжения.

# 22.12.2026 · Закрытие v0.5.6

Владелец разрешил локальный контрольный коммит v0.5.6 и создание develop/v0.5.7. Для Distributed Execution разрешена только подготовка предложения. До решения владельца не реализовывать новый движок, не устанавливать компоненты и не менять инфраструктуру или миграции. Запрещены push, merge в master, теги и публикация. Все ограничения защиты ресурсов сохраняются. Ниже исторические распоряжения.

---

# 22.12.2026 · DataFlow Manager v0.5.6 · Lakehouse

Владелец утвердил L01–L08, Apache Iceberg v2 только как Source через Local FS, опциональный PyIceberg 0.12.0 и транзитивные пакеты в изолированной среде проекта. Ветка develop/v0.5.6. Действуют docs/v0.5.6/SPECIFICATION.md и прежние меры изоляции. Не изменять миграции, лимиты и защищённые ресурсы. Без commit, push, merge, тегов, публикации или v0.5.7.

---

# 22.12.2026 · Закрытие v0.5.5

Владелец принял H01–H05 в проверенном профиле. Разрешены локальная фиксация решения v0.5.5 и создание develop/v0.5.6 для единого предложения Lakehouse. Реализация после утверждения состава. Без push, merge, тегов и публикации. Защищённые ресурсы и прежние гарантии сохраняются.

---

22.12.2026 владелец разрешил коммит текущего кандидата v0.5.5 и обычный push в origin/develop/v0.5.5. Это разрешение заменяет запрет commit и push ниже только для этой доставки. Merge, теги и публикация релиза не разрешены.

# Текущая авторизация v0.5.5 — Hadoop Partition Management

21.12.2026 владелец утвердил H01–H05 в develop/v0.5.5, включая множественный выбор, сравнение снимков, выборочный ETL, изолированные синтетические испытания прежних профилей, интеграцию, независимое ревью и документацию. Действует задание владельца и docs/v0.5.5/PROPOSAL.md с уточнениями. Сроки испытаний проверять также по настенным часам после сна Mac, подтверждать адресную очистку. Не менять лимиты, обязательные зависимости и миграции. Не обращаться к защищённому PG5432, PG14, dataflow_pgdata, TASK-004, реальным данным, credentials и чужим ресурсам. Без глобальной очистки, commit/push/merge, тегов, публикации и v0.5.6. Контрольная точка C сохранена на b3597bb. Исторические ограничения ниже относятся к предыдущим этапам.

---

# Текущая авторизация v0.5.4 — Object & File Storage

13.12.2026 владелец разрешил локальную фиксацию ограниченного v0.5.3 и автономные F01–F09 в develop/v0.5.4, изолированные стенды, параллельную реализацию и независимую проверку. Аннотированный v0.5.3 на ecc4892 сохранён. Действуют [спецификация](docs/v0.5.4/SPECIFICATION.md), [40 критериев](tests/v054/ACCEPTANCE.md) и [реестр](tests/v054/RESOURCES.md). Без push, публикации, destructive Git, изменения стабильных тегов и защищённых 127.0.0.1:5432, dataflow_pgdata, TASK-004, пользовательских данных и действующих credentials. Никакого тега v0.5.4 до оценки владельца и разработки v0.5.5. Teradata заблокирована. AC33 v0.5.3 остаётся PARTIAL. Старые ограничения ниже относятся к историческим срезам.

---

# Текущая авторизация v0.5.3 — MPP & Analytical Connectors

Владелец 11.12.2026 разрешил local release commit/annotated tag v0.5.2 и автономные A01–A09: исключительно Greenplum, Teradata, Vertica, StarRocks; необходимые зависимости, собственные изолированные стенды, real synthetic ETL, frontend/backend, исправления и independent review; независимые работы параллельно. Это распоряжение заменяет исторический запрет v0.5.3/tagv0.5.2 ниже. Не приписывать владельцу пользовательские испытания без evidence. Новая ветка develop/v0.5.3 после localbaseline. Никаких push/publication/destructive Git/final tagv0.5.3 до оценки; v0.5.4 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/данные/credentials не изменять. IBM Db2/Redshift/Doris исключены из активной roadmap. Новые scope/40AC: docs/v0.5.3/SPECIFICATION.md и tests/v053/ACCEPTANCE.md; пока IMPLEMENTATION IN PROGRESS, без ложногоPASS. Исторические checkpoints ниже подчинены текущей авторизации.

---

# Доставка v0.5.2 в GitHub — авторизация владельца 10.12.2026

Распоряжение «Внеси измнения в github» разрешает обычные commit/push текущей реализации в origin/develop/v0.5.2 и доставку существующего baseline tag v0.5.1. Это заменяет прежний запрет commit/push для этой доставки. Финальный tag v0.5.2, GitHub Release, публичное развёртывание и destructive Git не разрешены. Технические35AC PASS не являются пользовательской UI-приёмкой. Защищённые ресурсы не менять; v0.5.3 не начинать.

---

# Текущая авторизация v0.5.2 — Relational Connectors

Владелец 10.12.2026 разрешил local release commit/tag v0.5.1 и автономные R01–R09: Oracle, SQL Server, MySQL, MariaDB; зависимости, собственные изолированные стенды, real ETL, frontend/backend, исправления и независимый review; независимые блоки параллельно. Baseline v0.5.1/1f35a6f сохранён. Ветка develop/v0.5.2. Не приписывать владельцу пользовательские испытания без evidence. Никаких push/publication/destructive Git/final tag v0.5.2 до оценки; v0.5.3 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/данные/credentials не изменять. IBM Db2 исключён из действующей roadmap; исторические релизы не переписывать. Scope docs/v0.5.2/SPECIFICATION.md; fixed35AC tests/v052/ACCEPTANCE.md. Старые checkpoints ниже — история.

---

# Текущая авторизация v0.5.1

Владелец 07.12.2026 разрешил localbaseline commit/tagv0.5.0 и автономныеC01–C09 Universal Connector Framework, зависимости/изолированные испытания/независимыйreview. Baseline842dffb/v0.5.0 сохранён; веткаdevelop/v0.5.1. Распоряжение владельца 08.12.2026 «Внеси все изменения в github» разрешает обычные commit/push текущей реализации в origin/develop/v0.5.1 и доставку существующего baseline tag v0.5.0. Это заменяет прежний запрет commit/push для этой доставки. GitHub Release, публичное развёртывание и destructive Git не разрешены; tag v0.5.1 только после пользовательской оценки; v0.5.2 не начинать. ProtectedPG5432/dataflow_pgdata/TASK004/старыеданные/credentials не менять. Нормативныйscope docs/v0.5.1/SPECIFICATION.md,30AC tests/v051/ACCEPTANCE.md; currentstatus вверхуPROJECT_HANDOFF. Исторические ограничения ниже подчинены этому распоряжению.

---

# Распоряжение владельца 07.12.2026 — локальный baseline v0.5.0 и автономная v0.5.1

Разрешены локальные release commit/tag v0.5.0 по техническим evidence и реализация Universal Data Connector Framework C01–C09 в develop/v0.5.1. Пользовательская UI-приёмка v0.5 не подтверждена предоставленными evidence. Push/publication/destructive Git запрещены; tag v0.5.1 только после пользовательской оценки. Protected PG5432/dataflow_pgdata/TASK004/credentials не менять. Исторические ограничения ниже заменены новым распоряжением.

---

# Текущая авторизация v0.5 — ETL Execution Engine

Владелец принял v0.4 и разрешил автономную v0.5/E01–E09, необходимые зависимости, изолированные PG14/18 испытания, фактическое исполнение синтетического ETL, frontend/backend, исправления и независимый review. Предыдущие запреты на v0.5 и исполнение относятся к историческим версиям. Baseline v0.4.0/c946a4b уже зафиксирован и сохранён. Рабочая ветка develop/v0.5; push/publication/destructive Git запрещены, tagv0.5.0 до пользовательской оценки не создавать, v0.6 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/действующиеcredentials не менять; ETL/миграции только в идентифицированных собственных ресурсах. Connection Check и Metadata Collection контракты сохраняются. Write default-deny, explicit Target grant+run confirmation. Текущая разработка и acceptance: docs/v0.5/SPECIFICATION.md и tests/v05/ACCEPTANCE.md. Старые checkpoints ниже — история.

---

# Release v0.4.0 — распоряжение владельца

Владелец прямо разрешил release commit, аннотированный tag v0.4.0 и push в GitHub. Это распоряжение заменяет прежний запрет фиксации/push до оценки UI. Релизная версия Python/frontend — 0.4.0, ветка develop/v0.4. Техническая приёмка22/22PASS и independentAPPROVE сохранены. Изменения runtime относительно принятого development snapshot ограничены версией; прежние live/screenshots evidence сохранены, адресные release-проверки записаны отдельно в tests/v04/release-preflight.json и release-build.json. Существующие stable tags не менять, force push и GitHub Release не создавать. v0.5 не начинать. Фактические release refs проверяются в Git/GitHub; исторические checkpoints ниже относятся к состоянию до этого распоряжения.

---

# DataFlow Manager

## Current v0.4 scope
Owner accepted v0.3 and explicitly authorized local v0.3.0 commit/tag and autonomous v0.4 implementation, tests, isolated resources and parallel independent work. Baseline v0.3.0 is commit8dc9ea3; current branch develop/v0.4. Preserve all stable tags/evidence. Pipeline Designer is declarative only: no execution, user-record reads/writes or new outbound source connections. Reuse saved metadata; explicit refresh remains v0.3. Do not migrate protected5432. No push/publication/v0.4tag before owner UI evaluation, no v0.5. Current status in top PROJECT_HANDOFF and tests/v04; historical instructions/checkpoints below are subordinate to current owner authorization. New isolated v04 resource registry: tests/v04/stand-reference.json.

## Project purpose
Educational application for managing ETL source configurations.

Release v0.1.0 is RELEASED LOCALLY (technical acceptance: ACCEPTED) in the documented trusted local macOS profile. It provides PostgreSQL source CRUD and explicit connection checks; ETL execution and a web UI are outside v0.1.0.
Acceptance evidence and current state: PROJECT_HANDOFF.md and tests/release_acceptance/REPORT.md.

## Technology stack
- Python 3.12
- FastAPI
- PostgreSQL 18.6 for the service database; target PostgreSQL 14.17 verified
- pytest
- uv

## Development rules
- Read the relevant code before making changes.
- For non-trivial tasks, propose a plan first.
- Keep changes small and focused.
- Do not introduce new dependencies without explaining why.
- Add tests for new behavior.
- Run relevant tests after making changes.
- Never claim tests passed unless they actually ran.
- Do not commit or push changes without approval.
- Do not access files outside this repository.

## Architecture
- Keep business logic separate from API routes.
- Prefer simple, maintainable solutions.
- Existing PostgreSQL and Docker test resources must not be changed without task-specific authorization. Do not add infrastructure or expand the release scope without a new request.

## Communication
- Communicate in Russian.
- Explain significant architectural decisions.
- Summarize changed files and test results.

## Active v0.2 scope
Owner authorized DataOps Console implementation B01–B06, frontend dependencies, compatible backend browser security/static serving and isolated test infrastructure. Work on develop/v0.2; v0.1.0 tag/evidence immutable. Normative specification and acceptance: docs/v0.2/SPECIFICATION.md. No commit/push/public deployment. Existing protected PostgreSQL resources remain untouched. Frontend: React/strict TypeScript/Vite, local same-origin production.

Status: v0.2 technically ACCEPTED / ready for local release; evidence tests/v02/REPORT.md and ACCEPTANCE.md. Changes remain uncommitted on develop/v0.2; no automatic commit/tag/push/publication. Preserve v0.1.0 and private test resources.

UI Scaling amendment: implemented/verified (tests/ui_scaling/REPORT.md), awaiting owner visual review on their laptop. No release commit/tag/push before that review; do not start v0.3. Backend/API/dependencies unchanged; do not repeat full backend acceptance for this UI-only change.

GitHub delivery authorization (2026-12-03): owner explicitly requested adding the changes to GitHub. Ordinary commit/push of the current implementation to origin develop/v0.2 is authorized, superseding previous commit/push restrictions for this delivery only. Preserve master/v0.1.0; do not create v0.2.0 release tag or publish a release. Owner visual review remains the release gate.

## Active v0.3 authorization (2026-12-03)
Owner accepted v0.2 design/scaling and authorized its local release commit and annotated tag v0.2.0, followed by develop/v0.3 Metadata Management M01–M07. Preserve all stable tags/evidence. No push/publication; no v0.3.0 tag before owner UI review. Use isolated registered test resources only; never migrate protected PG5432. New instruction supersedes historical v0.2 gates above. Checkpoint in PROJECT_HANDOFF.md and NEXT_CHAT_PROMPT.md after each functional block.

Current v0.3 implementation: metadata modules in src/dataflow_manager/metadata and frontend/src/features/metadata; migration0003 only validated on the new registered v03 isolated stand. Commands/evidence: docs/v0.3/RUNBOOK.md, tests/v03/REPORT.md and ACCEPTANCE.md. Use tests/v03/live.py for reuse/preview, not create_stand.py on every run. Production code frozen after validation unless a concrete defect is found. Preserve tests/v02, tests/ui_scaling and tests/release_acceptance; v03 evidence has its own paths. No v03 commit/tag/push without new authorization; owner UI review remains release gate.

## Active v0.4 authorization
Owner completed v0.3 UI acceptance and authorized its local release commit/annotated tag, then develop/v0.4 ETL Pipeline Designer P01–P07. Parallel implementation and independent review explicitly authorized. Preserve stable tags and accepted evidence. No push/publication; no v0.4.0 tag before owner UI review. No ETL/SQL execution, no outbound pipeline-design connections; snapshots only. No protectedPG5432 migrations. New instruction supersedes historical v0.3 gates above.
