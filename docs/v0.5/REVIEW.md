# Независимый review DataFlow Manager v0.5

04.12.2026 · develop/v0.5 · baseline v0.4.0/c946a4b. Применён engineering:code-review. Reviewer не реализовывал production execution, не запускал PostgreSQL/Docker и не менял существующие ресурсы. Проверены execution domain/planner/profile/values/external/runtime/control/worker/runner/lease/controller/repository/API, migration0005, compiler integration и Execution UI; дизайн-review ниже сохранён как история.

## Заключение

**APPROVE — рекомендована техническая приёмка текущего DataFlow Manager v0.5 development build в принятом local profile.** Все implementation findings и evidence follow-up закрыты. Свежий installed Browser2E2E и изоляция preview artifacts независимо сверены; production bytes неизменны. AC27 может быть отмечен PASS. Owner UI review и разрешение release commit/tag остаются отдельными условиями; этот review не выполняет и не разрешает commit/tag/push/publication.

## Закрытые замечания реализации

- **R05-01:** typed materialization изменял Decimal1.5→integer2 до проверки. PG Mapping теперь проходит target_value перед insert; отдельные canonical target tables строятся до любых load. Explicit numeric→integer Cast отклоняется. Context-dependent Decimal.normalize заменён context-free format; независимый102-digit roundtrip точен.
- **R05-02:** повторная отмена могла потерять поздно созданный child. Cleanup принадлежит отдельной задаче, finish защищает spawn/reap/rmtree от повторных cancel. Независимый fake-spawn repro после исправления подтвердил удержание ownership, kill, reap и cleanup.
- **R05-03:** Upsert keys сравнивались до target normalization. Проверка выполняется по canonical checked values, включая numeric text canonicalization. Target collation и usable named nonpartial/nondeferrable default btree constraint проверяются, SQL использует ON CONFLICT ON CONSTRAINT. Исходный repro '01'/'1'→integer1/1 больше не обходит global duplicate check.
- **R05-04:** RUNNING→SUCCEEDED отсутствовал в state machine, normal controller success блокировался. Переход добавлен; real controlled Upsert подтверждает успешный durable outcome.
- **R05-05:** terminal cleanupFalse выпадал из recovery query. Теперь active включает его, restart сохраняет barrier, worker identity не стирается до confirmed cleanup. Root digest препятствует подтверждению cleanup по новому пустому каталогу; real changed-root/restart scenarios PASS.
- **R05-06:** service DB loopback alias мог обходить guard. Local localhost/127/IPv6 aliases нормализуются консервативно; защищённая БД reviewer не использовалась.
- **R05-07:** committed rows ошибочно приравнивались к submitted. Используются PostgreSQL affected rowcounts; unknown count отмечается отдельно, controller не превращает неизвестный count в точный0. Real BEFORE-trigger metrics scenario PASS.
- **R05-08:** ps TimeoutExpired выключал watchdog. Probe errors теперь инициируют cancel и grace hardkill; отдельный regression PASS.
- **R05-09:** UI разрешения второго режима терял первый. Подтверждение явно показывает сохраняемый набор modes той же revision/table; запрос передаёт этот набор.
- **R05-10:** поздний Prepare после unmount менял route. Mounted guard подавляет navigation/local state, сохраняя durable preparation и безопасное событие.
- **R05-11:** local CONCAT(boolean,…) давал trueX вместо PostgreSQL tX. Local combination fail-closed, native PG допускается; реальные PG14/18 native/local-rejected checks PASS.
- **R05-12:** failed extraction обнулял опубликованный rows_read. on_read считает фактически полученные строки до value validation. Независимый fake-PG+actualDuck test: published2/final3 при oversized third row; counter не уменьшается.

Дополнительно проверены received COMMIT rejection23/40001/40P01 с подтверждённым rollback, консервативный IN_DOUBT при потере подтверждения, durable intent до permission и outcome до ACK, независимые multiTarget outcomes и отсутствие auto retry. Безопасные endpoint descriptors заморожены в immutable specification; исторический UI не подменяет их текущим Source. Данные строк и credentials не проходят через public plan/events/history. Unknown outcomes и unconfirmed cleanup закрывают admission после restart.

