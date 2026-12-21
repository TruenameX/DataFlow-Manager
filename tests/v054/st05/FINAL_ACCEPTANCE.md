# ST05 · техническая переприёмка 0.5.4.dev0

**PARTIAL.** Оценка владельца не проведена. Релиз не разрешён. Предложение — 38 PASS, 2 PARTIAL (AC31 и AC36). Исторические [40 критериев](../ACCEPTANCE.md) остаются без изменений. Нет оснований повышать AC31 или считать отсутствие исходного раздела O закрытым вопросом.

## TA01–TA09

| Этап | Оценка | Первичное основание |
|---|---|---|
| TA01 | PASS | [Манифест](CANDIDATE_MANIFEST.json), HEAD 49f82c1, 13 изменённых и 8 новых файлов ST04-B, пользовательский handoff вне индекса. 1711 входов |
| TA02 | PARTIAL | [Сверка](MEM_RECONCILIATION.md), оригинальные 50 формулировок отсутствуют. [14 хешей логов ST04-B](ST04B_VERIFICATION.json) совпали |
| TA03 | PARTIAL | [Регистрация и инцидент](RESOURCE_REGISTRY.md), [ID и очистка](resources.json), [интеграционный профиль](INTEGRATION_REGISTRY.md) |
| TA04 | PASS | [28 комбинаций](STORAGE_RESULTS.json) на первом срезе, неизменные прямые адаптеры. Две неудачные попытки готовности HDFS сохранены отдельно |
| TA05 | PASS | [18/18](ETL_RESULTS.json), итоговый код, точная независимая сверка и [чтение истории](history.py) |
| TA06 | PASS в проверенном профиле | [Миграция и integration](INTEGRATION_RESULTS.json), [остановка после части](FAULT_RESULTS.json), контроль старых версий и отмены |
| TA07 | PASS | [Установленный wheel и Playwright](BROWSER_RESULTS.json), [6 снимков](screenshots/), Chromium DPR 2 |
| TA08 | PASS в проверенном профиле | [Регрессия](FINAL_REGRESSION.json), [независимая оценка](FINAL_REVIEW.md) |
| TA09 | PARTIAL | [Инструкция ST06](UAT_RUNBOOK.md), исправленный smoke PASS, решение по инциденту ожидается |

F01–F09 реализованы. RS01–02 подтверждены реальным завершением worker и recovery. RS03 проверен при активном stdout. RS04 частичен. RS05–06 подтверждены семью форматами и отказами записи. RS07 подтверждён ETL и fault. RS08 сохраняет PARTIAL по исходным MEM и инциденту. ST04-B остаётся PARTIAL до формальной сверки.

## Идентичность и методика

Основной агрегат — SHA-256 компактного JSON с отсортированными путями и SHA-256 каждого входа. В него входят src, frontend, migrations, scripts, tests до ST05, pyproject.toml, alembic.ini и uv.lock. Новые доказательства и редакционные тексты контролируются отдельно. [Верификатор](candidate.py) запускать из корня через `.venv/bin/python -IB tests/v054/st05/candidate.py`.

