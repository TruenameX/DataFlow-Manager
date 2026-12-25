# 25.12.2026 · v0.5.7 · Локальная контрольная точка принята

[Решение владельца](tests/v057/CLOSURE.md) завершает локальную стабилизацию. 11 PASS, 7 PARTIAL, AC06 BLOCKED. Программная реализация и локальная проверка Spark PARTIAL. DuckDB по умолчанию. Production Spark заблокирован через infrastructure_acceptance_pending. Ручная UAT не проводилась. Релиза нет. [Следующий функциональный план](docs/ROADMAP.md) ожидает согласования. Номер v0.6 предложен. До решения не начинать реализацию Workflow и не возобновлять долг Spark.

---

# 25.12.2026 · v0.5.7 · Final Software Closure

[Отчёт](tests/v057/REPORT.md) · [Матрица](tests/v057/ACCEPTANCE.md) · [Ревью](tests/v057/REVIEW.md). Кандидат `b53f90748d4d324b22e9a028d5b28abc93c92301fc316b6ae8f461aabdcc1498` на develop/v0.5.7, без коммита. 11 PASS, 7 PARTIAL, AC06 BLOCKED. Только локальная контрольная точка с DuckDB по умолчанию. Сохранить infrastructure_acceptance_pending. Остаются ограничения дискового бюджета плана, доказательств защиты каналов и восстановления при одновременных отказах. Для фиксации требуется отдельное решение владельца.

---

# 24.12.2026 · v0.5.7 · PARTIAL

FIN01–FIN07 · Проверен изолированный маршрут ExecutionController с сервисной БД, явным экспортом, Spark Standalone, PostgreSQL Target и историей в браузере. Проверены Parquet, сверка с DuckDB, сохранение права выдачи при замене Gateway и восстановление IN_DOUBT. Обычная установка использует DuckDB. Внешний Submit и релиз закрыты. Остаются общая физическая квота, доказательства защиты внутренних соединений, восстановление активного задания и AC06. [Результаты](tests/v057/REPORT.md) и [порядок запуска](docs/v0.5.7/RUNBOOK.md).

---

# 23.12.2026 · v0.5.7 · PARTIAL

INF01–INF04 · Продолжать с инженерного профиля tests/v057/runtime. Не включать Submit константой. Следующее подключение требует независимой проверки допуска, долговечного журнала Gateway, lease контроллера, настоящего Grant и явного согласия на экспорт. AC06 требует два физических хоста. Не повторять исходный аудит. [Инструкция](docs/v0.5.7/RUNBOOK.md).

---

# 22.12.2026 · Закрытие v0.5.6

[Приёмка v0.5.6](tests/v056/CLOSURE.md) завершена с ограничениями. Manual UAT — NOT PERFORMED. На develop/v0.5.7 подготовить единое предложение Distributed Execution и дождаться утверждения перед реализацией. Не менять master и не публиковать. Далее история.

---

# 22.12.2026 · DataFlow Manager v0.5.6 · Lakehouse

Продолжать с [отчёта](tests/v056/REPORT.md) и [манифеста](tests/v056/integrity.json) v0.5.6. Состав L01–L08 утверждён. Рабочая ветка develop/v0.5.6, контрольная точка 96fe5dc. Сохранить ограничения профиля, изоляцию и результаты v0.5.5. Для Git и релиза нужно отдельное решение.

---

# 22.12.2026 · Закрытие v0.5.5

Исходить из [решения по v0.5.5](tests/v055/CLOSURE.md). Не повторять приёмку. Для v0.5.6 согласовать единый состав Lakehouse до реализации. Не изменять protected resources, master и удалённые ветки.

---

# Актуальный контекст v0.5.5

Продолжать с [отчёта H01–H05](tests/v055/REPORT.md), [проверки целостности](tests/v055/integrity.json) и [ограничений профиля](docs/v0.5.5/SPECIFICATION.md). Для доставки в GitHub согласована ветка develop/v0.5.5. Сверить состояние перед новой работой. Не повторять стабилизацию v0.5.4 и не запускать стенды без действующей авторизации. Не начинать v0.5.6 или релиз. Ниже исторические задания.

---

# v0.5.4 · завершение итерации