## Фактически выполнено reviewer

- `uv --cache-dir .uv-cache run pytest tests/v05 -q`: **28 passed**,5.60s.
- `npm run --prefix frontend test -- --run`: **61 passed**,8files.
- Ранее в ходе review выполнены адресные pure repro до/после исправлений: Decimal coercion,102-digit Decimal, normalized duplicate keys, repeated cancellation/spawn ownership, local boolean CONCAT и partial extraction metrics. Они не запускали внешние БД.
- Независимая SHA256 сверка: **60Python-модулей и7static assets** совпадают между текущими src/frontend-dist, build.json, фактическим wheel0.5.0.dev0 и установленной `.release_install_verify/v05env`. Installed package не editable.

## Сверенные реальные evidence

Полную регрессию и реальные стенды reviewer повторно не запускал; ниже — прочитанные artifacts основного агента, сверенные с harness/code и финальным installed package.

| Evidence | Результат |
|---|---|
| backend.xml |881passed; failures/errors/skipped0;77.176s |
| first-append-results |5PASS, actual30005rows/Decimal/Unicode/timezone, controlled rollback/success/history |
| scenarios-results |3PASS: all13nodes PG14,PG18,cross-source; independent exact values |
| semantics-results |6PASS:20-column known values, native/local differences rejected |
| relations-results |11PASS: composite inner/left/right/full,Union ALL/DISTINCT,decimal aggregates,quoted Upsert |
| controls-results |18PASS: defaultdeny, privileges/network/drift, exact conversions/global keys,empty input,deadline/cancel/disk/memory/trigger metrics |
| faults-results |7PASS: constraint/deferred COMMIT rejection,PARTIAL,cancel,lost actual commit→IN_DOUBT,restart/operator attestation,worker crash |
| admission-results |8PASS: oneactive+queue4,ownerlock,immutable spec,unavailable Source,PATCH/DELETE/revoke,changed root |
| api-crash-results |2PASS: actual API SIGKILL/durable recovery, new explicit ETL after confirmed cleanup |
| browser-results |2expected/0skipped/0unexpected/0flaky; installed wheel CRUD/Check/actualmetadata + cross-sourceETL; exact Target verified |
| runbook verifier |empty Target before Start, exact result after Start; example-execution.json |
| build/install |two identical frontend builds; wheel Python/static/HTTP smoke; sdist safe; lock-installed runtime, editable_source_used=false |

У перечисленных real suites cleanup PASS/cleanup_errors=[]; protected_resources_touched=false. Это профиль синтетических зарегистрированных ресурсов, не испытание защищённой127.0.0.1:5432. Предыдущие stable tags/evidence должны оставаться неизменными при окончательной integrity-сверке.

## Визуальная проверка

Reviewer фактически просмотрел contact-dark-150.png, contact-light-125.png и contact-responsive.png: основные7вкладок, каталог, grant/prepare/start confirmation, narrow/HiDPI profiles. Строки/таблицы прокручиваются, действия не перекрыты, graph показывает читаемые physical stages при независимом canvas zoom/pan/minimap. Физическую оценку ноутбука владельцем эти изображения не заменяют. Все58screenshots в двух темах/scales100/125/150 сохранены; просмотр всей галереи основным агентом фиксируется отдельно.

## Границы заключения

Trusted local singleAPIworker/macOS/Python3.12, pinned DuckDB2.0.1 и проверенные PG14/18. Structural-valid v04 version не обещает исполнение вне опубликованного physical profile. Нет distributed snapshot/transaction, exactly-once, automatic retry/resume/compensation или публичного deploy. Darwin AS hard cap не обещается; OS swap/physical wipe/внешние PG audit и нетранзакционные trigger/default effects — оговорённая доверенная граница. Эти ограничения соответствуют scope, не являются открытыми дефектами.

## Evidence follow-up после первоначального verdict