- A = `fa11ceb01bc8540ab78e841123c3a609f11b28327a6eba39d797d2b3e923f1b9`. Единственная разница с B — прежний хеш security/resource_limits.py, записанный в initial. В начальном status уже виден созданный для измерения candidate.py.
- B = `8838e474ee5b18e5bfd6f37976f5deb40c37dee6022cca91004dd3148cb05bb6`. Исправлена [гонка завершения](RSS_EXIT.md). Иные production-файлы после начала этапа неизменны. На B заново проверены все 18 ETL, миграция, fault, браузер, сборка и регрессия.
- S и 22 integration выполнены на A. Прямой тест storage не создаёт RssGuard. Интеграционный набор проверяет CRUD, БД и запреты, без запуска файловых worker. Для этих путей подтверждено совпадение исполняемого кода. Отдельный повтор 28 и 22 на B — NOT RUN. Миграция, файлы через worker и живые подключения проверены на B. Не складывать пересекающиеся наборы.
- Исходные harness из репозитория использовались в закрытой копии. Перенаправлены каталоги, реестры и создание ресурсов. Хеши временных адаптеров в resources.json. Команды ниже документируют прошедшие запуски. UUID и порты одноразовые. Не использовать их для новых запусков.
- На A поток 7 не прошёл prepare с cleanup_failed, затем новая фикстура прошла. В миграции A — SUCCEEDED с cleanup_failed при подтверждённой публикации. Непосредственная связь двух событий с гонкой не доказана. На B все 18 историй без ошибки с cleanup_confirmed, сохранены исходные результаты A. При первоначальной проверке истории ClickHouse получил отказ локального классификатора. В execution/domain.py:111 штатная семантика ACKNOWLEDGED. Повторный запрос проверяет ровно один ожидаемый тип исхода на поток и количество строк.
- Внешняя проверка назначения использует независимый путь чтения. Для части форматов общая библиотека декодирования сохраняется. В SQL сценариях проверялись типы на синтетических значениях, без исчерпывающей проверки всех значений домена. Контроль побочных эффектов ограничен изолированными назначениями, историей и ожидаемыми операциями. После неоднозначной публикации отсутствие manifest не доказывает отсутствие записи.

## Команды и окружение

macOS 15.7.3 Intel, Python 3.12.6, PyArrow 26.0.1, DuckDB 2.0.1, PostgreSQL 18.6. B в командах — временная копия /private/tmp/dfm-st05-fa11ceb01bc8. Для Python использовался `.venv/bin/python -IB`. Полные параметры базовых наборов и результаты по тестовым функциям — в FINAL_REGRESSION.json. Временные файлы и полные диагностические логи с возможными секретами не публикуются.

| Проверка | Аргументы и доказательство |
|---|---|
| SFTP, HDFS | stand.py remote_live a35bac6d96e4 и remote_live 94d6e82ecd15. FINAL_REGRESSION.remote_probes |
| 28 пар | storage.py a35bac6d96e4 94d6e82ecd15. STORAGE_RESULTS.storage |
| 1,2,8,16–18 | stand.py live 4d678680371f sftp hdfs s3. ETL_RESULTS.protocols.live-sftp-hdfs-s3.json |
| 4–7 | stand.py mssql_storage 4d678680371f и stand.py sql_storage 4d678680371f. Отдельные сервисные БД |
| 3,9–15 | mpp.py KIND 4d678680371f после boot для oracle и gp, create для vertica и prepare для star. Последовательно, после каждой группы clean |
| Сверка | history.py, чтение 18 UUID под read-only. ETL_RESULTS.runs |
| Отказы и совместимость | FAULT_RESULTS.command, INTEGRATION_RESULTS, TA06_DIAGNOSTICS_FINAL. Первая попытка integration 21/22, в копии отсутствовал публичный CA. После восстановления по SHA-256 новый стенд дал 22/22 |
| Браузер | stand.py live 4d678680371f sftp hdfs s3 e2e. Исходный storage-browser.mjs дополнен в копии через browser_additions.py. До запуска записан zz-limit.csv, восемь строк по 10 000 символов. После ETL — независимая сверка DuckDB |
| Smoke инструкции | preview.py --smoke, временный PG с новой схемой 0010, execution capabilities enabled и удаление собственных ресурсов. Отдельный launcher на .venv, без пользовательского ETL |

## AC01–AC40

Обозначения привязаны к текущему этапу. S — [адаптеры](STORAGE_RESULTS.json), R — [Python, MinIO, нагрузка и сборка](FINAL_REGRESSION.json), E — [потоки по номерам](ETL_RESULTS.json), I — [интеграция](INTEGRATION_RESULTS.json), F — [fault](FAULT_RESULTS.json), UI — [браузер](BROWSER_RESULTS.json). Отметка «косв.» означает регрессионную проверку связанного контракта без изменения его реализации в ST04-B.

