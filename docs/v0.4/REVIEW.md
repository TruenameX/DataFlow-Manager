# Независимый review v0.4

03.12.2026 · develop/v0.4 против v0.3.0. Production-файлы reviewer не изменял; инфраструктуру не запускал. Scope: SPECIFICATION, strict definition/AST/types/DAG/mapping/upsert, bindings, repository/service/API, migration0004, SELECT-only compiler и frontend pipeline workspace.

## Вердикт

**APPROVE — рекомендована техническая приёмка текущего DataFlow Manager v0.4 development build.** Все семь MAJOR замечаний закрыты; обязательные code/tests/storage/browser/visual/build/integrity evidence завершены и сверены с окончательным production snapshot. Открытых BLOCKER/MAJOR замечаний в просмотренном scope не осталось; AC22 может быть отмечен PASS на основании этого независимого review. Оценка нового интерфейса владельцем и разрешение release commit/tag остаются отдельными условиями выпуска; никакого commit/tag/push/publication этот review не выполняет и не разрешает автоматически.

## Findings и проверка исправлений

### R04-01 · MAJOR · CLOSED · удаление узла блокирует сохранение

`frontend/src/features/pipelines/Designer.tsx:299` и `:523`: remove/onNodesChange удаляют definition.nodes/edges, но сохраняют layout.nodes удалённого узла. `src/dataflow_manager/pipelines/service.py:38` отклоняет layout IDs вне definition. Создать узел → удалить → Save возвращает invalid_definition. Требуется pruning layout во всех путях удаления и behavior delete→save regression. **Проверено исправление:** pruneLayout вызывается в remove, ReactFlow remove и перед save; новый behavior test действительно проверяет definition и layout отправленного PATCH.

### R04-02 · MAJOR · CLOSED · поздний Save теряет более новые изменения

`frontend/src/features/pipelines/Designer.tsx:241`: save фиксирует d перед PATCH, а name/description/Inspector/canvas остаются editable. accept(p) безусловно заменяет draft и снимает dirty. Задержать PATCH → Save → изменить имя/конфигурацию → завершить PATCH: новая правка стирается. Save version снимает busy после внутреннего save до publish/get, оставляя ещё одно такое окно. Нужна сохранность более новой draft generation либо полный editing lock на весь цикл и lifecycle guard; regression с deferred response. **Проверено исправление:** единый busyRef охватывает PATCH/publish/GET, mounted guard исключает поздний accept после unmount; name/description disabled, toolbar/body inert, change/keyboard guards используют актуальный ref. Адресные tests задерживают Save и publish, проверяют блокировку клавиатуры/полей и отсутствие повторного открытия tab после unmount.

### R04-03 · MAJOR · CLOSED · ложная гарантированная numeric совместимость

`src/dataflow_manager/pipelines/expressions.py:41` и `types.py:85`: arithmetic/common_type возвращает исходный constrained typmod, если оба аргумента одного типа. Pure reproduction: numeric(5,2)999.99 + numeric(5,2)999.99 → inferred numeric(5,2), runtime checks=[], compatibility к numeric(5,2)=guaranteed, хотя1999.98 не помещается. Нужен консервативный тип результата без исходного typmod или обоснованное расширение и соответствующий mapping runtime check. Проверить ROUND/CASE/COALESCE, float modulo и invalid text(5) type: эти соседние случаи первоначально также получали неверную signature/type validity. **Проверено исправление:** binary numeric и ROUND дают unconstrained numeric с runtime requirement, float modulo отклонён, text typmod не считается известным допустимым типом. CASE/COALESCE сохраняют typmod только для неизменённых одинаковых ветвей, nested arithmetic теряет его. Семь новых numeric/type regressions PASS; исходный false-guarantee case теперь mapping risk.

### R04-04 · MAJOR · CLOSED · late binding response восстанавливает старую копию графа

