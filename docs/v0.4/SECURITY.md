# v0.4 — Security review scope and evidence

Статус: backend/domain review и реальные испытания хранения выполнены. Документ описывает фактические границы реализации, а не итоговое независимое APPROVE или полную приёмку интерфейса. Browser E2E, визуальная оценка и screenshots учитываются отдельно в [матрице приёмки](../../tests/v04/ACCEPTANCE.md).

## Сохранённый локальный профиль

Принятая модель v0.1–v0.3 остаётся доверенной локальной: production обслуживает UI/API с одного loopback origin. `security/*`, `services/connection_check.py` и `api/browser_security.py` не изменены относительно `v0.3.0`. Сохраняются Fernet, TLS verify-full, DNS/IP allowlist, mixed-DNS fail-closed, pinned hostaddr, IPv4-mapped IPv6 policy, subprocess deadlines/cleanup и отсутствие SQL в Connection Check. Metadata refresh остаётся отдельной явной операцией v0.3.

Middleware проверяет канонический loopback Host, совпадение Origin по scheme/authority и Fetch Metadata, отклоняет неоднозначные заголовки; защита не ограничена CORS. Сохраняются CSP без внешних runtime-ресурсов, `nosniff`, `no-referrer`, `frame-ancestors 'none'` и `no-store`. Новые pipeline endpoints проходят ту же границу. Публичное сетевое развёртывание и многопользовательский доступ не входят в профиль.

## Локальные операции и неизменяемость

PipelineService использует существующий Service/UoW и служебный PostgreSQL. В pipeline-модуле нет подключения к зарегистрированным источникам, вызова collector/Connection Check или SQL execution endpoint. Привязка читается только из Metadata Repository; раскрытие и редактирование графа не обновляет метаданные скрытно.

Server-canonical binding содержит provenance и структурный excerpt: имена, типы, порядок, nullable/default-presence, identity/generated и ключи. Комментарии, выражения default и SQL definitions в excerpt не копируются. SHA256 fingerprint constraints/indexes позволяет обнаруживать их изменение без сохранения этих определений в pipeline. Новые/изменённые клиентские excerpts пересобираются сервером; точный ранее сохранённый excerpt может использоваться после retention.

Draft защищён `expected_revision` и блокировкой строки pipeline. При изменяющей операции проверяемые source rows блокируются `FOR SHARE` до commit: конкурентный PATCH/DELETE не проходит между проверкой и публикацией. Immutable version фиксирует definition, отдельный layout, validation, logical plan и preview. UPDATE версии запрещён DB trigger; у application role нет UPDATE grant на versions. Source/snapshot FK отсутствуют: прежние API удаления не блокируются, историческая структура переживает retention и Source DELETE.

Current validation отдельно выявляет удалённый источник, изменённую конфигурацию, отличия доступной структуры/ограничений и неполные метаданные. Новый scope или отсутствие доказательств видимости дают WARNING/unknown, а не автоматически «объект удалён». Исторический план не переписывается; его наличие не означает текущую актуальность внешней БД.

## Недоверенные definition и import

HTTP принимает строгий JSON: duplicate keys, non-finite numbers, неизвестные поля и неверные content types отклоняются. Ошибки имеют фиксированное безопасное описание без echo payload или raw driver exception. Запрещены credential fields, DSN/Fernet/private-key patterns, raw SQL и неизвестные функции. Это структурная защита, не универсальный классификатор секретов в произвольном пользовательском тексте.

Выражения — типизированный AST с разрешёнными операциями и функциями; `eval`/`exec` и вызов произвольного кода отсутствуют. Import проверяется тем же parser/validator. Импортированные source IDs и excerpts без явного server-resolved mapping удаляются; никаких сетевых действий при импорте нет. Невалидный безопасный draft сохраняется с ERROR, но публикация версии с ERROR запрещена.

| Граница | Фактический предел |
| --- | --- |
| HTTP body / definition | 2 MiB |
| Граф | 200 nodes, 400 edges |
| Выходная схема узла | 1600 attributes |
| Expression AST | depth 16, 128 nodes на expression, 4000 expression nodes суммарно |
| Общий JSON walk | depth 40, 100000 элементов; строка до 16384 UTF-8 bytes |
| Local repository SQL | statement timeout 5 s; lock timeout 2 s |
| Catalog/history pages | limit до 100, offset ограничен |
| SQL Preview | суммарно до 2 MiB SELECT fragments; остаток помечается logical operation |

Эти ограничения ограничивают сложность отдельных операций; новый фоновый runtime, очередь заданий или гарантия общего wall-clock SLA не вводятся.

## Plan, SQL Preview и экспорт

Logical Plan — детерминированная декларативная спецификация без layout, credentials и DSN. SQL Preview использует фиксированную грамматику, PostgreSQL quoting identifiers, разрешённые типы и отдельные параметры literals. Target даёт только логическое намерение Append/Upsert; DML/DDL не генерируется. Cross-source операции остаются отдельными фрагментами/логическими операциями, без FDW/dblink. Preview не передаётся DB driver и возвращает `executed:false`.

React отображает значения как текст; в новом модуле нет `dangerouslySetInnerHTML`/`innerHTML`. Markdown export экранирует HTML и Markdown metacharacters. SVG — статический XML с escaping labels, без scripts, foreignObject, внешних ссылок и ресурсов. JSON export содержит только разрешённую pipeline definition/layout; повторный импорт всё равно требует явного mapping. Реальные credentials, Fernet keys и ciphertext не загружаются в pipeline state/cache/export. Persisted frontend preference нового модуля — ширина Inspector, а не graph/credentials.

Структурная совместимость не гарантирует будущую обработку реальных значений. Overflow, loss of precision, NULL, уникальность и целевые ограничения остаются явными runtime checks/WARNING. REVIEW_REQUIRED может быть сохранён как проверенная структурная версия без ERROR; это не подтверждение успешного исполнения. Пользовательские records в v0.4 не читаются и не записываются.

## Фактические доказательства

[storage-results.json](../../tests/v04/storage-results.json): 11 реальных PG18-сценариев PASS; UUID fixtures очищены, cleanup PASS. Проверены nonadmin TLS catalog collection, safe bindings/composite keys, отключение LOGIN source reader до проектирования, CRUD/invalid draft, DB immutable trigger SQLSTATE 55000, optimistic concurrency, history/restore/compare, explicit import mapping/export, retention, CHECK drift, Source PATCH/DELETE и неизменность historical plan. Детерминированная threaded гонка подтверждает ожидание PATCH источника во время публикации version. Fixture tables остались пустыми.

[preview-results.json](../../tests/v04/preview-results.json) дополнительно фиксирует проектирование из сохранённых метаданных после `ALLOW_CONNECTIONS false` на отдельной source DB и отсутствие source sessions после проектирования. Это real smoke evidence; browser/screenshots данным документом не объявляются завершёнными.

Адресные HTTP/domain/storage-rule проверки: `tests/v04/test_pipeline_api.py`, `test_repository_rules.py`, `test_domain_core.py`, `test_expression_core.py`, `test_compiler_core.py`. Реестр retained infrastructure и cleanup: [resources.json](../../tests/v04/resources.json). Защищённые PostgreSQL5432, volume `dataflow_pgdata`, TASK-004 и принятую историю релизов эти испытания не изменяли.
