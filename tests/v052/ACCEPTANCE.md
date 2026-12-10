# v0.5.2 — фиксированные35AC

**35/35 AC PASS — техническая приёмка подтверждённого профиля**; пользовательская оценка preview остаётся отдельной. Результаты/ограничения — [REPORT](REPORT.md). Final v0.5.2 tag/push/publication не выполнялись.

| ID | Критерий | Статус | Evidence / scope |
|---|---|---|---|
| AC01 | Обратно совместимое расширение SDK | PASS | backend.xml; migration-results.json; test_sdk.py |
| AC02 | Регрессия PG/CH/S3 | PASS | legacy-cross-platform-results.json; pg-regression-results.json; integration-results.json |
| AC03 | Oracle Check/security | PASS | oracle-results.json; backend.xml |
| AC04 | Oracle Metadata | PASS | oracle-results.json; oracle-metadata-extras-results.json |
| AC05 | Oracle batchread | PASS | oracle-results.json; oracle-edge-results.json |
| AC06 | Oracle Append/Upsert | PASS | oracle-results.json; engine-upsert-results.json |
| AC07 | SQLServer Check/security | PASS | mssql-results.json; mssql-extended-results.json |
| AC08 | SQLServer Metadata | PASS | mssql-results.json; mssql-metadata-extras-results.json |
| AC09 | SQLServer batchread | PASS | mssql-results.json; mssql-types-results.json |
| AC10 | SQLServer Append/Upsert | PASS | mssql-results.json; engine-upsert-results.json |
| AC11 | MySQL Check/security | PASS | mysql-live-results.json (mysql); backend.xml |
| AC12 | MySQL Metadata | PASS | mysql-live-results.json (mysql) |
| AC13 | MySQL batchread | PASS | mysql-live-results.json (mysql) |
| AC14 | MySQL Append/Upsert | PASS | mysql-live-results.json (mysql); engine-upsert-results.json |
| AC15 | MariaDB Check/security | PASS | mysql-live-results.json (mariadb); backend.xml |
| AC16 | MariaDB Metadata | PASS | mysql-live-results.json (mariadb) |
| AC17 | MariaDB batchread | PASS | mysql-live-results.json (mariadb) |
| AC18 | MariaDB Append/Upsert | PASS | mysql-live-results.json (mariadb); engine-upsert-results.json |
| AC19 | Native Type Mapping | PASS | docs/v0.5.2/NATIVE_TYPES.md; backend.xml; native live evidence |
| AC20 | Type compatibility | PASS | test_sdk.py seven-way Decimal49; native exact/negative types; cross-platform-results.json |
| AC21 | SQL Dialects/Preview | PASS | backend.xml dialect/compiler tests; native projection readers; browser-results.json |
| AC22 | Capability-aware planner | PASS | backend.xml; test_shared_review.py; engine-upsert-results.json |
| AC23 | Metadata/offline | PASS | migration-results.json; browser-results.json offline compare/export |
| AC24 | 16cross-platform flows | PASS | cross-platform-results.json — 16required flows, independent exactvalues |
| AC25 | Transactions/rollback | PASS | allfour native results constraint/rollback/concurrency/deadlocks; pg-regression-results.json |
| AC26 | Cancellation/recovery/unknowncommit | PASS | native cancel/actualcommitlostACK; backend.xml recovery/controller; pg-regression-results.json |
| AC27 | Resource limits/cleanup | PASS | native resource/admission/LOB/catalog bounds; backend.xml process limits; ledgers cleanup |
| AC28 | Capability/Target authorization | PASS | native forbidden/readonly/nonInnoDB/ambiguousTarget; backend.xml API/planner; engine-upsert-results.json |
| AC29 | Network/credentials security | PASS | backend.xml; native TLS/DNS/hostname/auth; test_tls_negotiation.py; integrity-results.json |
| AC30 | Connector Manager/forms | PASS | frontend-results.json; browser-results.json; visual-results.json |
| AC31 | Designer/Workspace | PASS | browser-results.json four explicit Upserts; cross-platform-results.json; frontend-results.json |
| AC32 | Themes/scaling | PASS | visual-results.json; screenshots/index.html; frontend-results.json |
| AC33 | Real integration/Browser | PASS | allfour native results; browser-results.json installed5PASS |
| AC34 | Regressionv01–v051 | PASS | backend.xml1119PASS; integration-results.json22PASS; legacy-cross-platform-results.json6PASS; migration-results.json |
| AC35 | Build/docs/independentreview | PASS | build.json; install/base/optional results; integrity-results.json; docs/v0.5.2/REVIEW.md; RUNBOOK/REPORT/profiles |

Final evidence: [independent review](final-review.json), [final doc build](final-doc-build.json), [integrity](integrity-results.json), [preview readiness](preview-readiness.json). PASS относится к явно ограниченным проверенным профилям; неизвестные версии/типы/операции отклоняются.