Обнаружен дефект только harness: preview использовал Harness('browser') и мог перезаписать browser-results.json. Production не менялся, поэтому code review и остальные suite results применимы. Harness разделён на preview/browser output paths. **CLOSED04.12.2026:** fresh Browser start2026-12-04T07:23:00.452Z —2expected/0skipped/0unexpected/0flaky, installed_wheel_runtime=true, CLIempty/actualPASS, cleanupPASS/errors[]. Preview-isolation PASS: SHA256browser before/after/current совпадает (51d4b42d…eb6b47), separate report=true, preview APIready. Visual-review подтверждает обновлённые58originals/7contacts, integrityPASS и production105hashes совпадают с текущими файлами. Reviewer сверил эти JSON; повторный просмотр всей галереи выполнен основным агентом. Example/REPORT обновлены на run375d55c3-e56e-495f-b574-039e1067ffae. Окончательный technical APPROVE восстановлен. Повтор полной backend regression для исправления пути test artifact не требуется.

## Итоговая acceptance-сверка

Финальные REPORT/RESOURCES/28AC, API/SECURITY/SPECIFICATION/RUNBOOK, README/CHANGELOG/RELEASE_NOTES прочитаны и согласованы с фактическим runtime и saved evidence. Все27 остальных AC имеют предметные доказательства; reviewer не расширяет их до публичного deployment, полной SQL-equivalence или hard realtime. Установленный wheel Browser2PASS и verifier empty-before/actual-after подтверждают полный documented path grant→prepare→explicitstart→Target; обычная регистрация/Designer save не исполняют ETL.

Повторный финальный build.json PASS: две одинаковые frontend builds, wheel Python/static совпадают, installed HTTP smoke PASS, sdist без runtime secrets/cache. Reviewer независимо повторил byte comparison60Python+7static current/build/wheel/installed: **0mismatches**. Integrity production map105paths также совпадает с текущими файлами. Reinstall выполнен основным агентом из lock, runtime не editable. Docs-only изменение этого заключения не требует нового runtime прогона при сохранении production bytes.

integrity-results.json PASS: stable commits/tag objects v0.1.0–v0.4.0 сохранены; предыдущие locked dependencies не обновлены, добавлен DuckDB2.0.1;10knownprivatefixture secret values не найдены в1066public files/wheel/sdist. Reviewer дополнительно выполнил git diff против v0.4.0 по tests/release_acceptance,v02,v03,v04,ui_scaling — diff пуст. Нового release commit/tag/push не создавалось.

resource-audit-results.json PASS:12ownedworker roots проверены, remainingtemp0, execution fixture history0, service migration0005, protected_resources_touched=false. integration-results.json подтверждает отдельно22passed и posttest_log_audit passed. frontend-results.json подтверждает61passed/8files; reviewer повторил61PASS самостоятельно. visual-review.json фиксирует фактический просмотр всех58originals/7contacts основным агентом; три independently viewed contact sheets и границы spotcheck описаны выше.

С учётом закрытых дефектов и перечисленных результатов **рекомендована техническая приёмка v0.5 / AC27 PASS**. Это принятие проверенного development artifact, без финального tag и без подмены требуемой пользовательской оценки Execution UI.

---

## История design review

# Независимый review v0.5 — ETL Execution Engine

Статус: **DESIGN REVIEW / acceptance PENDING**. Новый owner scope передан основным агентом: исполнение сохранённой immutable версии, PostgreSQL pushdown и ограниченный cross-source DuckDB, default-deny read/write grants, explicit target confirmation, bounded isolated worker, durable runs/queue/target outcomes и commit ambiguity recovery. Production implementation ещё не проверена. Reviewer не менял production, не запускал PostgreSQL/Docker и не использовал существующие ресурсы. v0.5 commit/tag/push данным review не разрешаются.

Ниже — ограниченные требования к объявленным свойствам, а не новые продуктовые модули. Это риски дизайна, не утверждение о найденных дефектах ещё не написанного кода.

## 1. Physical plan и типы

v0.4 structural-valid version не равна executable version. Нужен отдельный fail-closed classifier по каждой операции/AST/type/cast: PG pushdown, подтверждённый Duck profile либо execution_unsupported до target DML. Preview SQL не является физическим контрактом. Исторический logical plan не изменяется; сохраняются physical plan/engine profile/version и исходный immutable version identity.

