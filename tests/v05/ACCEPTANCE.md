# v0.5 — фиксированная матрица28AC

**Техническая приёмка:28/28PASS, independent review APPROVE.** Проверен ограниченный local runtime profile. Новый интерфейс ещё требует пользовательской оценки; tagv0.5.0/push не выполняются. [Подробный отчёт](REPORT.md), [независимый review](../../docs/v0.5/REVIEW.md).

| ID | Критерий | Статус | Evidence |
|---|---|---|---|
| AC01 | Run model/history | PASS | backend.xml; first-append-results.json; api-crash-results.json |
| AC02 | Immutable executable specification | PASS | admission-results.json: database trigger55000; example-execution.json |
| AC03 | Physical planner | PASS | test_planner.py; scenarios-results.json; example-execution.json |
| AC04 | Readiness/schema drift | PASS | controls-results.json; admission-results.json; real repeated preflight |
| AC05 | Safe PostgreSQL extract | PASS | scenarios/semantics/relations; readonly RR cursor; security+regression |
| AC06 | Batching | PASS | first-append-results.json:30005rows/4batches/peak10000/629000bytes |
| AC07 | All13components | PASS | scenarios-results.json; browser-results.json; example-execution.json |
| AC08 | Cross-source transforms | PASS | scenarios-results.json; relations-results.json; Browser fullETL |
| AC09 | Types/expressions semantics | PASS | semantics-results.json; relations-results.json; controls exact conversions |
| AC10 | Append | PASS | first-append-results.json:30006actualrows with sentinel |
| AC11 | Upsert | PASS | first-append-results.json; controls compositekey/canonicalduplicates; Unicodeconstraint |
| AC12 | Write authorization | PASS | controls defaultdeny/network/privileges; admission PATCH/DELETE/revoke; Browser confirmations |
| AC13 | Transactions/rollback | PASS | faults-results.json: constraint/deferredCOMMITrejection/cancel rollback |
| AC14 | MultipleTargets | PASS | faults-results.json: firstCOMMITTED/secondROLLED_BACK→PARTIAL and exactrows |
| AC15 | IN_DOUBT/no retry | PASS | faults lostcommit/restart/manualattestation; api-crash samekey no replay |
| AC16 | Resources/concurrency | PASS | controls memory/disk/deadline; admission queue4/singleowner; test_runtime_safety |
| AC17 | Admission/start | PASS | admission-results.json; first_append idempotency; Browser only1explicitStart |
| AC18 | Cancel/cleanup | PASS | controls/faults/admission/api-crash cleanupPASS; repeatedcancel unit |
| AC19 | Crash recovery | PASS | api-crash-results.json; faults restartbarrier; admission workspace_root_digest |
| AC20 | Execution workspace | PASS | browser-results.json;58screenshots; frontend61PASS |
| AC21 | Actual metrics/outcomes | PASS | controls suppressingtrigger affected0; example-execution; faults unknown/PARTIAL |
| AC22 | Safe events | PASS | test_api.py; browser record projection; fixed descriptions; integrity-results.json |
| AC23 | Prior security contracts | PASS | backend881/legacyintegration22; Browser CRUD/Check/actualMetadata; SECURITY.md |
| AC24 | Real PG/browser integration | PASS | PG14.17/18.6 realresults; installedwheel Browser2PASS |
| AC25 | Themes/scale/readability | PASS | visual-review.json:58originals/7contacts actuallyviewed,100/125/150+Retina |
| AC26 | Regression v01–04 | PASS | backend.xml881PASS; frontend-results.json61PASS; integration-results.json22PASS; Browser legacy |
| AC27 | Build/docs/review | PASS | build.json; install-results.json; integrity-results.json; docs/v0.5/REVIEW.md |
| AC28 | Full install/run/ETL runbook | PASS | install-results.json; browser-results.json installed CLI empty/actual verifier; RUNBOOK.md |