`frontend/src/features/pipelines/BindingPicker.tsx:44` вызывает captured onChange после await без проверки актуальности. `Designer.tsx:835` callback создаёт новую definition из captured draft. Задержать /bindings → переключить node/править граф → завершить старый запрос: callback старого Inspector может перезаписать последующие изменения. Требуются актуальная picker/node generation и применение patch к последнему draft; regression deferred binding response после node switch/edit. **Проверено исправление:** BindingPicker использует mounted/generation и latest callback, смена source/snapshot инвалидирует pending selection; Inspector keyed node ID размонтирует прежний picker. Designer применяет node patch к current draft и проверяет существование node. Адресный test подтверждает latest callback и игнорирование ответа после unmount.

### R04-05 · MAJOR · CLOSED · ReactFlow selection rerender loop

Реальный browser выявил цикл185 на пустом draft. nodes/edges теперь memoized, selectionChanged имеет стабильный useCallback и сохраняет прежний selection reference при равных IDs. `frontend/tests/pipeline-flow.test.tsx` действительно монтирует actual @xyflow/react, не его mock; проверяет открытие пустого canvas и один validation request. Исправление прочитано независимо.

### R04-06 · MAJOR · CLOSED · cache observer возвращал старую revision

После accept(PATCH revision2) q.data effect мог прочитать старый session bufferrevision1. accept теперь синхронно пишет buffer/current перед cache update. Designer использует тот же provider QueryClient, который читает useQuery; regression больше не изолирует mutation cache от query observer. Delete/save behavior подтверждает revision2 в UI и buffer, dirty=false. Explicit reload также принимает успешный refetch даже при неизменившемся payload; отдельный test покрывает этот случай.

### R04-07 · MAJOR · CLOSED · failed reload принимает старый cached data

`frontend/src/features/pipelines/Designer.tsx:693` проверяет result.data до result.error. TanStack Query сохраняет cached data при неуспешном refetch. Dirty conflict draft → API offline → «Перезагрузить сохранённый draft»: stale data попадает в accept, новая локальная правка теряется и error очищается, хотя GET не завершился успешно. Требуется проверять error/isSuccess до принятия data; regression failed refetch с сохранённым cache должен оставить dirty buffer и safe error. **Проверено исправление:** result.error проверяется первым, accept разрешён только при isSuccess && data; новый behavior test действительно имеет первоначально заполненный query cache, затем отклонённый GET, и проверяет сохранность dirty/name/revision1 и safe error. Reviewer повторно выполнил frontend suite:55 passed,7files.

## Проверенные границы

Definition/parser запрещает неизвестные ключи/функции/raw SQL, ограничивает bytes/nodes/edges/AST и сохраняет incomplete draft отдельно от structural validation. DAG topological traversal и port cardinality проверяются. Mapping требует canonical binding и Target той же структуры; generated/identity ALWAYS запрещены, required/default/nullability и validated nondeferrable upsert keys проверяются. Типовые warnings не объявляются гарантией исполнения.

SQL preview строится закрытой грамматикой, идентификаторы quote, литералы parameters, Target только declarative; execution API/source network path в pipeline engine не найден. Cross-source операции остаются logical. Version row lock/expected_revision и immutable trigger проверены; source shared locks защищают publication от PATCH/DELETE. Excerpts allowlist исключает comments/default expressions/definitions/credentials; historical stored excerpt может пережить retention, current validation отделена от historical plan. Import стирает доверие к excerpts и требует explicit remap. SVG/Markdown escaping проверены.

Reviewer фактически выполнил `uv --cache-dir .uv-cache run pytest tests/v04 -q`: **82 passed**,1 Starlette deprecation warning. Это pure/API unit suite, не реальная storage/browser acceptance. Numeric reproduction выполнен прямым вызовом infer_expression/compatibility. После исправлений reviewer повторно выполнил frontend `npm run --prefix frontend test -- --run`: **52 passed** в6файлах. Поведенческие tests перечисленных исправлений реально прошли; инфраструктура reviewer не запускалась.