Критический пример: v0.4 Mapping компилирует CAST(expr AS varchar(n)/numeric(p,s)). PostgreSQL может обрезать/округлить значение прежде, чем runtime engine проверит потерю. Runtime checks должны видеть исходное значение до coercion; либо такая risk-конверсия отвергается до load. Нельзя объявить STRING_LENGTH/precision check исполненным после потери информации. Это касается и Cast node, и expressions, и Union coercion.

Для source streams указывается snapshot consistency: один REPEATABLE READ на подключение; глобальная согласованность разных PostgreSQL не обещается. Ветвящийся Source читается один раз или под одним snapshot, иначе две ветви могут видеть разные строки. Все read/transform результаты и runtime value/uniqueness checks завершаются до первого target load. Ошибка позднего source не оставляет ранних target writes.

## 2. Минимальный доказуемый DuckDB profile

Допустим bounded whitelist по операциям и типам; остальные structurally-valid операции остаются явно unsupported, без неявного fallback с другими результатами. Начальный узкий профиль может переносить nullable boolean и signed integers, а text — как непреобразуемые payload values. Text comparisons/sort/group/distinct требуют отдельно подтверждённой collation semantics. NUMERIC, floating NaN/Infinity, timezone/interval, custom/array/domain types и locale-sensitive functions не следует автоматически считать эквивалентными PostgreSQL.

Для каждой разрешённой комбинации нужны differential assertions с фактической pinned DuckDB и реальными PG14/18: значения, result type, nullability и ошибка. Минимальные строки: NULL/three-valued boolean, отрицательные значения, min/max integer/overflow, duplicate rows/keys, empty inputs, outer-join unmatched rows, Union ALL/DISTINCT, count versus sum on empty stream, explicit NULLS FIRST/LAST. Для unordered outputs сравнивается multiset, не случайный порядок. Sort ties не обещают детерминированный порядок без полного ключа.

