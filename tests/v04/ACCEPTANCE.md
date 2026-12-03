# v0.4 — Acceptance Matrix

22/22 технических критериев PASS. Independent review APPROVE. Пользовательская оценка нового интерфейса и release tag — отдельный следующий шаг.

| ID | Критерий | Статус | Evidence |
|---|---|---|---|
| AC01 | CRUD/drafts | PASS | storage-results.json; live-results.json |
| AC02 | Immutable versions/restore | PASS | storage-results.json; domain-api-regression.xml |
| AC03 | Independent domain | PASS | docs/v0.4/SPECIFICATION.md; domain-api-regression.xml |
| AC04 | Metadata integration | PASS | storage-results.json; live-results.json |
| AC05 | Visual graph editor | PASS | live-results.json; screenshots/manifest.json |
| AC06 | All13components | PASS | sample-pipeline.json; domain-api-regression.xml; frontend.json |
| AC07 | Node configuration/outputschema | PASS | domain-api-regression.xml; frontend.json; screenshots |
| AC08 | Expression Builder | PASS | domain-api-regression.xml; frontend.json; screenshots/*expression.png |
| AC09 | Type compatibility | PASS | domain-api-regression.xml; storage-results.json |
| AC10 | Attribute Mapping | PASS | frontend.json; screenshots/*mapping-visual.png; live-results.json |
| AC11 | Graph validation | PASS | domain-api-regression.xml; live-results.json (cycle rejected) |
| AC12 | Config/expression validation | PASS | domain-api-regression.xml; frontend.json |
| AC13 | Logical Execution Plan | PASS | storage-results.json; live-results.json; sample-pipeline.json |
| AC14 | Safe SQL Preview | PASS | domain-api-regression.xml; storage-results.json; screenshots/*sql-preview.png |
| AC15 | Import/export | PASS | storage-results.json; live-results.json; frontend.json |
| AC16 | Metadata changes/history | PASS | storage-results.json (retention/drift/PATCH/DELETE/race) |
| AC17 | Undo/Redo/workspace | PASS | live-results.json; frontend.json |
| AC18 | Themes/scale/readability | PASS | screenshots/manifest.json; visual-review.json |
| AC19 | Security/noexecution | PASS | docs/v0.4/SECURITY.md; integrity.json; storage-results.json |
| AC20 | RealBrowser/integration | PASS | storage-results.json; live-results.json; browser-stats.json |
| AC21 | Regressionv01–03 | PASS | backend-regression.xml; domain-api-regression.xml; legacy-integration.json; live-results.json |
| AC22 | Build/docs/independent review | PASS | build.json; integrity.json; docs/v0.4/REVIEW.md; RUNBOOK |
