# Release v0.4.0

Владелец прямо разрешил release commit/tag и push. Python/frontend0.4.0; runtime delta относительно принятого development evidence — только строки версии (3sourcefiles). Адресная release-проверка:118backend+55frontendPASS, deterministicbuild/wheel/sdist/installedHTTPPASS;915releasefiles и774blobs из2unpushedancestorcommits проверены на13knownfixturesecrets,0совпадений. Evidence: release-preflight.json,release-build.json,release-backend.xml,release-frontend.json. Accepteddevelopmentbuild/integrity сохранены отдельно. Прежние owner-gate/push формулировки в отчёте ниже исторические; текущее разрешение их заменяет. Git branch develop/v0.4 и annotatedtag v0.4.0 фиксируют релиз; существующие stabletags не менять. v0.5 не начата.

---

# DataFlow Manager v0.4 — ETL Pipeline Designer

Статус: P01–P07 реализованы,22/22ACPASS, independent review APPROVE рекомендует техническую приёмку. Responsive visualdefects исправлены и перепроверены. Пользовательская оценка нового интерфейса ещё требуется; release tag v0.4.0, push и публикация не выполнялись.

## Реализованный продукт

Pipeline Domain хранит независимый от UI DAG, draft с optimistic revision и immutable версии. Service/UoW и migration0004 добавляют public.pipelines/pipeline_versions; UPDATE версии блокирует DBtrigger. Restore создаёт новую ревизию draft, история сохраняется. Canonical metadata binding содержит идентичность подключения/ревизии/снимка/объекта/атрибутов и замороженную структурную спецификацию; retention и удаление снимка не разрушают исторический plan. Currentvalidation отдельно выявляет SourceDELETE/PATCH и metadata drift, включая fingerprint ограничений/индексов. Новых outbound подключений при проектировании нет.

Единый registry содержит Source, Filter, Select, Transform, Cast, Constant, Join, Union, Aggregate, Sort, Distinct, Mapping, Target. Типизированный AST поддерживает атрибуты, константы, arithmetic/comparison/boolean/CASE/CAST, COALESCE/NULLIF/UPPER/LOWER/TRIM/CONCAT/SUBSTRING/ROUND/ABS/LENGTH и ограниченные dateoperations. Типы классифицируются guaranteed/risk/impossible; numeric overflow/precision/scale, NULL, length/timezone и фактические constraints требуют явно обозначенных runtimechecks. Это структурная спецификация будущего исполнения.

Frontend использует ReactFlow13.0.3 exact с портами, DAGpreflight, drag/multiselect/copy/paste/duplicate/delete/UndoRedo/grid/snap/pan/zoom/minimap/fit/autolayout/contextmenu. Inspector настраивает все13типов, ExpressionBuilder и Mapping с визуальными выбранными связями и полным табличным редактором. Каталог поддерживает CRUD/поиск/фильтр/сортировку/связанныеисточники, историю/compare/restore/import/export. Сохранены Console navigation/tabs/dirtyguards/Output/themes/scale/density; Inspector изменяется мышью и клавиатурой.

Backend authoritative validation проверяет ports/DAG/reachability/config/AST/атрибуты/types/Join/Union/Aggregate/Mapping/Target/bindings. Version фиксирует детерминированный logical plan v1 без layout/секретов. SQL Preview содержит только параметризованные SELECT-фрагменты/quoted identifiers и явно обозначенные logical/unsupported cross-source operations. Нет execution endpoint, целевых DML/DDL или чтения пользовательских записей. JSON import ограничен2MiB/200nodes/400edges/AST16depth/128nodes-expression/4000total; output schemas1600pernode/32000total, preview2MiB. Imported sourceidentities не считаются доверенными: explicitremap либо очищенные bindings invaliddraft.

API: `/api/v1/pipelines` list/create, `/{id}` get/patch/delete, registry/bindings/import, validate, versions/history/get, restore, duplicate, compare, export JSON/Markdown/SVG, version plan/preview. Safe errors и expected_revision409. Полный контракт — [SPECIFICATION](../../docs/v0.4/SPECIFICATION.md); запуск — [RUNBOOK](../../docs/v0.4/RUNBOOK.md); пример — [sample-pipeline.json](sample-pipeline.json).

## Фактические проверки