21.12.2026 · [ST06 ACCEPTED WITH LIMITATIONS](tests/v054/st05/st06/UAT_DECISION.md). Владелец принял технические результаты C без полной ручной UAT. UAT-001 исправлен, обязательный ручной повтор отменён. Физический Retina — NOT PERFORMED. AC31 PARTIAL, AC36 PASS в доверенном изолированном профиле. Стенды B и C остановлены, очистка подтверждена. Релиз не разрешён.

Продолжать с локальной контрольной точки. Сначала сверить ветку и решение по составу v0.5.5. Старые HEAD, инструкции запуска ST06 и запреты на переход ниже исторические. Не переиспользовать адреса и допуски ST06. Не трогать защищённые ресурсы, PG14, credentials и Teradata.

Кандидат C `ec09362fab5c954f389eb466cd3495a9ff0a785d7689fa9d0222c217bc8403bb`.

## Исторические сведения

---

# v0.5.4 · ST05-F COMPLETE · 20 декабря 2026

**ST05-F COMPLETE · ST06 ожидает отдельного допуска.** develop/v0.5.4, HEAD 49f82c17e931b6d1d59cc842f6dec83191e78ec4. Кандидат B `8838e474ee5b18e5bfd6f37976f5deb40c37dee6022cca91004dd3148cb05bb6`. [FG04c PASS](tests/v054/st05/fg04c/REPORT.md). Один запуск CSV → Parquet, SUCCEEDED и PUBLISHED. DuckDB подтвердил 3/3 строки. Очистка PASS. ST05 завершён с документированными ограничениями. Проверка из корня `.venv/bin/python -ISB tests/v054/st05/completion/verify.py`. FIX01–03 получили статическое APPROVE. Перед FG04c прошли 56 автономных и 32 адресные проверки. Исторический ST05 включает 1589 Python без integration, 100 frontend, 18 ETL и Browser E2E на B. 22 integration и 28 пар хранилищ с форматами перенесены с A. 836 — ранняя выборка. В числе SQL-профилей есть ClickHouse.

**[SEC-054-001 · CLOSED](tests/v054/st05/SEC-054-001.md).** 19 декабря владелец принял остаточный риск. Исторический PG14 выведен из эксплуатации. Чтение пароля и попытка подключения подтверждены, стадия аутентификации неизвестна. Не использовать прежние реестры. Условие по инциденту выполнено. Допуск использован. Сеть остаётся внутренней без публикации портов Docker. Для нового стенда нужен новый допуск. Автоматический повтор запрещён. Отдельный допуск обязателен для ST06. Релиз, Git-операции доставки и v0.5.5 не разрешены. Предложено 39 PASS и AC31 PARTIAL. [MEM COMPLETE](tests/v054/st05/closure/MEM_RECONCILIATION_FINAL.md) — 35 PASS, 9 PARTIAL, 1 NOT VERIFIED, 5 BLOCKED. Teradata закрыта, AC33 v0.5.3 PARTIAL.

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

# v0.5 — ожидание пользовательской оценки

E01–E09 завершены,28/28AC PASS, independentAPPROVE, backend881/frontend61/integration22/installedBrowser2E2EPASS. ПрочитайактуальныйверхPROJECT_HANDOFF/REPORT/ACCEPTANCE/REVIEW. Currentbranchdevelop/v0.5; code0.5.0.dev0. Все58screenshots/7contactsпросмотрены, finaldocs/build/install/integrityготовы. Не перепроектируйпродуктине начинайv06.

Ownerpreviewактивен: http://127.0.0.1:61438/pipelines/d849f81e-8e20-4e4c-820c-5cc8a6165ab8 ; PTYsession42497/ownharnessPID95004/APIPID95020. ТолькоsyntheticUUIDfixturesнадвухNEWv05stand. Targetпустдоexplicitgrant/Start. Verifycommandвrunbook. Не запускайконкурентныйharness; стоптолькоCtrlCсвоегосеансаидождатьсяcleanup. PreviewreportотделёнотBrowserreport, SHAunchangedregressionPASS. Codeнеизмененпослеfullregression. ProtectedPG5432/oldstands/данныенетрогать.

Следующийшаг: принятьfeedbackвладельца. v0.5commit/tag/pushне выполнялись и неразрешены автоматически; finaltagтолькопослеоценки/новогопоручения. Историческаяпауза нижеотмененасообщением«Продолжаем».

---

# Пауза v0.5 по просьбе владельца