| ID | Критерий | До ST05 | Затронут | Проверка и граница | Предложение |
|---|---|---|---|---|---|
| AC01 | Обратно совместимое расширение Connector SDK | PASS |косв.|I, схема 0009→0010, старый S3 binding v0.5.3, девять таблиц|PASS|
| AC02 | Независимость Storage Adapter и File Format Adapter | PASS |да|S, R roundtrip, общий реестр 7 форматов|PASS|
| AC03 | Универсальная модель File Dataset | PASS |да|S, F, смена входа, file_spec v1|PASS|
| AC04 | HDFS Connection Check и защищённый профиль доступа | PASS |косв.|UI, R remote_probes, HTTPS gateway, только изоляция|PASS|
| AC05 | HDFS Metadata и Directory Explorer | PASS |да|UI HDFS listing, S schema|PASS|
| AC06 | HDFS пакетное чтение | PASS |да|S, E9, E12, E15, E18, пакетное чтение|PASS|
| AC07 | HDFS запись и безопасная публикация | PASS |да|R remote_probes, E10–11, E17, конкуренция и потеря ACK|PASS|
| AC08 | Local FS Connector и изоляция разрешённых корней | PASS |да|S Local, R root_replaced и credential_overlap|PASS|
| AC09 | Local FS Metadata и Directory Explorer | PASS |да|UI Local, S, offline inspector|PASS|
| AC10 | Local FS чтение и запись | PASS |да|S, E1–4, R performance|PASS|
| AC11 | Local FS защита от traversal, symlink, hard link и TOCTOU | PASS |да|R test_storage, test_metadata_cleanup, доверенный uid|PASS|
| AC12 | SFTP Connection Check и SSH host key verification | PASS |косв.|UI, R remote_probes, host key и Ed25519|PASS|
| AC13 | SFTP Metadata и Directory Explorer | PASS |да|S, UI SFTP snapshot и preview|PASS|
| AC14 | SFTP чтение и запись | PASS |да|S, E5–8 и E18, реальные файлы|PASS|
| AC15 | SFTP изоляция путей и безопасная публикация | PASS |да|R remote_probes, chroot и потеря ACK|PASS|
| AC16 | CSV read/write | PASS |да|R CSV grammar, E1, E5, 100005 строк|PASS|
| AC17 | JSONL read/write | PASS |да|R JSONL overflow, E7|PASS|
| AC18 | JSON read/write | PASS |да|R JSON tail и structural bounds, E8|PASS|
| AC19 | Parquet read/write | PASS |да|R framing и projection, E2, E16–18|PASS|
| AC20 | ORC read/write | PASS |да|R expansion guard, E10 и E12. Остаток в AC31|PASS|
| AC21 | Avro read/write | PASS |да|R OCF и union rejection, E6, E11, E13|PASS|
| AC22 | Excel XLSX read/write | PASS |да|R XML ZIP checks, E3–4 и UI sheets|PASS|
| AC23 | Полная матрица форматов и хранилищ: 28 комбинаций | PASS |да|S 28/28 на A. Прямой слой не затронут дельтой B|PASS|
| AC24 | Universal Type Mapping и корректность преобразований | PASS |косв.|R typed temporal decimal, native precision, E в поддерживаемых профилях|PASS|
| AC25 | Schema Discovery и безопасный Data Preview | PASS |да|S и UI, явный sample, отказ на большом preview|PASS|
| AC26 | Partitioned Dataset Model | PASS |да|E16–17, R partitioned publication|PASS|
| AC27 | Partition Discovery, Filtering и Pruning | PASS |да|R filter 25001, UI partition filter|PASS|
| AC28 | Расширенный S3/MinIO Connector | PASS |да|R minio, versioning TLS STS, range и multipart. AWS не проверен|PASS|
| AC29 | File Publication Contract и защита от перезаписи | PASS |да|R fault_accounting, S, F и conditional MinIO|PASS|
| AC30 | Fault handling, cancellation, recovery и cleanup | PASS |да|F, R test_metadata_cleanup и test_resource_limits, I. Restart контроллера, без перезагрузки ОС|PASS|
| AC31 | Resource limits и потоковая обработка | PARTIAL |да|R, TA06_DIAGNOSTICS_FINAL. Короткие native peaks не исключены|PARTIAL|
| AC32 | Все 18 обязательных межплатформенных ETL-потоков | PASS |да|E1–18, 18 уникальных run id и сверка назначений|PASS|
| AC33 | Capability-aware Physical Planner | PASS |косв.|R planner и grant, E15–16, F отказ после prepare|PASS|
| AC34 | Storage Explorer и Metadata Repository | PASS |косв.|UI, I сохранность snapshots, S|PASS|
| AC35 | ETL Designer и Execution Workspace | PASS |косв.|UI версия, разрешение, запуск и история, F отказ без grant|PASS|
| AC36 | Сетевая, файловая безопасность и защита credentials | PASS |да|R файловые проверки и canaries. Нарушение изоляции раннего preview, см. реестр|PARTIAL|
| AC37 | Нагрузочные испытания и независимая проверка результатов | PASS |да|R performance, CSV Local, сверены 100005 строк|PASS|
| AC38 | Реальные интеграционные и Browser E2E испытания | PASS |да|UI на wheel, I 22 на A и migration на B, E1–18|PASS|
| AC39 | Регрессия предыдущих версий, тем, масштабирования и Retina | PASS |косв.|R 1589 и Vitest 100, UI 6 PNG DPR 2. Физический дисплей владельца не проверен|PASS|
| AC40 | Воспроизводимая сборка, документация и independent review | PASS |косв.|R wheel и sdist, два frontend build, FINAL_REVIEW. Без повторной установки всех optional extras|PASS|