Оператор `/` нельзя переносить буквально: DuckDB `/` даёт floating division для integer, PostgreSQL integer `/` отбрасывает дробную часть к нулю. Decimal limits/casts/rounding также не совпадают автоматически. Конкретный профиль должен использовать проверенную компиляцию или отвергать этот AST. Primary references: [DuckDB numeric operators](https://duckdb.org/docs/lts/sql/functions/numeric), [DuckDB numeric types](https://duckdb.org/docs/current/sql/data_types/numeric), [PostgreSQL18 numeric operators](https://www.postgresql.org/docs/18/functions-math.html). Online current docs не заменяют проверки установленной pinned версии.

In-process DuckDB SQL — только сгенерированная закрытая грамматика и bound literals. Отключаются external access и extension autoload/install; нет ATTACH/COPY/read_csv/httpfs/user paths/PRAGMA из definition. Private temp directory принадлежит run, cleanup проверяет границы и не следует symlinks. memory_limit DuckDB не объявляется полным process memory limit: остаются process/deadline/row/byte/disk caps и streaming PG named cursors, без неограниченного libpq fetchall.

## 3. Policy и preflight

Read/write authorization — default-deny независимо от connect allowlist. Grant и confirmation относятся к конкретным source revision, target object/mode и physical specification; queued run повторно проверяется перед launch. Достаточна принятая trusted-local модель, не требуется вводить multiuser IAM. Политика отзыва для уже стартовавшего run должна быть определена, а не подразумевать мгновенную отмену.

Preflight сверяет реальные columns/types/nullability/generated/identity/unique constraints/privileges. Для Upsert учитываются INSERT/UPDATE/SELECT column privileges, точный nonpartial/nondeferrable usable conflict key и nullable keys. RLS/triggers не обходятся; transactional failure откатывает target. Они не означают, что submitted rows всегда равны affected rows: метрики маркируются точно.

Schema preflight без relation lock — TOCTOU: DDL между проверкой и load меняет подтверждённую структуру. Target preflight/lock/load/COMMIT выполняются в одной target transaction, с bound lock/statement waits и стабильным порядком locks. Source catalog validation и SELECT аналогично относятся к одной read transaction. Source/configuration revision проверяется перед извлечением credentials/launch; новый PATCH не подменяет frozen run target.

Incoming Upsert uniqueness проверяется для всего materialized output, а не отдельно в каждом batch. Сравнение ключей соответствует target type/collation; Python/Duck equality не заменяет nondeterministic PostgreSQL collation. Если профиль не умеет воспроизвести это, ключ не допускается. Отдельные batches одного target не получают отдельные commits.

## 4. COMMIT_INTENT и recovery

Нормальный протокол: worker загружает target transaction → сообщает intent → API фиксирует intent в service DB и действительно завершает COMMIT → выдаёт ACK именно этому run/target/sequence → worker COMMIT target → безопасный commit result → durable target outcome. ACK до durable service commit недопустим. Повторный intent/ACK не создаёт второй COMMIT и не меняет чужой target state.

При потере ACK worker не делает COMMIT и не retry. При потере результата уже разрешённого COMMIT outcome остаётся **IN_DOUBT**, даже если worker убит: сервер мог принять COMMIT. Прерванный клиент не доказывает rollback. Операция никогда не объявляется exactly-once без отдельного transactional target marker, которого текущий scope не требует. Ручное разрешение сомнения не выполняет DML повторно автоматически.

Advisory owner lock API освобождается при crash, но orphan worker мог уже получить commit permission. Поэтому восстановление сначала обнаруживает unresolved intents и ставит durable recovery barrier; новое владение lock не является разрешением запустить следующий run/retry. Barrier должен переживать restart и не обходиться новым API process. Достаточен консервативный global barrier, не требуется распределённая координация.

До intent cancel/EOF ведёт к rollback после подтверждённого reap. После intent/ACK гонка cancel/COMMIT отражается фактическим success либо in_doubt, а не ложным cancelled. Parent-loss stdin EOF и independent worker wall-clock fence ограничивают orphan lifetime; fd inheritance исключён. Каждый target outcome независим: ранее committed target не становится rolled_back при ошибке следующего. Общий PARTIAL/FAILED/CANCELLED status не скрывает уже committed targets.

## 5. Queue, process и безопасная история

Один active/queue4 реализуются атомарно в DB под session-owned advisory lock; lock connection не возвращается в pool пока scheduler владеет им. Изменения run/target state проверяют owner/run/expected transition; stale worker events не перезаписывают terminal outcomes. Run admission не делает автоматический retry изменяющего запроса; double-submit guard/idempotent admission не должен превращаться в повтор ETL.

Credentials передаются только по stdin в worker с clean environment, не попадают в durable plan/history/events. stderr подавлен/редактируется безопасным fixed-code classifier. SQL parameter values, user rows и driver exception messages не должны утекать в Output/HTTP traces. stdout protocol ограничен bytes/event count, использует закрытые event schemas и отдельно проверяет последовательность intent/ACK.

Resource limits охватывают все read/transform результаты и target batches, temp disk и cleanup. Отмена scheduler не отменяет reaper; slot не используется повторно до подтверждённой остановки child либо остаётся quarantined. Shutdown/recovery cleanup не повреждает чужие файлы, процессы или предыдущие retained resources.

## Адресные обязательные доказательства для этих свойств

1. Unsupported engine/type/AST и drift/grant denial останавливаются до target writes; target count/sentinel неизменны.
2. Все reads завершаются перед load; source2 failure не оставляет target1 rows.
3. Target batch2 failure откатывает batch1 того же target; Upsert duplicates через границу batches отвергаются.
4. Crash API до intent, после durable intent до ACK, после ACK до commit result; restart сохраняет barrier/in_doubt без retry.
5. Cancel/EOF во время read/load/intent/commit; outcome не противоречит реальным target rows и durable statuses.
6. Multi-target partial outcome, bounded queue/concurrent admission и stale event rejection.
7. Pinned Duck/PG differential matrix для фактически разрешённого профиля; отрицательные/NULL/overflow/empty cases, не только happy path.

Это минимальная проверка обещанных runtime свойств. Полная PostgreSQL эквивалентность DuckDB, distributed transaction, exactly-once и новые публичные deployment свойства не добавляются.