Работа приостановлена до следующего сообщения владельца. После возобновления прочитай актуальный верх PROJECT_HANDOFF.md: installedwheel Browser2E2E и runbook actualTarget verifier PASS+cleanup, backend881/frontend61PASS. Осталось фактически посмотреть СВЕЖИЕscreenshots послеgraphfix (contact sheets ещёстарые), завершитьE09report/resources/securityintegrity/28AC/finalreview иREADME/CHANGELOG/RELEASE_NOTES. No releasev05tag/push, protectedPG5432/oldstandsне трогать. ДваNEWv05standretainedrunning; всеharnessAPI/workers/UUIDfixtureDB/roles последнегоrun очищены. Не перепроектируй выполненное.

---

# Продолжение v0.5 — ETL Execution Engine

Продолжи авторизованную реализацию E01–E09 без промежуточных согласований. Прочитай актуальный верх PROJECT_HANDOFF.md, docs/v0.5/SPECIFICATION.md/RUNBOOK.md/API.md/SECURITY.md и фактический код. E01–E08 реализованы, финал E09 впереди. Full backend881PASS, frontend61PASS, real all13/PG14/PG18/type/relations/controls/faults/admission/APIcrash испытания выполнены; смотри актуальные JSON. Старые v01–04 acceptance artifacts неизменны. Осталось installedwheel Browser+обновлённыеscreenshots и фактический просмотр послеgraphreadabilityfix, runbook verifier, финальный security/build/review/28AC/report. Не объявляй непроверенное PASS.

