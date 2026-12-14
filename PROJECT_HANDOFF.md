# v0.5.4 · Object & File Storage · 13 декабря 2026

Текущая ветка develop/v0.5.4. Реализация F01–F09 остаётся в рабочем дереве, версия 0.5.4.dev0. Изолированный кандидат для оценки владельцем. [Приёмка](tests/v054/ACCEPTANCE.md) — 39 PASS и 1 PARTIAL. AC31 остаётся открытым из-за возможности кратковременного пика выделения памяти нативным декодером между проверками RSS. Использовать только проверенные синтетические наборы и доверенные профили. [Отчёт](tests/v054/REPORT.md) содержит 28 пар чтения и записи, 18 ETL со сверкой значений назначения, проверку восстановления, миграцию 0010, снимки Console и независимые заключения.

[Спецификация и ограничения](docs/v0.5.4/SPECIFICATION.md) · [Запуск preview](docs/v0.5.4/RUNBOOK.md) · [Идентификация собственных ресурсов](tests/v054/RESOURCES.md). Перед повторным использованием проверить сроки тестовых сертификатов и сессию MinIO. Не перезапускать запись при IN_DOUBT. Для расширения профиля недоверенных файлов нужно ограничение кратковременных выделений памяти до декодирования и отдельные испытания.

Аннотированный локальный тег v0.5.3 на ecc4892 зафиксирован с ограничениями. В прежней матрице остаются 32 PASS, 4 PARTIAL, 4 NOT VERIFIED. TERADATA-LIVE-ACCEPTANCE открыт, Teradata заблокирована. [Инцидент Vertica](tests/v053/SECURITY_INCIDENT.md) сохраняет AC33 v0.5.3 PARTIAL. Внешние копии диагностики исключить невозможно.

Пользовательская оценка v0.5.4 не зафиксирована. Не создавать финальный тег, не начинать v0.5.5, не выполнять push, публикацию или destructive Git. Защищённые PostgreSQL 5432, dataflow_pgdata, TASK-004, существующие данные и credentials не менять. Ниже приведены исторические записи.

---

# v0.5.3 · 13 декабря 2026 · условная готовность

**READY FOR RELEASE WITH DOCUMENTED LIMITATIONS**

**Ограниченный состав v0.5.3 — 10 проверенных коннекторов.** Greenplum, Vertica и StarRocks прошли реальные испытания. Семь ранее принятых профилей прошли регрессию. Teradata **NOT VERIFIED**. Установка драйвера не открывает подключения и ETL.