## Evidence на момент code-review APPROVE

Прочитаны `tests/v04/storage-results.json` (10фаз PASS, cleanup PASS) и preview-results.json (5фаз PASS, cleanup_errors=[]): реальные PG18 collector/saved bindings, отключение source до проектирования, immutable versions, concurrency/restore/import/retention/drift и no-execution assertions. Это результаты основного агента, не отдельный повтор reviewer. live-results.json пока содержит только pre-browser фазы; браузерный PASS не объявляется. Финальный acceptance verdict требует завершённого browser/visual/build/regression evidence, актуальной матрицы и соответствия окончательному production snapshot.


Последний узкий diff после R04-07 прочитан: порядок error/isSuccess корректен, новых production замечаний не найдено. Более ранние результаты52/54 не выдаются за итоговый count: актуальный независимый frontend run55passed. Фактический screenshot/hash/whole release acceptance будет дописан после окончания финального browser run.


## Финальная evidence-сверка P07

Проверен live-results.json:6фаз PASS, cleanup_errors=[], API/owned rows/sourceDB/reader удалены;79 production SHA256 совпадают с текущим деревом. browser-stats.json: legacy1 и pipeline1 expected, skipped0/unexpected0/flaky0. Дизайн выполнялся после отключения SourceDB; source POST0 и source sessions0 подтверждены harness. Storage11фаз PASS, включая source PATCH/publication race и no execution/data writes. Отдельная прежняя integration22passed с log audit PASS. XML:735прежних плюс118(metadata36+pipeline82)=853passed, failures/errors/skipped0; frontend artifact55passed/0failed. Reviewer повторно не запускал реальные стенды или полную регрессию.

Reviewer фактически просмотрел актуальные contact-light-125.png (12основных экранов) и screenshots/responsive-1024x768.png. Save остаётся видимым; toolbar прокручивается по горизонтали, narrow canvas использует controls2×2 без minimap; Inspector/palette можно свернуть и максимизация доступна. Ни overlapping action, ни недоступного критического действия в этих spotchecks не найдено. Все78screens/6sheets просмотрены основным агентом; reviewer не приписывает себе просмотр всей78галереи. Физическая оценка интерфейса владельцем остаётся отдельной.

Прочитаны финальные SPECIFICATION/RUNBOOK/SECURITY/REPORT/ACCEPTANCE. SQL-only/metadata-only границы согласованы с кодом и real offline assertions. Последние responsive CSS/defaultcollapsed details меняют UI и не требуют повторения прежней полной backend acceptance. На момент этой записи46Python hashes build/current/wheel совпали; static manifest ещё ожидает финального refresh после CSS. AC22 до refresh build/integrity остаётся PENDING, live SHA binding уже подтверждён.


## Итоговая техническая рекомендация

Финальный build.json после последних CSS PASS: две frontend сборки идентичны; installed wheel HTTP smoke PASS; sdist без runtime secrets/cache. Reviewer независимо сопоставил46Python-модулей и5static assets: текущие src/frontend-dist, build manifest и фактический wheel совпадают, mismatches0. Live79production SHA также совпадают. Integrity PASS фиксирует неизменность legacy security/metadata/dependencies и stable tags,13knownfixture secrets crosscheck0matches; дополнительно reviewer напрямую проверил отсутствие diff принятого evidence tests/release_acceptance,v02,v03,ui_scaling против v0.3.0. Обновление документации после этой записи не требует нового runtime прогона при сохранении production bytes.

С учётом уже сверенных853backend/55frontend/22legacy integration/11storage и обеих real browser серий, визуальных spotchecks, безопасной локальной production-схемы и закрытых замечаний **рекомендована техническая приёмка v0.4**. Это trusted local singleAPIworker profile, без execution/target writes/публичного deployment. Неполные metadata/customtypes и будущие runtime value checks явно ограничивают смысл плана; SQL Preview не исполняется. Owner UI review остаётся release gate; v0.4.0 tag пока отсутствует.