Работа develop/v0.5, версия0.5.0.dev0. Никаких push/release tagv0.5 до оценки владельца, v0.6 не начинать. ProtectedPG5432/dataflow_pgdata/TASK004/oldstands/credentials не трогать. Только два зарегистрированных newv05stands изtests/v05/*reference.json; harness создаёт/удаляет собственныеUUIDfixtures, не запускай ихпараллельно. Независимый reviewer /root/review_v02 разрешён прямым требованием пользователя, implementationagents не нужны. При continuation не перепроектируй выполненное. Детальные ресурсы/команды/границы в handoff/runbook.

---

# Текущая авторизация v0.5 — ETL Execution Engine

НОВЕЙШИЙcheckpoint вверхуPROJECT_HANDOFF: all13PG14/18+cross-source,4typeprofiles,6fault/recoveryсценариев, realHTTPBrowserETL1test PASS/58screenshots/7sheetsфактическипросмотрены. Найден и исправлен initialgraphfitall readability; affectedbuild/Browserregenerationещёpending. E09незавершён (resource/admission/morefaults/security/immutable/APIcrash/build/wheel/sdist/fullreview/docs). Fullregression874PASS+1устаревшийmigrationcountassertисправлен→targeted6PASS; XMLещёс1failure, невыдаватьfullPASS. НовыйPG14run47a22ab7ce2c43aa99ae58bdb2bb5488port63151 иновыйPG18run36ccbf2f60d24ff3b75f1811c5925fdcport62756runningretained. ТестовыеUUIDБД/роли/APIпоследнихrunsочищены. Старыеprotectedresourcesне трогались. Неостанавливатьсяпослеworkingprototype:довести28AC. Никакихpush/tagv0.5доownerоценки.

Продолжение: читай текущий верх PROJECT_HANDOFF.md. Первый реальный worker Append30005строк и controlled failure/rollback/idempotency/restart/cancel PASS на новом PG18run36ccbf2f60d24ff3b75f1811c5925fdc/port62756. Reference tests/v05/stand-reference.json; create_stand.py НЕ повторять для обычного retest. `tests/v05/first_append.py --control` создаёт/очищает только собственные базы/роли. Все30006targetrows реально сверены, cleanupPASS. Код controller/lease/api добавлен, ещё неполон; UI отсутствует, PG14новый ещё не создан. Reviewfixes внесены, перепроверка запрошена;28AC всё ещё PENDING. Следующий шаг: адресные regressions reviewfixes, успешный controllerUpsert, расширение PG14/18 allnodes/fault/resources, recoveryresolve, ExecutionUI+preview, затемE09. Полный scope не заменять первым прототипом. Никаких push/tagv0.5 до оценки.

Владелец принял v0.4 и разрешил автономную v0.5/E01–E09, необходимые зависимости, изолированные PG14/18 испытания, фактическое исполнение синтетического ETL, frontend/backend, исправления и независимый review. Предыдущие запреты на v0.5 и исполнение относятся к историческим версиям. Baseline v0.4.0/c946a4b уже зафиксирован и сохранён. Рабочая ветка develop/v0.5; push/publication/destructive Git запрещены, tagv0.5.0 до пользовательской оценки не создавать, v0.6 не начинать. Protected127.0.0.1:5432/dataflow_pgdata/TASK004/действующиеcredentials не менять; ETL/миграции только в идентифицированных собственных ресурсах. Connection Check и Metadata Collection контракты сохраняются. Write default-deny, explicit Target grant+run confirmation. Текущая разработка и acceptance: docs/v0.5/SPECIFICATION.md и tests/v05/ACCEPTANCE.md. Старые checkpoints ниже — история.

---

# Release v0.4.0 — распоряжение владельца

Владелец прямо разрешил release commit, аннотированный tag v0.4.0 и push в GitHub. Это распоряжение заменяет прежний запрет фиксации/push до оценки UI. Релизная версия Python/frontend — 0.4.0, ветка develop/v0.4. Техническая приёмка22/22PASS и independentAPPROVE сохранены. Изменения runtime относительно принятого development snapshot ограничены версией; прежние live/screenshots evidence сохранены, адресные release-проверки записаны отдельно в tests/v04/release-preflight.json и release-build.json. Существующие stable tags не менять, force push и GitHub Release не создавать. v0.5 не начинать. Фактические release refs проверяются в Git/GitHub; исторические checkpoints ниже относятся к состоянию до этого распоряжения.

---

# Продолжение DataFlow Manager v0.4 — пользовательская оценка

Работай по-русски в этом репозитории. Прочти AGENTS.md, верх PROJECT_HANDOFF.md, tests/v04/REPORT.md и ACCEPTANCE.md, docs/v0.4/REVIEW.md и RUNBOOK.md. Нормативная модель/API/registry/AST/plan/UX — docs/v0.4/SPECIFICATION.md.

P01–P07 завершены,22/22 технических AC PASS, independent review APPROVE. Backend853passed(771старых+82новых), frontend55passed, отдельноreal legacyintegration22passed, realstorage11сценариевPASS,2BrowserE2E(legacyCRUD/Check+offlinePipeline)PASS/no skips.78screenshots обеихтем100/125/150,6contact sheets иresponsiveoriginals реально просмотрены. Все7reviewдефектов ивизуальныепроблемыshort150%canvas устранены. RuntimeSourceDB отключаетсяпередпроектированием,sourcePOST0/sourceSessions0;ETLexecution/userrecords/targetwrites отсутствуют.

Следующий шаг — оценка нового конструктора владельцем. Не начинатьv0.5,не создаватьv0.4.0tag,неpush/publish. v0.4измененияне закоммичены; stablelocaltagsv0.1.0/3da93cf,v0.2.0/3b5dd46,v0.3.0/8dc9ea3не менять. Старыеcheckpointsисторические;не возобновлятьзавершённоепроектированиеи не повторятьдостаточныепроверкибезновогоконкретногодефекта.

ДляоценкипослеDockerDesktop: `uv --cache-dir .uv-cache run python tests/v04/live.py --preview`. DynamicURL выводитсявstdout;Ctrl+Ccleanupsownfixtures/API. Толькоаттестованныйновыйv04stand изtests/v04/stand-reference.json/run1d18ad97a7b848ef961af13688d650af. Онrunningretainedдляpreview;API/UUIDfixturesудалены. FreshTLS+flockвстроены. create_stand.py создаётНОВЫЙресурс,не запускатьдляобычногоповтора. Credentials/rawdiagnosticsтольковignoredowner-onlyprivateкаталоге,невыводитьих.

ProtectedPG127.0.0.1:5432,volume dataflow_pgdata,TASK004,старыеstands/данные/действующиеcredentialsне трогать. Migration0004проверенатольконаизолированномstand,forward-only;protectedБДнемигрирована. Evidenceпринятыхv01–03неизменны. Source/live/build/secret/tagintegrityPASS,sdistвключаетmigrations/frontend/locks/scripts/docsбезлокальныхсекретов. ОграниченияиполныекомандывREPORT/RUNBOOK.