- Backend предыдущих версий:735passed в [backend-regression.xml](backend-regression.xml), metadata36passed в совместном [domain-api-regression.xml](domain-api-regression.xml). Итого771прежних тестов; новые v04domain/API82passed, общий backend853. Tests/integration исключены этого подсчёта и проверены отдельно.
- Реальная прежняя integration22passed на новом PG18 после migration0004: [legacy-integration.json](legacy-integration.json).
- Frontend55passed, без failed/skipped: [frontend.json](frontend.json). Включены реальные ReactFlowmount, Providerquerycache и deferred-save/publish/binding/offlineReload regressions.
- Реальная storageintegration11сценариев PASS: [storage-results.json](storage-results.json). NonadminTLS catalog/compositePK→binding, sourceNOLOGIN beforedesign, CRUD/invaliddraft, immutabletrigger55000, версии/plan/preview, конкурентныйexpectedrevision, restore/compare/duplicate/import/remap, retention, CHECKdrift, SourcePATCH/DELETE. Отдельная threadedгонка подтверждает FORSHARE publication до ожидающего SourcePATCH; historicalplan не меняется.
- RealHTTP+Browser: [live-results.json](live-results.json). Сначала прежние UIcreate/check/edit/canceldelete/delete; затем две реальные collection и отключение новой SourceDB ALLOW_CONNECTIONSfalse. All13components14nodes version/plan/preview по сохранённым снимкам. Browser newdraft/add/connect/cycle/UndoRedo/delete-save/realSourceBinding/save/import/conflict/Inspector/plan/preview/themes/scales. 0 sourcePOST,0pageerrors; после проектирования0source sessions. Собственные UUIDfixtures/API очищены.
- Preview command startup/cleanup: [preview-results.json](preview-results.json). Свежие syntheticTLS, identity gate и flock; пароль/ключи/rawdiagnostics остаются private.
- Две одинаковые frontend builds, wheelPython/static hashes, installedHTTP/SPArouting, sdist migrations/frontendsource/lock/config/buildscript allowlist: [build.json](build.json). `uv sync --locked --offline`, `npm ci` фактически выполнены; npm audit0vulnerabilities. Node scripts используют local24.23.0. Внешний npmbootstrap на hostNode23 предупреждал EBADENGINE; рекомендован Node24.
- Независимый code review: [REVIEW](../../docs/v0.4/REVIEW.md). Все7MAJOR закрыты; независимая финальная сверка build/live/current hashes и accepted evidence выполнена. Security: [SECURITY](../../docs/v0.4/SECURITY.md). Целостность source/live/build, stabletags и0knownfixturesecretmatches: [integrity.json](integrity.json).
-78 screenshots: обе темы100/125/150 при1440×900, canvas/maximized/Source/Filter/Transform/Mapping/visualmapping/Target/history/plan/preview/catalog, плюс responsive1024×768/1280×800/1536×960/1792×1120/1920×1080. Галерея [index.html](index.html);6contact sheets и originals реально просмотрены. Short-height defect устранён: canvas≥100px и Save вviewport, максимизация увеличивает canvas; minimap скрывается на узком/короткомcanvas, controls остаются доступны. Проверены клавиатурное сохранение и Arrow resize Inspector. Замечания валидации раскрываются отдельной кнопкой.

## Ресурсы и ограничения

Новый UUID PG18run1d18ad97a7b848ef961af13688d650af, loopback60199, container7254e0bfdd14665ff85b87c6629de7b856b650bba66769272170cd45b3b77055. Полный публичный [реестр](resources.json). Контейнер/volume/network сохранены для ownerpreview; API/own sourceDB/reader/schemas/rows очищаются послекаждогопрогона. Protected5432/dataflow_pgdata/TASK004/старыеstands и действующие credentials не менялись.

v0.1.0/3da93cf, v0.2.0/3b5dd46 и v0.3.0/8dc9ea3 сохранены; последняя локальная фиксация выполнена по новому прямому распоряжению владельца. v0.4 изменения остаются reviewable без releasecommit/tag. Список: [changed-files.txt](changed-files.txt).

ETL execution, userrecords, targetwrites, scheduling и публичное развёртывание исключены. SQLpreview не гарантирует единый SQL для cross-source либо physicalruntime; customtypes консервативны. Runtime value checks обязательны. Migration0004 forward-only для защиты истории; rollback требует backup/restore отдельно разрешённой БД. Wheel включает runtime/static, migrations берутся из checkout/sdist. PG14 прежняя приёмка применима к байт-неизменённому metadata engine; v0.4 realstorage/source испытания выполнены наPG18.6. Production5432 не мигрирована.

Изолированная оценка: `uv --cache-dir .uv-cache run python tests/v04/live.py --preview`. Команда печатает динамическийloopbackURL; Ctrl+C очищает только собственные fixtures. Перед финальным v0.4.0 tag требуется пользовательская оценка конструктора. v0.5 не начата.