[Решение по составу](tests/v053/CLOSURE.md) · [32 PASS, 4 PARTIAL, 4 NOT VERIFIED](tests/v053/ACCEPTANCE.md) · [TERADATA-LIVE-ACCEPTANCE](docs/BACKLOG.md#teradata-live-acceptance) · [Инцидент Vertica](tests/v053/SECURITY_INCIDENT.md)

Контрольная точка — локальные изменения поверх `48de9ad` в `develop/v0.5.3`. Предыдущая доставка в master не включает эти исправления. Сохранить 0.5.3.dev0 до пользовательской оценки. Не создавать тег, не выполнять push или публикацию, не начинать v0.5.4. Не открывать Teradata без отдельной приёмки.

Исходные результаты — backend 1362, frontend 80, legacy 22, Browser 9/9, ETL 11/16, independent review APPROVE. Повторные проверки после усиления блокировок — backend 1368 и frontend 81. При подготовке локальной фиксации сверить версии, сборку и состав согласно [протоколу](tests/v053/CLOSURE.md). Не менять исторические evidence. Для preview проверить [реестр ресурсов](tests/v053/RESOURCES.md) и readiness перед запуском. Не запускать второй execution owner.

Ниже сохранены исторические контрольные точки.

---

# v0.5.3 — checkpoint реализации (11.12.2026)

Статус: **IMPLEMENTATION IN PROGRESS**, техническая приёмка 40AC не завершена. Ветка develop/v0.5.3; локальный baseline v0.5.2 — 4aef22a, annotated tag v0.5.2 сохранён, не отправлен. Версии 0.5.3.dev0 / 0.5.3-dev.0. Push/publication/final tag v0.5.3 не разрешены.

SDK расширен обратно совместимо; migration0009 проверена на синтетическом установленном v0.5.2 с сохранением источников, snapshots, pipelines и history. Greenplum7.1.0: 18 native,8 edge,9 pushdown PASS. Vertica25.4.0-0:25 native,23 unit PASS; benchmark10005 строк/21 COPY batches с независимой проверкой всех значений PASS. Их persistent стенды остановлены после native испытаний; следующие cross-platform проверки ещё необходимы. Registry включает только эти точные проверенные версии.

StarRocks4.0.18-bebaa45: реальный стенд готов (SQL TLS54981 / HTTPS54982), check/catalog подтверждены; полная native загрузка ещё проверяется. Teradata: официальный Express download требует авторизации, разрешённого локального дистрибутива нет; профиль **NOT VERIFIED**, создание рабочего подключения заблокировано. TLS wire tests не подменяют испытания БД.

Frontend77/77 PASS, production build PASS. Browser E2E, новые screenshots, installed package, полная regression и все доступные cross-platform потоки ещё не завершены. Независимый review выполняется; найденный дефект SR exact-version read gate исправлен, повторная проверка ожидается. Не приписывать владельцу пользовательскую UI-приёмку.

Evidence и собственные resources: tests/v053; нормативный scope docs/v0.5.3/SPECIFICATION.md. Protected5432/dataflow_pgdata/TASK004 не использовались. Старые Oracle/SQLServer persistent контейнеры временно остановлены для памяти; MySQL/MariaDB/ClickHouse tmpfs не перезапускать. Тяжёлые профили запускать последовательно, только по attested reference. Старые preview URL ниже исторические, не считать действующими.

Продолжение: завершить StarRocks native/benchmark → доступные cross-platform ETL и GP engine pushdown → regression семи прежних адаптеров → wheel/optional install → installed BrowserE2E и фактический просмотр обеих тем100/125/150/Retina → evidence/40AC/review → синтетический preview. Teradata blocker не останавливает независимые блоки; его непроверенные AC не объявлять PASS. v0.5.4 не начинать.

---

# Текущая авторизация v0.5.3 — MPP & Analytical Connectors

Владелец 11.12.2026 разрешил local release commit/annotated tag v0.5.2 и автономные A01–A09: исключительно Greenplum, Teradata, Vertica, StarRocks; необходимые зависимости, собственные изолированные стенды, real synthetic ETL, frontend/backend, исправления и independent review; независимые работы параллельно. Это распоряжение заменяет исторический запрет v0.5.3/tagv0.5.2 ниже. Не приписывать владельцу пользовательские испытания без evidence. Новая ветка develop/v0.5.3 после localbaseline. Никаких push/publication/destructive Git/final tagv0.5.3 до оценки; v0.5.4 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/данные/credentials не изменять. IBM Db2/Redshift/Doris исключены из активной roadmap. Новые scope/40AC: docs/v0.5.3/SPECIFICATION.md и tests/v053/ACCEPTANCE.md; пока IMPLEMENTATION IN PROGRESS, без ложногоPASS. Исторические checkpoints ниже подчинены текущей авторизации.

---

# Доставка v0.5.2 в GitHub — авторизация владельца 10.12.2026

Распоряжение «Внеси измнения в github» разрешает обычные commit/push текущей реализации в origin/develop/v0.5.2 и доставку существующего baseline tag v0.5.1. Это заменяет прежний запрет commit/push для этой доставки. Финальный tag v0.5.2, GitHub Release, публичное развёртывание и destructive Git не разрешены. Технические35AC PASS не являются пользовательской UI-приёмкой. Защищённые ресурсы не менять; v0.5.3 не начинать.

---

# Текущая авторизация v0.5.2 — Relational Connectors

Владелец 10.12.2026 разрешил local release commit/tag v0.5.1 и автономные R01–R09: Oracle, SQL Server, MySQL, MariaDB; зависимости, собственные изолированные стенды, real ETL, frontend/backend, исправления и независимый review; независимые блоки параллельно. Baseline v0.5.1/1f35a6f сохранён. Ветка develop/v0.5.2. Не приписывать владельцу пользовательские испытания без evidence. Никаких push/publication/destructive Git/final tag v0.5.2 до оценки; v0.5.3 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/данные/credentials не изменять. IBM Db2 исключён из действующей roadmap; исторические релизы не переписывать. Scope docs/v0.5.2/SPECIFICATION.md; fixed35AC tests/v052/ACCEPTANCE.md. Старые checkpoints ниже — история.

## Итоговый checkpoint 10.12.2026

**R01–R09 завершены;35/35 technical AC PASS.** Backend1119PASS/2warnings, frontend65PASS, legacyintegration22PASS,16newcrossflowsexact+6legacyexact,4engineUpserts, installedBrowser5PASS/noskips;86PNG фактическипросмотрены (обетемы100/125/150+Retina2x). Independentproduction/security иfinalartifactreviewAPPROVE, всеlocal linksresolved. Finaldocs/migrationSDIST+unchangedPython/assets/fullbase5extrasinstalled+100knownsecrets0publicmatchesPASS; stabletags/acceptedv01–v051evidenceсохранены. Подробностиtests/v052/REPORT.md,ACCEPTANCE.md иdocs/v0.5.2/RUNBOOK.md. Непроверенные версии/типы/operationsfailclosed, ограничениявindividualcompatibilityprofiles.

Активный установленный preview: http://127.0.0.1:51160/connectors ; pipelines http://127.0.0.1:51160/pipelines . Profileall,7Source types/currentFernet/savedsnapshots+4readyversion2nativeUpsertdemos;GEThealth/readinessPASS. PTYsession66483, harnessPID44243/API44310; текущаяidentity tests/v052/preview-reference.json иpreview-readiness.json. ДляповторногоUIrun явныеPrepare/Start/confirmation. Одновременноодинexecutionharness;CtrlC66483 завершаетownpreview/UUIDfixtures, базовыестендысохраняются. Профилиall/mysql/oracle/mssqlчерезengine_upsert.py --preview --installed --profile ... . СтарыеURL/PIDs ниже — история.

Следующийшаг — пользовательская оценка preview. Owner UI acceptance не заявлена. Develop/v0.5.2 changes локальны/непубликованы, baselinev0.5.1/1f35a6f annotatedtagсохранён. Не создаватьfinalv0.5.2tag/push/publication и не начинатьv0.5.3. Productionпослефинальногоreviewменятьтолькоприконкретномдефекте сзатронутымипроверками. Protected5432/dataflow_pgdata/TASK004/credentialsнетронуты. Реестрсlifecycle/retainedlegacyfixtures — tests/v052/RESOURCES.md.

---

# v0.5.1 — C01–C09 технически завершены

Доставка в GitHub разрешена владельцем 08.12.2026: обычный commit/push всех изменений v0.5.1 в origin/develop/v0.5.1 и существующего baseline tag v0.5.0. Финальный tag v0.5.1, GitHub Release и развёртывание не входят в это разрешение. Фактический commit и remote refs проверяются по Git; результаты испытаний ниже относятся к завершённой технической приёмке 07.12.2026.

Активный preview: http://127.0.0.1:52916/connectors · pipelines: http://127.0.0.1:52916/pipelines. Проверены live health,3drivers и6savedversion2 demos (preview-readiness.json). Command session18756 оставлена работающей. Матрица30/30 технических AC PASS; независимый finaldocbuild/hashcheck APPROVE. Финальный tagv0.5.1 ожидает пользовательской оценки.

07.12.2026. Ветка `develop/v0.5.1`, Python `0.5.1.dev0`, frontend `0.5.1-dev.0`. Baseline v0.5.0 локально зафиксирован: release842dffb и annotated tag. Это технический baseline, не утверждение пользовательской UI-приёмки. Стабильные tags/evidence v0.1–v0.5 сохранены. Изменения v0.5.1 подготовлены к разрешённым commit/push. Финальный tag v0.5.1 и v0.5.2 не разрешены; destructive Git и deployment не выполнять.

Реализованы SDK/registry/contextual capabilities, versioned configurations/Fernet, typed Dataset/Arrow bridge, PG compatibility adapter, реальные ClickHouse25.8.33.6 и MinIO2025-09-07, universal planner/runtime, Connector Manager/Designer/effects. Migration0006/0007 выполнены только на собственном зарегистрированном PG18; protectedPG5432/dataflow_pgdata/TASK004/данные/credentials не изменялись.

Проверено:925backend PASS,61frontend PASS,22real legacyintegration PASS, PG30005Append/Upsert exact,6межплатформенных потоков exact (включая2Parquetparts/manifest read), native types/formats/partialunknown/multipart/cancel/actualworkercrash/restart/ownedabort. InstalledBrowser1PASS/no skips с3Check/metadata и явным PG+CH Join→MinIO; значения назначения независимо сверены.48screenshots обеихтем100/125/150 просмотрены через6contact sheets; formbuttons доступны после scroll. Независимый production/security и runtime/UI/evidence review APPROVE. Full/base installed wheel, reproducible assets, knownsecret/publicarchive scan PASS. Подробности и ограничения: tests/v051/REPORT.md, ACCEPTANCE.md, docs/v0.5.1/SPECIFICATION.md/RUNBOOK.md/REVIEW.md; ресурсы tests/v051/RESOURCES.md.

Preview: `uv --cache-dir .uv-cache run --all-extras python tests/v051/cross_platform.py --preview --installed`. Текущий URL/PID/6pipeline IDs — tests/v051/preview-reference.json после запуска. Только синтетика, только loopback, явные Target grant и Start. Не запускать параллельный execution harness. Private registry читать через tests/v051/stand-reference.json; PID/CA/порты не угадывать. Ctrl+C завершает собственный preview и UUID fixtures, base stands retained.

Следующий шаг владельца — пользовательская оценка preview. Не создавать финальный tagv0.5.1 без неё, не начинать v0.5.2. Не повторять стенды/миграции/полную приёмку без нового дефекта; production после финальной проверки менять только при конкретном дефекте. Исторические checkpoints ниже подчинены этому состоянию.

---


# Распоряжение владельца 07.12.2026 — локальный baseline v0.5.0 и автономная v0.5.1

Разрешены локальные release commit/tag v0.5.0 по техническим evidence и реализация Universal Data Connector Framework C01–C09 в develop/v0.5.1. Пользовательская UI-приёмка v0.5 не подтверждена предоставленными evidence. Push/publication/destructive Git запрещены; tag v0.5.1 только после пользовательской оценки. Protected PG5432/dataflow_pgdata/TASK004/credentials не менять. Исторические ограничения ниже заменены новым распоряжением.

---

# v0.5 — техническая приёмка завершена, owner preview активен

Работа возобновлена04.12.2026 по сообщению владельца. E01–E09 реализованы;28/28AC PASS, независимый production review APPROVE. Python/FastAPI0.5.0.dev0/frontend0.5.0-dev.0, develop/v0.5, HEADv0.4.0/c946a4b. v0.5 commit/tag/push/publication не выполнялись; finaltag только после пользовательской оценки и отдельного разрешения фиксации. v0.6 не начинать.

Фактические результаты: backend881PASS/2deprecationwarnings, frontend61PASS, прежнийrealintegration22PASS; all13nodes/nativePG14/18+crossSource, scalar6/relations11/controls18/faults7/admission8/api-crash2, Append30005/4batches/все30006values+sentinel/Upsert30005exact. Installedwheel Browser2PASS (CRUD/Check/actualMetadata + crossSourceETL), CLIverifierempty→actual(x,16,4),(y,12,2), cleanupPASS. Build2identical/static+Python/wheel/sdist/installedvenv/hashlock PASS, stabletags/acceptedv01–04evidence/oldlockeddeps preserved, knownprivatefixturesecrets absentpublic/wheel/sdist. Новаязависимость толькоDuckDB2.0.1.58свежихscreenshots/7contacts обеихтем100/125/150+CSS1024..1920+Retina ФАКТИЧЕСКИ ПРОСМОТРЕНЫ04.12.2026.

Evidenceharnessdefect: первоначальныйpreviewиспользовалHarness('browser')иперезаписалBrowserreport. СвойpreviewостановленCtrlC+cleanup, исправленоимянаpreview/browser. РеальныйinstalledBrowser2E2E повторён04.12.2026T07:23UTC, все58PNG/galleryперегенерированыи7contactsпросмотреныповторно. Примерactualrun375d55c3-e56e-495f-b574-039e1067ffae. Preview-isolation-results PASS: SHA Browserreportдо/послестартановогопревьюодинаковы. Productionнеизменялся, fullregressionнеповторялсябезнеобходимости. Финальныйreviewevidencefollowup CLOSED/APPROVE вdocs/v0.5/REVIEW.md; повторныйdocs-onlyuvbuild/reinstall/integrityPASS, Python/assetsбайты прежние.

Документы: docs/v0.5/SPECIFICATION/API/SECURITY/RUNBOOK/REVIEW; tests/v05/REPORT (все30обязательныхсценариев), ACCEPTANCE28AC, RESOURCES, CHANGES, integrity/build/install/frontend/integration/visual/resourceaudit JSON, example-execution.json, index.html. README/CHANGELOG/RELEASE_NOTES/pointersPRD/ARCH/BACKLOG обновлены. Resourceauditпередpreview:0fixtureDB/roles/serviceruns,12workerrootsпусты. НовыебазовыесобственныеPG18run36ccbf2f60d24ff3b75f1811c5925fdc/container1a447f05b7c14bf9321bf3f81e7db776253b345e7bce1a6334c31c38d2bad175/loopback62756 иPG14.17run47a22ab7ce2c43aa99ae58bdb2bb5488/port63151 retainedrunning. TLSrefreshтолькоэтихstandпроверен. ProtectedPG5432/dataflow_pgdata/TASK004/oldstands/credentials не менялись.

**Активный owner preview:** http://127.0.0.1:61438/pipelines/d849f81e-8e20-4e4c-820c-5cc8a6165ab8 . ToolPTYsession42497; harnessPID95004, API PID95020, privateidentityвtests/v05/preview-reference.json→owner-onlypreview.json. НОВЫЕ3syntheticSourceDB/TargetDB+rolesживуттолькодооценки; прежниеcompletedharnessfixturesудалены. Targetпуст, explicitwritegrant/Prepare/Startдолженсделатьвладелец. CLI uv --cache-dir .uv-cache run python tests/v05/verify_preview.py. Ожидается(x,16,4),(y,12,2). Не запускатьдругиеrealharnessодновременносpreview (singleexecutionowner). Дляостановки: write_stdin session42497 CtrlC, дождатьсяcleanupPASS; не массовыйkill/drop. Послеостановкиперезапускчерезlive.py --installed --previewсоздаётновыйURL/UUIDfixtures.

Следующийпользовательскийшаг: оценитьExecutionUIиsyntheticETL; при замечаниях исправитьзатронутоеиповторитьадресныепроверки. Не создаватьv05tag/pushавтоматически. Нижеисторическиепауза/checkpoints, неактуальныеограничениянеприменять.

---

# ПАУЗА ПО ПРОСЬБЕ ВЛАДЕЛЬЦА — v0.5

Владелец попросил паузу до завтра. Работа остановлена; не продолжать автономно до нового сообщения. Текущий live.py --installed успел успешно завершиться, его API/worker и UUID SourceDB/TargetDB/роли очищены; активных execution worker/Browser harness нет. Два собственных базовых PG14/18 стенда сохранены. Protected ресурсы не менялись. Commit/tag/push не выполнялись.

Последние факты сверх checkpoint ниже:
- Полная backend regression881PASS/2warnings, frontend61PASS послеformat/npmci.
- admission.py завершён PASS, включая changed workspace root barrier и восстановление original root. Два ранних падения были неполными тестовыми owner/nonce fixtures; исправлены только tests, точечные markers очищены. Production recovery fail-closed работал корректно.
- verify_release.py PASS:2идентичныеfrontendbuilds, wheel/static/Python hashes, sdist contents и installedHTTPsmoke. Установка реального wheel в .release_install_verify/v05env с hash-locked25runtime dependencies PASS, editable package не используется. Initial sandbox PyPI DNSfail → разрешённый network retry PASS.
- **live.py --installed PASS**:2реальныхBrowser E2E (legacyCRUD/explicitConnectionCheck/actualMetadataCollection + полныйcross-sourceETL), installedwheel API+worker, exactTarget(x,16,4),(y,12,2), runbook verifier доETL(empty) и после(actualrows) PASS; cleanupPASS. browser-results.json, install-results.json, example-execution.json и свежие58screenshots записаны.
- Свежие screenshots с исправленным читаемым graph **ЕЩЁ НЕ ПРОСМОТРЕНЫ**, gallery contacts пока от предыдущего прогона! Не объявлятьvisualAC PASS до gallery.py и фактического просмотра.
- Добавлены docs/v0.5/RUNBOOK.md/API.md/SECURITY.md, актуализированы SPECIFICATION и pointers docs/PRD/ARCHITECTURE/BACKLOG. README/CHANGELOG/RELEASE_NOTES ещёстарыеv04. tests/v05/ACCEPTANCE.md всёещёPENDING, REPORT.md/RESOURCES.md ещёнужно создать. Финальныйindependentreview ещёнужен; reviewerпокане нашёлновыхblockers, targeted28PASS.

Следующий шаг ПОСЛЕ ВОЗОБНОВЛЕНИЯ: gallery.py → фактическипросмотреть7контактов/нужныеоригиналы; убратьстарыеfailure.png/layout-failure.json изпубличнойгалереи вprivate; закончить report/30scenario mapping/28AC/resources/securityintegrity/README/CHANGELOG/RELEASE_NOTES; финальныйreview; повторитьbuildпоследокументовиустановкутолькоеслименялсякод; syntheticownerpreview. No v05tag/push доUIоценки. Не начинатьv06.

---

# v0.5 — E01–E08 реализованы, финал E09

Baseline v0.4.0/c946a4b сохранён; develop/v0.5, Python/FastAPI0.5.0.dev0/frontend0.5.0-dev.0. No commit/push/tagv0.5; release ждёт оценки владельца. Защищённые PG5432/dataflow_pgdata/TASK004/старые stands не менялись.

Реализованы durable execution domain/5tables/migration0005, deterministic PG/local physical planner, isolated DuckDB2.0.1 worker, bounded PG extract/Append/Upsert, default-deny Target grants, single-owner queue4, cancellation/recovery/IN_DOUBT/operator attestation, execution API/Console. Нормативный scope/profile/state/resources/UX: docs/v0.5/SPECIFICATION.md; API.md/SECURITY.md/RUNBOOK.md. Старые backend dependency versions сохранены, добавлен только exact DuckDB2.0.1.

Фактические проверки: полная backend regression **881passed/2warnings**, frontend **61passed**. Свежий XML tests/v05/backend.xml green. 22legacy real integration на новом PG18 при создании stand PASS. first_append.py:30005rows/4batches, все30006Targetrows с sentinel/Decimal/Unicode/UTC проверены, Upsert exact30005, durable history/idempotency/defaultdeny PASS. scenarios.py:all13nodes × PG14/18 pushdown и cross-source local PASS. semantics.py:4known-value profiles + booleanCONCAT native PG14/18/local failclosed PASS. relations.py:11scenarios всех4Join, UnionALL/DISTINCT/NULL/compositekeys, decimals nativeAVG/localSUM, quotedUnicodeUpsert PASS.

controls.py:empty/conversion/canonicalduplicates/compositeUpsert/triggeraffectedmetrics/defaultdeny/insufficientprivilege/Source+Targetnetworkdenial/schema drift/deadline/cancelread+transform/tempdisk1MiB/memory32MiB+RSS128MiB/sourceRevision PASS, cleanup PASS. faults.py:constraint+deferredCOMMITrejection confirmedrollback/PARTIAL/cancelbeforecommit/actualcommitlostnotification→IN_DOUBT+durablebarrier+manualattestation/ownedworkerSIGKILL PASS+cleanup. api_crash.py:actual ownAPI SIGKILL/restart/history/noretry/newexplicitrun PASS+cleanup. admission.py:queue4/cancelwaiting/singleowner/immutableDBtrigger/no credentials/sourceUnavailable/concurrentPATCH/DELETE/revoke PASS; дополнительный root-mismatch test повторяется после исправления тестового owner.json, productionне менялась.

Независимый reviewer перепроверил прежние blockers и targeted repro: Mappingprecoercion, canonicalTargetkeys, repeatedcancelowner, watchdogprobeTimeout, explicitgrantmodepreservation, latePrepareguard, localboolCONCAT, nondecreasingmetrics исправлены; tests/v05 отдельно28PASS. Финальный verdict после E09 ещё нужен.

Browser прежний PASS(58PNG обеихтем100/125/150+CSSviewport1024..1920+RetinaDPR2), все7contact sheets просмотрены. Обнаружен нечитаемый fitall длинногоgraph; исправлен initialzoom1/first3/minimap/remcontrols; **обновлённый Browser/screenshots ещё выполнить послеbuild**. Frontend formatting done. npmci/syncfrozen выполнены; npmci вsandbox DNSfailed, повторсnetwork PASS/audit0vulnerabilities. Node24 изlockedlocaldependency используется build/test, globalnpmNode23далwarninginstall.

Собственные ресурсы retainedrunning: PG18run36ccbf2f60d24ff3b75f1811c5925fdc/container1a447f05b7c14bf9321bf3f81e7db776253b345e7bce1a6334c31c38d2bad175/loopback62756; migration0005 только там. PG14.17run47a22ab7ce2c43aa99ae58bdb2bb5488/port63151. Publicrefs tests/v05/*reference.json; приватные registry/.pg14_/.pg18_ игнорируются0700/0600. refresh_tls.py проверен: renew/start только этих аттестованных UUID стендов. Все завершённыеharness fixtures DB/roles удалены; temporary marker failedrootfixture убран точечно. Не запускать harness одновременно (одинexecutionowner). Не запускатьcreate_stand повторно безнеобходимости.

Следующий шаг: дождаться admission root recovery PASS; обновить README/CHANGELOG/RELEASE_NOTES/evidence/report/matrix; verify_release→install.py→live.py --installed (реальный HTTP Browser на установленном wheel + runbook verifier empty/actual), gallery.py и ФАКТИЧЕСКИЙ просмотр обновлённых58PNG. Проверить source/wheel/sdist/no secrets/oldtags evidence, финальныйreview. Acceptance28AC пока PENDING до доказательств. Затем owner synthetic preview, безv05tag/push/v06. commands/details в docs/v0.5/RUNBOOK.md. Ниже исторические checkpoints, ихнеприниматьзаактуальные ограничения.

---

# v0.5 — исторический первый Append checkpoint

Текущий checkpoint: execution worker/runner/controller/lease/API реализованы в первом сквозном варианте. Добавлены **5** execution tables, migration0005 применена только на НОВОМ собственном PG18.6 stand: run36ccbf2f60d24ff3b75f1811c5925fdc, container1a447f05b7c14bf9321bf3f81e7db776253b345e7bce1a6334c31c38d2bad175, loopback62756. Public reference tests/v05/stand-reference.json, private registry tests/integration/pg18_resources_<run>.json и owner-only .pg18_<run> игнорируются. Factory выполнила22legacy real integration PASS. Старые stands/PG5432/данные не менялись.

Фактически выполнен `uv --cache-dir .uv-cache run python tests/v05/first_append.py --control`: PASS. Собственные синтетические SourceDB/TargetDB и минимальные роли создаются заново, после проверки удаляются. Worker Append30005 строк в4пакетах, peak10000строк/629000bytes; проверены **все30006строк** назначения, включая прежнюю sentinel: Decimal/Unicode/UTC timestamps точно совпали. История сохранена после удаления pipeline. Controller prepare, idempotency, constraint failure с подтверждённым rollback, restart history и cancel prepare PASS. Worker temp cleanup и удаление собственных БД/ролей PASS. Evidence tests/v05/first-append-results.json. Это первый сквозной путь, не полная28AC acceptance.

Reviewer нашёл3дефекта раннего runtime: округление Mapping до проверки, canonical Upsert keys/collation и repeatedcancel cleanupowner. Исправления внесены, повторный review запрошен; отдельные regression нужны. Исправлен shutdown buffered reader и порядок безопасной конфигурации DuckDB2. Controller использует serviceDB advisory sessionlock (без долгойserviceTX), queue4/oneworker, intent/outcome ACK, sourceRevision/writeGrant fencing. Execution startup opt-in `DATAFLOW_EXECUTION_ENABLED=true`; default старых deployments не изменён. Main version0.5.0.dev0. API namespace /api/v1/execution. UI/E09/recovery и полный профиль пока не завершены; не объявлятьreleaseготовым.

Следующий конкретный шаг: unit regression review fixes + successful controller/Upsert, затем новый private nativePG14 и расширение real scenarios всех13nodes/type/fault/resource. Реализовать bounded recovery resolution и Execution UI/preview. Full regression/build/wheel/sdist/screenshots/browser/review/28AC впереди. Ниже сохранён предыдущий foundation checkpoint как история (утверждения «нет стенда/worker/API» устарели).

---

# v0.5 — исторический foundation checkpoint

Baseline v0.4.0/c946a4b проверен наmaster, clean; созданаdevelop/v0.5. Stabletagsне менялись, no push/tagv0.5. ДобавленDuckDB2.0.1 exact(единственнаяноваяbackenddependency; остальныеlockversionsне изменены), Pythonproject0.5.0.dev0. Minimalnormative docs/v0.5/SPECIFICATION.md содержитPRD/architecture/physicalplan/state/recovery/profile/resources/UX/backlog;28ACвtests/v05/ACCEPTANCE.mdPENDING. Независимыйdesignreview docs/v0.5/REVIEW.md(неacceptance).

Код: execution/domain.py states/limits/digest/truthfulterminaloutcomes; repository.py shortService/UoW/nooutbound, models5executiontables+0005_executionmigration (на момент этого checkpoint ещё не применялась). execution/profile.py failclosedscalar/cast/AST classifier, planner.py deterministicSingleSourcePGfullpushdownwhenoneMapping vslocalDuckcrosssource, trustedlocal_querystubs; v04compilerдобавленыoptional mapping_casts/local_types(defaultsстарогоповедениясохранены), нуженfullregressionвE09. Tests:9domainPASS;последнийtests/v05=13PASS,совместно+v04compiler=15PASS;ещёраньше31targetedPASS(domain+oldcompiler/domain). CompileallPASS.

В разработке external.py pinnedTLS/Fernet/networkpolicy, actualcatalog/privileges+relationlocks/OIDcontinuity/Ccollations; values.py exactprecoercionrow/batch/Targetchecks; control.py cancellation/EOF/deadline/commitpermission; runtime.py readOnlyservercursor128→bounded10k/8MiBUNNEST→DuckCTAS→allTargetvalue/globalUpsertduplicatechecks→AppendCOPY/UpsertexecutemanyoneTX→durablecommitACKprotocolcallbacks. Runtime пока НЕ подключён кAPI/worker/controller и НЕ проверенреальнымETL;необъявлятьработающимпродуктом. Требуется actualPG14/18 differentialproof(особенноcasts/NULL/intoverflow/decimal/timestamps/collations), eventprotocol persistence, resource/recovery guards, frontend.

Следующийшаг: создатьНОВЫЙregisteredv05PG18stand черезрасширениесуществующейfactoryrevision0005иотдельныйNEWnativePG14cluster(старыйPG14логируетSQLall, не менятьеговресурсы). НикакихprotectedPG5432/oldstandmutations. Затемmigration/repositoryrealtests иминимальныйAppendend-to-end, worker/control/API. Регистровv05/новыхресурсовЕЩЁНЕТ;v04stand1d18ad97не менять(принятыйpreview). Native14binary/usr/local/bin/initdb/postgres14.17 ужеесть;newprivatefixturecluster подtests/integration/.pg14_UUIDсTLS/initialsafe logging/readers/TargetDB, зарегистрироватьUUID/pid/datadir/port/version. ДляPG18copyv04create_stand.pyтов05, расширитьfactorygrantsна6newtables,defaultrevision2не менять. Старыеevidencev01–04сохранятьбайт-неизменными.

Важныефиксированныеархитектурныеграницы: нетMappingimplicitnarrowCAST (runtimechecksдоcoercion); PGAVG/decimaldivisionтолькодоказанныйPGpushdown, localrejectbeforeeffects; localASCII/Ccollation, numericSourcep<=18s<=6→Duckdecimal, fullPGnumericoutputstagedexactVARCHARбезfloat. Materializeallbranches/validateallTargetsдоLoad. CommitworkerpermissionтолькопослеAPIpersistintent/свежихgrant+SourceRevchecks; outcomeACKпослеpersist. APIdeath/lease lossunresolvedintent→IN_DOUBT/globaladmissionbarrier,noretry. Новыетargetswritedefaultdenyexplicitgrant+startconfirmation. Independentreviewer/root/review_v02можнопроситьreview(неimplementation). Текущийuserнепросилparallelimplementationagents;rootсамведёткод.

---

# Текущая авторизация v0.5 — ETL Execution Engine

Владелец принял v0.4 и разрешил автономную v0.5/E01–E09, необходимые зависимости, изолированные PG14/18 испытания, фактическое исполнение синтетического ETL, frontend/backend, исправления и независимый review. Предыдущие запреты на v0.5 и исполнение относятся к историческим версиям. Baseline v0.4.0/c946a4b уже зафиксирован и сохранён. Рабочая ветка develop/v0.5; push/publication/destructive Git запрещены, tagv0.5.0 до пользовательской оценки не создавать, v0.6 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/действующиеcredentials не менять; ETL/миграции только в идентифицированных собственных ресурсах. Connection Check и Metadata Collection контракты сохраняются. Write default-deny, explicit Target grant+run confirmation. Текущая разработка и acceptance: docs/v0.5/SPECIFICATION.md и tests/v05/ACCEPTANCE.md. Старые checkpoints ниже — история.

---

# Release v0.4.0 — распоряжение владельца

Владелец прямо разрешил release commit, аннотированный tag v0.4.0 и push в GitHub. Это распоряжение заменяет прежний запрет фиксации/push до оценки UI. Релизная версия Python/frontend — 0.4.0, ветка develop/v0.4. Техническая приёмка22/22PASS и independentAPPROVE сохранены. Изменения runtime относительно принятого development snapshot ограничены версией; прежние live/screenshots evidence сохранены, адресные release-проверки записаны отдельно в tests/v04/release-preflight.json и release-build.json. Существующие stable tags не менять, force push и GitHub Release не создавать. v0.5 не начинать. Фактические release refs проверяются в Git/GitHub; исторические checkpoints ниже относятся к состоянию до этого распоряжения.

---

# DataFlow Manager v0.4 — техническая приёмка завершена

03.12.2026 · develop/v0.4 · Python0.4.0.dev0/frontend0.4.0-dev.0. **P01–P07 реализованы,22/22ACPASS, independentreviewAPPROVE.** Следующий шаг — пользовательская оценка ETL Pipeline Designer. v0.4releasecommit/tag/push/publication не выполнялись; v0.5 не начата. Stablelocaltags v0.1.0/3da93cf, v0.2.0/3b5dd46 и v0.3.0/8dc9ea3 сохранены; последняя фиксация v0.3 выполнена по прямому разрешению владельца.

Реализованы независимый DAG/13nodeRegistry/typedAST/typechecks/Mapping/validation, deterministic logicalplan и SELECT-onlypreview; optimistic drafts/immutableversions/history/restore/duplicate/import/export/compare; canonical metadata bindings с frozenstructuralexcerpt/constraintfingerprint, currentdrift/PATCH/DELETE/retention. FrontendReactFlow13.0.3 сcanvas/Inspector/Expression/Mapping/catalog/dirtytabs/panels/UndoRedo/keyboard ипрежними темами/масштабами. Никакого ETLexecution, userrecords или outbound design connections. Migration0004 выполнена только вновойизолированнойслужебнойБД.

Фактические проверки: backend853passed (771прежних+82новых),frontend55passed,отдельнаяreal legacyintegration22passed,realpipeline storage11сценариевPASS,realBrowser2теста(legacyCRUD/Check+offlinePipeline)PASS/no skips. Проверены реальные nonadmin savedmetadata, disabledSourceDB, all13components14nodes, immutableversion/plan/preview, конкурентныеexpectedrevision иSourcePATCHpublicationlock, retention/drift/sourceDelete/history, strictimport/exports, циклы, UndoRedo/delete-save, UIbinding, keyboardCtrlS/InspectorArrowresize. Sourceoperations0 во времяпроектирования,0source sessionsпосле; всеUUIDfixtures/API очищены.

78финальныхscreenshots обеихтем100/125/150 и6viewportprofiles,6contact sheets+originals реально просмотрены; исправленыReactFlowrenderloop, Save/cache/Reload/bindingraces, numericfalseguarantee, taboverlap,150%height/shortcanvas/minimap. На1024×768/150%canvas>=100px иSaveinviewport; maximizeувеличиваетобласть. Двеидентичныесборки,wheelPython/static,installedHTTP/SPArouting,sdistallowlist(migrations/frontendsource+lock/config/scripts/docs)PASS; uvlocked/npmci фактическипроверены. Source/live/build hashes и0fixturesecretmatchesPASS; прежниеsecurity/Check/metadata иacceptedv01–03evidence байт-неизменны.

Evidence: tests/v04/REPORT.md,ACCEPTANCE.md,backend-regression.xml,domain-api-regression.xml,frontend.json,legacy-integration.json,storage-results.json,live-results.json,browser-stats.json,preview-results.json,build.json,integrity.json,visual-review.json,resources.json,changed-files.txt иindex.html. Нормативы/API/plan/UX/backlog:docs/v0.4/SPECIFICATION.md; security/review/runbook рядом. ReleaseNotes/CHANGELOG актуальны. Открытых технических blocker-дефектов нет. Runtime warnings и forward-only migration ограничения описаны в REPORT/RUNBOOK; owner UI gate сохраняется.

НовыйisolatedPG18run1d18ad97a7b848ef961af13688d650af, container7254e0bfdd14665ff85b87c6629de7b856b650bba66769272170cd45b3b77055,loopback60199; volume/network retainedдляownerpreview. Dynamic endpoint/identity вprivateignoredregistry, publicinventory tests/v04/resources.json. API/ownSourceDB/reader/schemas/rows очищены,cleanup_errors[]. ProtectedPG5432,dataflow_pgdata,TASK004,старыеstands и действующиеcredentials не менялись. Не мигрировать защищённуюБД безотдельногоразрешения.

Дляоценки послеDockerDesktop: `uv --cache-dir .uv-cache run python tests/v04/live.py --preview`. Команда обновляетsyntheticTLSтольконааттестованномv04stand, печатаетdynamicloopbackURL, создаётдемопотокпослеявногосбораmetadata, затемотключаеттестовуюSourceDB. Ctrl+Cочиститсобственныеfixtures/API; flockне допускаетодновременныйlive/preview. create_stand.py неповторятьбезнеобходимости. Не повторять достаточные тесты без нового дефекта или изменения. Не создаватьv0.4.0tag дооценкивладельцем.

---

# v0.4 — P07, финальная визуальная проверка

Все7code-reviewдефектов исправлены, independent codeAPPROVE; backend771+82PASS, frontend55PASS, realstorage11PASS, прежняяintegration22PASS. RealBrowserlegacyCRUD/Check+offlinePipelinePASS,78screenshots. Просмотр6contact sheetsиresponsiveoriginals выявилпоследнийvisualblocker: на1024×768/1280×800 при150%canvasbodyсхлопываетсяв0height из-заheader/validation. Frontendagentдобавляетboundedshort-heightfallback; послеfixповторитьbuild+browser (включаяновуюпроверкуInspectorArrowresize/CtrlS) иvisualreview. Не закрыватьAC18/20/22доэтого.

Сборка2identicalassets/wheelPythonstatic/installedHTTPPASS; обнаруженныйsdistgap исправленexplicit sourceallowlist(migrations/Alembic/frontendsource+lock/buildscripts/docs), проверенфактическийсоставархива. ФинальныйповторbuildнуженпослеCSSfix. tests/v04/verify_integrity.py связалcode/live/build и0knownfixturesecretmatches. Currentpreview-smokePASSсfreshTLS иcleanup. Стенд1d18ad97runningretainedдляownerpreview;rootAPI/UUIDfixturesудалены. Protectedресурсыиstabletagsнеизменны.

---

# v0.4 — реализация P01–P06, интеграция P07

03.12.2026 · develop/v0.4 · version0.4.0.dev0/frontend0.4.0-dev.0. v0.3.0 локально зафиксирована commit8dc9ea3 и аннотированным tag; v0.1/v0.2 сохранены. Push/publication/v0.4tag не выполнялись и не разрешены до оценки владельцем.

Реализованы domain/13registry/AST/types/DAG validation/plan/SELECT-preview, pipeline drafts с optimisticrevision и immutableversions+migration0004, safe canonical metadata excerpts+constraintfingerprint, retention/drift/sourceDelete, API CRUD/version/restore/compare/import/export. Frontend ReactFlow13.0.3 сcanvas/Inspector/Mapping/Expression/catalog/history. Блоки ещё не объявлены принятыми до завершения Browser/visual.

Фактические проверки: старая backend регрессия735 + metadata36 =771passed; новые domain/API82passed; frontend52passed; отдельные прежние integration22passed при создании нового0004stand; realstorage11сценариевPASS включая threaded SourcePATCH/Version lockrace и immutabletrigger; realpreview-smoke PASS (metadata→offlineSourceDB→all13nodes→version/plan/preview→0sourceconnections→cleanup). Reproducible2build/wheel/sdist/installedHTTP PASS на снимке до текущего браузерного исправления — после него повторить build.

Independent review нашёл4MAJOR и подтвердил их исправление, codeAPPROVE. RealBrowser выявил React maximum-depth при открытии нового Designer, frontendagent исправляет; browser/visual acceptance PENDING. Следующий шаг: исправить ReactFlow controlled-selection loop, пересобрать packagedstatic и выполнить tests/v04/live.py, просмотреть screenshots обеих тем100/125/150. Затем финальныйreview/integrity/docs. Не выдавать pending AC заPASS.

Новый isolatedPG18run1d18ad97a7b848ef961af13688d650af, container7254e0bfdd14665ff85b87c6629de7b856b650bba66769272170cd45b3b77055, port60199, migration0004 только его новаяБД. Runningдляbrowser/preview; rootlive иstorage UUIDfixtures очищены. Publicref tests/v04/stand-reference.json, private registry/credentials ignored. ProtectedPG5432/dataflow_pgdata/TASK004/старыеstands иcredentials не менялись. Кодsecurity/ConnectionCheck не менялся. Нормативыdocs/v0.4/SPECIFICATION.md, runbook, tests/v04/ACCEPTANCE.md; old evidence сохранены.

---

# v0.3.0 — локальный релиз

Владелец завершил пользовательскую оценку и разрешил локальный release commit/tag v0.3.0 и автономную v0.4. Проверка применимости прежних evidence/source hashes/секретов перед фиксацией PASS. Изменения релизного кода относительно принятого development build ограничены метаданными и отображением версии0.3.0; полная приёмка не повторяется. Релизная сборка и адресные frontend/metadata проверки записываются отдельно, прежние evidence сохранены. Push/публикация не разрешены. Следующий шаг — develop/v0.4, ETL Pipeline Designer, без исполнения ETL/SQL и без внешних подключений при проектировании.

---

# DataFlow Manager v0.3 — техническая приёмка завершена

**M01–M07 реализованы. Все 20 технических критериев PASS. Независимый review: APPROVE.** Следующий шаг — оценка нового интерфейса владельцем. Рабочая версия — `0.3.0.dev0`, frontend — `0.3.0-dev.0`, ветка — `develop/v0.3`. Изменения v0.3 не закоммичены; tag, push и публикация не выполнялись. До оценки UI не создавать `v0.3.0` и не начинать v0.4.

Принятые локальные релизы сохранены: v0.1.0 / `3da93cf9290b9f3a3ea47392a6689b689350d003` и v0.2.0 / `3b5dd46`. Локальный release commit и аннотированный tag v0.2.0 созданы по прямому разрешению владельца в этом задании. Исторические ограничения в checkpoints ниже заменены его новым распоряжением.

Реализованы отдельный read-only metadata engine, потоковое чтение каталогов PG14/18, изолированные workers с лимитами и собственным SIGALRM, неизменяемые снимки и миграция0003, current/history/stale/retention, Metadata Explorer и Inspector, FK-переходы и маркированный generated DDL, сравнение версий и объектов разных источников, поиск и безопасный экспорт. Используются прежние темы, масштаб, плотности, панели и навигация Console. Connection Check остался без SQL. Последние исправления покрывают повторную отмену, потерю API-родителя, восстановление после job404, переключение корневой/объектной вкладки, смену scope и предупреждение о snapshot CASCADE при удалении источника.

Фактические проверки:

- Backend: **771 passed**, 2 warnings, 66.45s; `tests/integration` исключены этой командой и проверены отдельно.
- Отдельная реальная прежняя integration: **22 passed** на новом PG18 после миграции0003.
- Frontend: **38 passed**. Metadata unit/API/domain/lifecycle suite: **36 passed**, включая независимые regressions и реальный OS signal с ускоренным тестовым таймером.
- Real PG14.17/18.6 и HTTP: **19 сценариев PASS**. Проверены nonadmin collection, типы/ключи/определения, read-only/no user rows и Check no-SQL, immutable snapshots, ошибки обновления, PATCH/DELETE во время сбора, cancel/dedup/cleanup, deadline/result limits, retention/history/current deletion/cascade.
- Real Browser: legacy CRUD/Check и Metadata E2E — **2 теста PASS, без пропусков**. Отдельный браузерный просмотр сохранённой структуры при остановленном PG14: PASS, 0 запросов к источнику. **66 PNG** обеих тем при100/125/150%, responsive и offline; шесть contact sheets и оригиналы фактически просмотрены.
- Две одинаковые frontend-сборки, Python/static hashes wheel, installed HTTP и sdist: PASS. Изолированный preview прошёл smoke; он подтверждает startup/cleanup прежнего снимка кода, текущий runtime подтверждён последним live run. Stable tags, принятые evidence, прежние security modules и backend dependencies сохранены; secret cross-check и совпадение текущего кода с build/live evidence — PASS.

Итоговые артефакты: `tests/v03/REPORT.md`, `ACCEPTANCE.md`, `REVIEW.md`, `SECURITY.md`, `backend.xml`, `frontend-results.json`, `live-results.json`, `build.json`, `integrity.json`, `resources.json`, `changed-files.txt` и галерея `index.html`. Нормативы, модель и UX — `docs/v0.3/SPECIFICATION.md`; контракт и запуск — `API.md` и `RUNBOOK.md`. README, AGENTS, CHANGELOG и RELEASE_NOTES актуализированы.

Ресурсы: новый PG18 run `a951449dda4648f9b867e7b223788255`, container `b4cfc8a7ad7b5f68375aca3aa0814714da9c5f8675dddd6d1e5dc1562a94d1f8`. Его игнорируемый registry расположен в `tests/integration/pg18_resources_<run>.json`, секреты и raw diagnostics — только в owner-only `.pg18_<run>`. Миграция0003 выполнена только в этой новой БД. PG14 — прежний disposable fixture с проверенными retained config/HBA и fresh TLS overrides. Итог: **PG18 exited, PG14 stopped, API stopped; собственные UUID schemas/reader role/source rows/snapshots удалены; cleanup_errors=[]**. Protected PG5432, dataflow_pgdata, TASK-004, старый e401 stand, действующие credentials и чужие процессы не менялись.

Для оценки после запуска Docker Desktop:

```bash
uv --cache-dir .uv-cache run python tests/v03/live.py --preview
```

Команда проверяет registry, создаёт собственные синтетические fixtures и выводит динамический loopback URL. Ctrl+C выполняет очистку; одновременный запуск preview/live блокируется flock. Production/защищённая БД5432 не мигрировалась: перед её миграцией требуется отдельное разрешение. Полные команды установки и сборки — в runbook. Не повторять достаточные проверки без нового изменения или дефекта.

---

# v0.3 — реализация и проверки завершены; финальный review

03.12.2026 · develop/v0.3 · версия0.3.0.dev0 /frontend0.3.0-dev.0. Принятые локальные tags v0.1.0/3da93cf иv0.2.0/3b5dd46 сохранены. v0.3 commit/tag/push/publication не выполнялись; tagv0.3.0 запрещён до оценки нового UI владельцем.

M01–M06 реализованы: отдельный read-only streaming metadata engine/worker/runner; immutable snapshots +migration0003; Explorer/Inspector/FK/DDL; snapshot/object cross-source comparison; scope/visibility-aware search/export. M07: backend771passed/2warnings/0skip (tests/integration отдельно исключены), frontend38passed, standaloneintegration22passed на новом0003 stand. Real metadata live18phasesPASS, включая PG14.17/18.6 nonadmin attributes/types/default/identity/generated/constraints/indexes/comments/enum/sequence/partition, read-only/no user rows +ChecknoSQL, immutable/revision/runningPATCHDELETE/cancel/dedup/cleanup/limits/retention/history/current/cascade/offline. RealBrowser2testsPASS/no skips: legacyCRUD+Check иmetadata workspace.65PNG обеихтем100/125/150+5responsive,6contact sheets+originals фактическипросмотрены. Последние объективныеfixes: recovery послеjob404/APIrestart; независимыйSIGALRM58s при потереAPIparent; sourceDELETEdialog явно предупреждает оsnapshotCASCADE. Productioncode frozen.

Build:2identicalfrontendbuilds, Python+static wheel hashes иinstalledHTTP/sdist PASS; install/start/isolatedpreview --preview-smoke PASS. Финальная integrity/sourcehash/secret сверка и independentfinalverdict остаются следующими действиями. AC01–19PASS, AC20PENDING доreview. REPORT/ACCEPTANCE/REVIEW/SECURITY/build/backend.xml/frontend-results/live-results/preview-results/index.html вtests/v03. PRD/architecture/model/UX/backlog:docs/v0.3/SPECIFICATION.md; API.md/RUNBOOK.md. README/CHANGELOG/RELEASE_NOTES обновлены, финальныеформулировкиreviewgate уточнитьпослеverdict.

Ресурсы: новый v03 PG18 a951449dda4648f9b867e7b223788255, container b4cfc8a7ad7b5f68375aca3aa0814714da9c5f8675dddd6d1e5dc1562a94d1f8, registry tests/integration/pg18_resources_<run>.json ignored/private. Только его новая БД мигрирована0003; fresh per-runTLS иflock предотвращают одновременныйpreview/live. PG14 прежний disposable fixture с freshTLS command overrides, retainedconfig/HBA проверены и не менялись. Финал:PG18exited/PG14stopped/APIstopped, UUIDschemas/readerrole/source rows/snapshots очищены, cleanup_errors[]. Старыйe401/PG5432/dataflow_pgdata/TASK004/credentials не менялись. Publicresourceinventory tests/v03/resources.json; raw diagnostics owner-only .pg18_<run>, никогда не выводить секреты.

Следующий шаг: дождаться независимогоreviewer /root/review_v02 после проверки новых38/771/build/live hashes, закрыть AC20, обновитьfinalcheckpoint/notes; finalgitdiffcheck/integrity. Не перезапускать достаточные тесты без нового дефекта. Затем передать владельцу gallery/runbook икоманду uv --cache-dir .uv-cache run python tests/v03/live.py --preview (Ctrl+Ccleanup), безrelease tag/push ибезv0.4.

---

# v0.3 — M01–M06 implementation / M07 active

03.12.2026. Branch develop/v0.3; local baseline tag v0.2.0=3b5dd46, v0.1.0 preserved. No v0.3 commit/tag/push.

Implemented: fixed read-only catalog engine/isolated worker/bounded runner; immutable snapshot ORM+migration0003, revision-locked publication, history/current/manualretention20, pagination; explicit collection/discovery jobs+cancel; Metadata Explorer/nav/object tabs/Inspector/FK/DDL; snapshot/object comparison; persisted global search; sanitized JSON/CSV/Markdown export with sensitive opt-in. Existing scale/themes/density retained; Check has no SQL. M01–M06 are implementation-complete, NOT acceptance-complete.

Actual checks: engine/domain22 passed; model/migration targeted51 passed after updating legitimate schema/head expectations. Initial broad regression732 passed/3failed (old table/head assertions), rerun pending. Frontend baseline33passed and buildPASS; metadata component tests pending. Independent interimreview REQUEST CHANGES R01–08; fixes applied, repeatedcancel regression/re-review in progress. Review report tests/v03/REVIEW-INTERIM.md.

New registered isolated PG18 run a951449dda4648f9b867e7b223788255, container full ID in tests/v03/stand-reference.json, private registry tests/integration/pg18_resources_<run>.json. Created only new UUID network/volume/container/db; migration0003 executed ONLY there. Existing22 live integration passed on new stand. TLS enabled ONLY new stand using fresh owner-only files. Existing e401 stand untouched. Protected PG5432/dataflow_pgdata/TASK004 untouched.

Real v03 live native tests PASS: nonadmin collectors PG14.17/18.6, quoted/Unicode/same names/compositePK/FK/customtypes/views, visibilityfilter, real workerHTTPbothversions, immutable DBtrigger, refreshcomparison/failedrefreshretainedcurrent/stale, real publication revisionrace. Browser currently failed at testselectors (first exact snapshotlabel then searchlabel collision); product accessibility labels fixed, E2Elocator exact updated. Both runs cleanup PG18exited/PG14stopped and fixtures/rows removed. No final browserPASS yet. Native evidence tests/v03/live-results.json; raw diagnostics in newstand private directory only.

Next: rerun tests/v03/live.py (escalated Docker/loopback/PG14 required), fix any browser defects and actuallyview both themes100/125/150 screenshots. Add actual deadline/resultlimit/cancel/DELETE races/security tests; final backend/frontendregression/build/wheel and independentreview. Improve live cleanup independent guards/transactionalfixtures already patched afterreview; validate on next run. Do not mark AC PASS without evidence. Do not v0.3.0 tag before ownerUIreview.

---

# v0.3 — M01/M02 implementation checkpoint

Baseline v0.2.0 locally released at 3b5dd46; annotated tag created, v0.1.0 preserved. Branch develop/v0.3, no push. Frontend baseline re-run33 passed/build PASS; 27 backend baseline hashes and frontend evidence hashes verified before release.

M01: fixed PG14/18 catalog collector, isolated worker and bounded separate runner implemented; unit11 passed. Real PG/security/lifecycle validation pending, M01 not accepted yet. Check code unchanged. M02: ORM/migration0003, immutable trigger, repository with revision-locked publication,20-snapshot retention, paginated repository projection and session-local jobs implemented; tests/API pending. Protected PG5432 untouched; no test stand started or migration executed yet.

Next: finish metadata API/comparison/export; test storage and lifecycle, integrate Explorer/Inspector in existing shell; real isolated PG14/18 and browser tests then independent review. AC01–20 all pending. Normative docs/v0.3/SPECIFICATION.md; tests/v03/ACCEPTANCE.md. Never v0.3 release tag before owner UI review.

---

# v0.2.0 — локальный релиз, 03.12.2026

Владелец принял DataOps Console и улучшения масштаба/читаемости, разрешил локальную фиксацию v0.2.0 и автономную разработку v0.3. Повторно выполнены frontend regression: 33 passed и production build: PASS. Прежние backend/live/browser evidence сохранены; backend не менялся. Версии Python package, API и frontend согласованы: 0.2.0. Локальный аннотированный tag v0.2.0 фиксирует этот выпуск; push и публикация в этом цикле запрещены. Следующий шаг — develop/v0.3, Metadata Management по docs/v0.3. Исторические ограничения ниже заменены текущим распоряжением владельца.

---

# GitHub delivery — 03.12.2026

Владелец прямо распорядился: «Добавь изменения в github». Разрешены обычный commit и push текущих изменений в develop/v0.2 на origin (TruenameX/DataFlow-Manager). Это доставка ветки разработки, не выпуск релиза: master и tag v0.1.0 сохраняются, release tag v0.2.0 и публикация релиза не выполняются. Повторная визуальная проверка владельцем остаётся release gate. Это разрешение заменяет прежний запрет commit/push только для указанной доставки. Фактический commit и remote state определяются Git history/status.

Проверено перед фиксацией: текущие frontend/backend hashes совпали с сохранённым UI evidence; frontend33 passed и build/E2E PASS — ранее выполненные проверки, в этом Git-only цикле тесты не повторялись. git diff --check PASS; secret scan и cross-check26 локальных runtime credential values не нашли совпадений в отправляемых файлах. Игнорируемые credentials, private logs/reports, node_modules, браузеры и build artifacts в commit не входят. Screenshots и санитизированные evidence включены.

# UI Scaling & Readability — готово к визуальной проверке владельцем

**IMPLEMENTED / VERIFIED — OWNER VISUAL REVIEW PENDING.** Дизайн DataOps Console сохранён. До повторной визуальной проверки владельцем не выполнять release commit/tag/push; v0.3 не начинать.

Результат: базовые text16/aux14/table15, headings28/20; icons22/nav24; button40/input42/tab40; table row token46 (actual47); header56/activity60/status36. Scale90/100/110/125/150 default100 + quick125; density compact/standard/comfortable независимо. Legacy preferences сохраняются, отсутствующий scale100. Rem/tokens без transform:scale и без device-specific rules, browser zoom не блокируется.

Проверено: frontend33 passed, production strict TS/Vite build PASS, wheel static match. Реальный CRUD/check PG18/PG14 TLS при125% PASS; all5scales, reload/fresh context, density independence, pointer Explorer/Output, keyboard, tooltip PASS. Full matrix288 principal screenshots (8screens×2themes×3scales×6viewport) просмотрена через12contact sheets + оригиналы laptop125/narrow150/dialog/Output; DPR2 дополнительно. Targeted menu lower-edge test выявил перекрытие toggle — исправлено flip-up, повтор PASS. Всего291 дополнительных PNG,4before samples. Галерея tests/ui_scaling/index.html, отчёт REPORT.md, измерения visual-summary.json, frontend-results/build/integrity/live_results/full-matrix-live-results.json.

Backend/API/dependencies не изменены:27 source/config/lock hashes совпадают с baseline. Полная backend acceptance не повторялась; прежние tests/v02 evidence сохранены. После последнего прогона PG18 exited/PG14 stopped, собственные API/workers/browser и source rows очищены. PG5432/dataflow_pgdata/TASK004 не использовались. Raw diagnostics owner-only в прежнем private stand directory.

Запуск: uv --cache-dir .uv-cache run python scripts/build_release.py, затем uv --cache-dir .uv-cache run uvicorn dataflow_manager.main:app --host 127.0.0.1 --port 8000 (см. docs/v0.2/RUNBOOK.md). В UI: Настройки → Внешний вид → Установить125%. Если API уже работает, после сборки достаточно обновить страницу. Физический MacBook/display comfort оценивает владелец; автоматизация использовала CSS viewports и эмуляцию DPR2.

Следующий шаг: визуальная проверка владельцем на его MacBook. Без неё никакой Git release. Точная спецификация UX/design — docs/v0.2/UI-SCALING.md и SPECIFICATION.md. Текущая ветка develop/v0.2; tagv0.1.0/3da93cf сохранён. Все старые checkpoints ниже — история до этой поправки.

## История

# UI Scaling & Readability — активная поправка v0.2

Владелец принял концепцию Console и запросил увеличение читаемости перед release commit. Backend/API/палитра/навигация не меняются. Текущий статус: IMPLEMENTED / VISUAL VALIDATION. Release commit/tag/push запрещены до повторной визуальной проверки владельцем; v0.3 не начинать.

Сделано: rem/design tokens; body16/aux14/table15/h1 28/h2 20; icons22/nav24; button40/input42/row46/tab40; header56/activity60/status36. Scale90/100/110/125/150 default100, quick125; density compact/standard/comfortable независимо от scale; legacy preferences merge с default100. Панели сохраняют logical baseline units, pointer delta делится на rem factor; responsive effective CSS viewport, native dialog scroll, table scroll/sticky actions. Custom portal tooltips масштабируются.

Frontend regression33passed; production build PASS. Первый real UI E2E PASS сCRUD/check при125%,288screen matrix+HiDPI2, backend PG18 exited/PG14 stopped. После осмотра исправлены пропорции Header brand и ellipsis/full tooltip source names. Второй UI E2E выполняется сactual pixel metrics, fresh-context preferences,90/110 иpointer Output. Evidence только tests/ui_scaling (прежний tests/v02 не перезаписывается). Backend source hashes поtests/ui_scaling/backend-baseline.json совпадают; полная backend acceptance не повторялась.

Следующий шаг: дождаться UI E2E, просмотреть contact sheets/оригиналы обеих тем100/125/150 на6viewport, зафиксировать measured sizes/report, обновить UX/design/CHANGELOG. Передать владельцу gallery «до/после», не выполнять Git release.

## История до поправки UI

# DataFlow Manager v0.2 — финальный checkpoint

**ACCEPTED / READY FOR LOCAL RELEASE · 15/15 PASS · independent APPROVE.** B01–B06 завершены на develop/v0.2. Commit/tag v0.2, push и публикация не выполнялись; v0.1.0/3da93cf9290b9f3a3ea47392a6689b689350d003 и принятые evidence byte-for-byte сохранены.

- Backend:736 passed,21 opt-in skipped,2 warnings; отдельно live integration 22 passed.
- Frontend:28 passed, в том числе независимые review regressions6, creation shortcut и native macOS Dead-key/physical KeyN.
- Real browser E2E PASS: FastAPI/PG18.6/PG14.17 TLS/SCRAM, CRUD, password/refusal, policy denied, settings reload, tabs/dirty/delete cancel, search/filter/sort, keyboard/pointer panels/output, Host/Origin. Финальный повтор после физического KeyN завершён PASS (live_results.json); PG18 exited/PG14 stopped.
-56 основных PNG +8 contact sheets, обе темы и4 viewport; фактически просмотрены, blocking visual defects отсутствуют. Галерея tests/v02/screenshots/index.html. Loaded catalogue дождался данных.
- Clean npm ci/audit0; uv sync --locked; double build идентичен; wheel static и installed HTTP smoke/sdist checks PASS; точные production8000/dev5173 proxy smoke PASS. dist содержит wheel и sdist0.2.0; Node 24 только build/dev tools, runtime один FastAPI.

Итог: tests/v02/REPORT.md, ACCEPTANCE.md, REVIEW.md, SECURITY.md, build.json, runbook.json, frontend-results.json, backend.xml, integration-summary.json, live_results.json, integrity.json. Run commands: docs/v0.2/RUNBOOK.md и README.md. Решения: docs/v0.2/SPECIFICATION.md. Точный состав: tests/v02/changed-files.txt.

Ресурсы: docs/v0.2/RESOURCES.md/resource-final.json. Только зарегистрированные disposable e401 PG18 и PG14 fixture, fresh UUID TLS overrides; после прогона PG18 exited/PG14 stopped. Protected PG5432/dataflow_pgdata/TASK004 не использовались. Raw diagnostics и full audit private owner-only; browser own UUID rows очищает per-run ledger/finally. Публичный v0.1 ledger сохранён, v0.2 probes отдельным explicit profile.

Ограничения: trusted local macOS 15.7.3/Python 3.12.6/Chromium; без public deployment/auth/multi-user/ETL/SQL/metadata/monitoring/server check history/mobile editor. /health только liveness. API classifier может вернуть unknown_error для неверного пароля; PATCH selected fields last-write без ETag. Browser memory erasure не обещается. Open acceptance blockers отсутствуют.

Следующий шаг: отдельное решение владельца о локальном Git release commit/tag v0.2. Автоматически не commit/push/publish и не начинать v0.3. Сохранять локальные private resources. Исторические checkpoints ниже не меняют текущий итог.

## История контрольных точек

# v0.2 — текущая контрольная точка

Ветка develop/v0.2, baseline v0.1.0/3da93cf. B01–B05 реализованы; B06 завершает финальные проверки. Реальный browser E2E PASS с PG18/PG14 TLS, 56 screenshots просмотрены разработчиком и независимым reviewer; код APPROVE, R1–R5 исправлены. Clean npm ci PASS/audit0; frontend25 passed; double production assets build идентичен; wheel содержит static и прошёл installed HTTP smoke; production8000/dev5173 proxy smoke PASS. Evidence: tests/v02/build.json, runbook.json, live_results.json, REVIEW.md, ACCEPTANCE.md. Повторная финальная backend regression и integration/E2E выполняются после packaging/version metadata; не объявлять окончательную приёмку до их результата.

v0.1 tag и tests/release_acceptance immutable. Дописанный runtime integration ledger сохранён целиком owner-only в private stand dir, delta отдельно tests/v02/task005_ledger_*.jsonl; публичные bytes v0.1 восстановлены. Последующие runs используют явный DFM_TEST_LEDGER_PROFILE=v02. Ресурсы и cleanup: docs/v0.2/RESOURCES.md. PG18/PG14 после последнего E2E остановлены. Commit/push/publish не выполнять.

Следующий шаг: дождаться финальной regression, выполнить tests/v02/run_live.py integration e2e, проверить final build/evidence hash и получить независимый итоговый review; обновить acceptance/changelog/release notes.

## Историческая контрольная точка v0.1.0

# DataFlow Manager v0.1.0 — актуальный checkpoint

**DataFlow Manager v0.1.0 — RELEASED LOCALLY.** Локальный release commit и аннотированный tag `v0.1.0` фиксируют принятый снимок. Push и публикация не выполнялись.
Обновлено 02.12.2026. **TASK-023a / TASK-023 / TASK-024 ACCEPTED. v0.1 готова к релизу в проверенном локальном профиле.** Техническая приёмка выполнена по запросу владельца FINAL RELEASE ACCEPTANCE. После отдельного разрешения владельца выполнена локальная Git-фиксация; push и публикация не выполнялись.

## Итог и доказательства

- [30/30 AC PASS](tests/RELEASE_AC_MATRIX.md), [итоговый отчёт](tests/release_acceptance/REPORT.md), [независимый review](tests/release_acceptance/REVIEW.md).
- Frozen regression вне sandbox: **717 passed, 21 skipped, 2 warnings**, 64,73 с. Все 21 skip — opt-in integration; отдельно **22 passed, 1 warning**. [Offline log/XML](tests/release_acceptance/final_offline.log), [live summary](tests/release_acceptance/live_summary.json).
- [DNS/IP](tests/DNS_POLICY_PRODUCTION_RESULTS.md): 14 сценариев mixed/rebinding/mapped/literals/нет политики/host/port; реальные libc connect и loopback TCP/TLS positive controls, observer PID каждого production worker, matching/wrong TLS name и cleanup. Все PASS; [JSON](tests/release_acceptance/dns_evidence.json). Область: controlled Python resolver и process-scoped dyld, не системный DNS/kernel-wide capture.
- Real HTTP E2E PG18→PG14 TLS/SCRAM, success/wrong-password/PATCH/no-SQL — PASS, первая проверка 0,067 с. Runbook и synthetic backup/restore — PASS. [Live summary](tests/release_acceptance/live_summary.json).
- Независимый reviewer не реализовывал изменения, проверил 30 AC, DNS14, offline XML/live evidence и production hashes; блокирующих замечаний в scope нет.

## Изменения и прежние отказы

Production-код не менялся в цикле приёмки: все 23 SHA256 совпали. Усилены DNS fixture/C observer; тестовые TLS сертификаты теперь свежие временные; E2E/backup bootstrap ждёт собственный postmaster PID и pg_isready, не просто открытый TCP. Production retries не добавлялись, зависимости не менялись.

Прежние 11 sandbox failed воспроизведены с PermissionError bind/ps (702 passed/11 failed/21 skipped). Вне sandbox выявлены дополнительно: пересечение изменения формата test observer с baseline запуском и истёкший TLS cert auth-hang fixture. Исправлены assertions numeric getaddrinfo и fixture TLS; выявленная гонка старта PG14 устранена в harness. Все промежуточные отрицательные результаты сохранены; [классификация](tests/release_acceptance/failure_classification.json). Окончательная регрессия успешна.

## Ресурсы и восстановление

Тестовые PG18 e401 и PG14 остановлены, процессы/группы/listeners освобождены; [финальная проверка](tests/release_acceptance/final_integrity_cleanup.json). e401 [реестр](tests/release_acceptance/resource_inventory.json), full container ID заканчивается `501aca`; последний endpoint 127.0.0.1:50939, IP 172.20.0.2. Docker назначает порт динамически: перед повтором обязательно заново attest full ID/labels/image/volume/network/loopback port, обновить реестр только собственных ресурсов и проверить SQL identity существующим gate. Состояние `exited` не означает работающую БД. Старые [835](tests/release_acceptance/resource_inventory.json) и [f0](tests/release_acceptance/resource_inventory.json) сохранены и не запускались.

Старый синтетический PG14 server.pem истёк 26.11.2026; его и конфигурацию не меняли. Harness использует owner-only UUID TLS каталоги с postgres -c overrides. Синтетические backups/ключи/журналы сохранены в owner-only private test directory, значения не выводить. Временная restore UUID БД удалена. Защищённые PostgreSQL 127.0.0.1:5432, volume dataflow_pgdata, TASK-004, чужие данные и административные credentials не изменялись.

## Граница выпуска и следующий шаг

Проверен macOS 15.7.3 x86_64 / Python 3.12.6 / psycopg 3.3.8 / libpq 18.0.6, служебная PG18.6 и target PG14.17. B11 фиксирует существующий scope: доверенная локальная среда, loopback без auth, без CRUD RPS/SLA; B03/B09 задают бюджеты проверки/восстановления без hard-real-time гарантии. Другие сборки/ОС автоматически не приняты. Защищённые файлы/CA/ключи/collector/audit и раздельный backup ключа и БД — ответственность оператора; same-UID/privileged процессы вне модели. /health не readiness. ETL и UI вне v0.1.

Запуск и настройка — [runbook](docs/RELEASE-RUNBOOK.md), [README](README.md). Приёмочные блокеры закрыты; дальнейшие действия только по новой задаче владельца. Сохранять локальные исключённые материалы. До release commit исходный HEAD был 93a3c48; принятый снимок теперь определяется аннотированным tag `v0.1.0`. Последующие commit/push и destructive Git operations не выполнять без отдельной задачи/разрешения.

Исторические результаты принятой приёмки 023b/c/d, SPIKE-001 и resource constraints сохранены в [предыдущей контрольной точке](tests/release_acceptance/checkpoint_before_acceptance.md) и исходных evidence; повторять достаточные проверки без изменений не требуется. [Промпт до приёмки](tests/release_acceptance/prompt_before_acceptance.md) — история, не текущие инструкции.

## Финализация v0.1.0

Состояние: **RELEASED LOCALLY**; техническая приёмка ACCEPTED сохраняется. [Release notes](RELEASE_NOTES.md), [changelog](CHANGELOG.md), [точный состав commit](tests/release_acceptance/release_files.txt), [проверка релизного состава](tests/release_acceptance/release_finalization.json). Release commit и аннотированный tag `v0.1.0` созданы по явному разрешению владельца; push не выполнялся. Подготовительный audit JSON ниже отражает состояние до локальной фиксации. Production и зависимости сохранены; итоговая приёмка не повторялась.

Ссылки на реестры выше ведут на переносимый resource inventory. Реальные absolute-path реестры оставлены локально и исключены из релиза; для повторного live запуска используйте локальный реестр после новой attestation. Исторические данные не разрешают запуск на старом порту вслепую. Публичные evidence санитизированы, исходные локальные копии сохранены в игнорируемом owner-only `tests/release_acceptance/.local-originals/`.

Локальная фиксация завершена на ветке `master`. Идентификатор принятого release commit: `git rev-parse v0.1.0^{commit}`. Повторный release commit/tag не требуется. Подготовка следующей версии возможна только по новой задаче; работа над v0.2 не начата.

# v0.2 — активная разработка
Новый запрос владельца разрешает B01–B06, зависимости, frontend, backend security, изолированные ресурсы и независимый review без промежуточного согласования. Ветка develop/v0.2 создана от 3da93cf; tag v0.1.0 сохранён. Нормативный scope и матрица: docs/v0.2/SPECIFICATION.md. B01 IN PROGRESS, B02–B06 TODO. Новые тесты ещё не запускались; новые ресурсы ещё не создавались. Следующий шаг: установить frontend exact dependencies и реализовать shell/API.

## v0.2 checkpoint B01–B04, 02.12.2026
Реализация оболочки, design tokens/light/dark/system, strict TS API, CRUD/form/Explorer/catalog/detail, explicit check/session output, tabs/panels/preferences/Dashboard/shortcuts создана. B01–B04 IMPLEMENTED, итоговая acceptance ещё открыта. React 19.3.1, Vite 8.4.1, Query 5.108.4; exact npm lock. Vitest 3 заменён 5.1.2 по audit, audit 0 vulnerabilities; Node 24 установлен только внутри frontend. CSS/native dialog вместо Tailwind/Radix, простой native table вместо TanStack Table (без лишних зависимостей). Backend зависимости не менялись.

B05 IMPLEMENTED: LocalBrowserSecurity ASGI middleware (loopback Host, exact Origin, Sec-Fetch-Site, CSP/security headers), известные SPA маршруты из frontend/dist без перехвата API/health/assets. Tests используют loopback Host вместо testserver без test-only production исключений.

Проверено: production build PASS; frontend 16 passed; backend boundary+HTTP 49 passed; полная регрессия вне sandbox 736 passed/21 opt-in skipped/2 warnings, tests/v02/backend.xml. Sandbox baseline: 724 pass/12 fail (11 bind/process permission + 1 testserver, исправлен). Независимый reviewer выполняет code review; выявленные 3 потери dirty form исправляются/перепроверяются. B06 IN PROGRESS.

Ресурсы: существующий PG18 e401 повторно attest/start для isolated integration (harness tests/v02/run_live.py); защищённые ресурсы не меняются. Chromium скачивается в игнорируемый frontend/.browsers. Новые screenshots/E2E пока не получены. Raw browser reports private/ignored. Следующий шаг: закончить frontend тесты после review fixes, live integration и browser_harness с реальным PG14, просмотреть screenshots и исправить дефекты.

## B06 packaging/runbook checkpoint
Clean npm ci выполнился успешно (132 packages, audit0). Новый frontend suite25 passed (включая review5), report tests/v02/frontend-results.json. Build validation PASS: scripts/verify_release.py проверил два одинаковых asset manifests, wheel static match, installed-wheel HTTP SPA/health/API, отсутствие cache/secrets в sdist. tests/v02/build.json. Реальные documented production8000/dev5173 proxy smoke PASS, owned process groups закрыты (runbook.json). Backend lock diff: только project0.1→0.2. Финальная regression сейчас выполняется; далее final live integration+E2E (последняя успешная версия до дополнительного policy/pointer/output coverage уже PASS). Новые frontend tests дополняют обязательные сценарии, не меняют acceptance criteria.