## Гарантии и решение

AC31 «Resource limits и потоковая обработка». Предварительные проверки структуры, размеров и числа файлов отсекают известные нарушения. Ограничение вывода предотвращает переполнение управляемой части. Наблюдение ps независимо от IPC и измерение process peak позволяют прекратить дальнейшую работу при обнаружении превышения. Не гарантируются предотвращение аллокаций внутри PyArrow, суммарный лимит дерева, непропуск пика или измерение после аварии. Лимит DuckDB не распространяется на весь Python-процесс. Linux cgroup — BLOCKED, подходящего экспериментального профиля для безопасной проверки не готовили. Не ослаблять лимиты. Допустимы только доверенные локальные данные и изолированные синтетические ресурсы.

AC36 — при проверке инструкции запуска ранний вспомогательный сценарий прочитал прежние тестовые реестры и пароль PG14 и попытался подключиться. OperationalError до SQL. Неизвестно, был ли передан пароль серверу. Исправленный запуск исключает live/live_support, проверяет происхождение модулей и успешно удалил новый стенд. Инцидент остаётся открытым. Решение об отзыве тестового секрета и проверке журналов принимает владелец. До этого UAT не начинать. Не предпринимать действий на прежних ресурсах.

Предложение для нормативных документов — сохранить формулировки AC31 и AC36 и после решения владельца привязать согласованные оценки к идентификатору кандидата, профилю и отдельной записи об инциденте. Для MEM нужен оригинал раздела O. AGENTS, SPECIFICATION и ACCEPTANCE не редактировались.

## Заключительная проверка

После редакционных уточнений повторно собраны wheel и sdist. В сравнении с wheel из Playwright изменились только METADATA и RECORD. HTTP smoke прошёл повторно. См. after_documentation в [регрессии](FINAL_REGRESSION.json). Браузерный сценарий и независимое ревью на переупакованном архиве не повторялись. Временная копия ST05 удалена после проверки UID, режима, устройства, inode, маркера сессии и закрытого реестра. Контрольные суммы документов и материалов ST05 приведены в [отдельной ведомости](EVIDENCE_SHA256.json).
