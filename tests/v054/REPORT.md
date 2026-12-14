# DataFlow Manager 0.5.4.dev0 · технический отчёт

13 декабря 2026. Ветка develop/v0.5.4 поверх локального аннотированного v0.5.3 (ecc4892). Кандидат для оценки в изолированном профиле. [Фиксированные критерии](ACCEPTANCE.md) оцениваются раздельно. Пользовательская приёмка не проводилась в рамках этого отчёта. Предыдущие 32 PASS, 4 PARTIAL и 4 NOT VERIFIED сохранены. TERADATA-LIVE-ACCEPTANCE открыт, эксплуатация закрыта. [Инцидент Vertica](../v053/SECURITY_INCIDENT.md) оставляет прежний AC33 PARTIAL. Замена ключей и CA не позволяет исключить внешние копии.

## Реализация

- F01, F03, F06. [SDK и матрица всех коннекторов](../../docs/v0.5.4/SPECIFICATION.md) объединяют Local FS, удалённые транспорты, Dataset, инвентарь, Hive-партиции и публикацию. Девять SQL-профилей и четыре файловых проверены в своих границах.
- F02, F04. [Hadoop 3.4.1 и OpenSSH 10.6p2](../../docs/v0.5.4/REMOTE.md). Защищённый вход через HTTPS gateway к реальным NameNode и DataNode в общем приватном namespace. Внутренний simple допустим только в тесте. Kerberos, HA и промышленный кластер не проверены. Для SFTP обязательны проверенный host key и серверная изоляция.
- F05. [Форматы, опции, ограничения и матрица типов](../../docs/v0.5.4/FORMATS.md). F07. [MinIO RELEASE.2025-09-07T16-13-09Z](../../docs/v0.5.4/MINIO.md). AWS не проверен.
- F08. [Storage Explorer и Designer](../../docs/v0.5.4/UI.md) встроены в Console. F09. [Установка и preview](../../docs/v0.5.4/RUNBOOK.md), [ресурсы](RESOURCES.md), [версии библиотек и сведения о лицензиях](LICENSES.md).

## Чтение и запись

Каждый PASS означает запись нового файла, обратную передачу и сверку данных. Использованы синтетические данные. Проверки отдельных форматов с независимыми читателями, искажёнными файлами и пределами выполнялись [отдельно](test_formats.py). Матрица не распространяется на все сочетания типов и кодеков.

| Формат | [Local FS, test_each_format](test_storage.py) | [SFTP](remote-sftp.json) | [HDFS](remote-hdfs.json) | [MinIO](minio-results.json) |
|---|---|---|---|---|
| CSV | PASS | PASS | PASS | PASS |
| JSONL | PASS | PASS | PASS | PASS |
| JSON | PASS | PASS | PASS | PASS |
| Parquet | PASS | PASS | PASS | PASS |
| ORC | PASS | PASS | PASS | PASS |
| Avro | PASS | PASS | PASS | PASS |
| XLSX | PASS | PASS | PASS | PASS |

Итого 28/28 пар. Локальный ORC требует штатного доступа macOS к sysctl CPU. В ограниченной песочнице 6/7, после диагностики в поддерживаемом окружении 7/7. Файловое чтение по диапазону проверено отдельно от декодирования полной ограниченной копии.

## Межплатформенные ETL

18/18. Для каждой строки отчёта проверено полное совпадение значений назначения с заданным независимо ожидаемым результатом. Три выходные записи в каждом потоке, кроме четырёх в №4. Сверка выполнялась вне ETL-читателя, в том числе через прямой вызов той же библиотеки для Avro и ORC. Стенды запускались поочерёдно в ходе разработки. Это совокупность прогонов нескольких срезов кода.

| № | Поток | Проверка назначения | Протокол |
|---|---|---|---|
| 1 | Local CSV → PostgreSQL 18.6 | SELECT ORDER BY id | [PASS](live-sftp-hdfs-s3-browser.json) |
| 2 | PostgreSQL → Local Parquet | DuckDB | [PASS](live-sftp-hdfs-s3-browser.json) |
| 3 | Local XLSX → Oracle 23.26.0.0.0 | TCPS SELECT | [PASS](oracle-storage-results.json) |
| 4 | SQL Server 16.0.4335.5 → Local XLSX | XML книги, строка с признаком формулы, NULL, Unicode | [PASS](mssql-storage-results.json) |
| 5 | SFTP CSV → ClickHouse 25.8.33.6 | SELECT | [PASS](sql-storage-results.json) |
| 6 | MariaDB 11.4.14 → SFTP Avro | fastavro | [PASS](sql-storage-results.json) |
| 7 | SFTP JSONL → MySQL 8.4.13 | SELECT | [PASS](sql-storage-results.json) |
| 8 | PostgreSQL → SFTP JSON | json.loads | [PASS](live-sftp-hdfs-s3-browser.json) |
| 9 | HDFS Parquet → Greenplum 7.1.0 | SELECT | [PASS](gp-storage-results.json) |
| 10 | Greenplum → HDFS ORC | PyArrow ORCFile | [PASS](gp-storage-results.json) |
| 11 | Oracle → HDFS Avro | fastavro | [PASS](oracle-storage-results.json) |
| 12 | HDFS ORC → Vertica 25.4.0-0 | SELECT | [PASS](vertica-storage-results.json) |
| 13 | Vertica → MinIO Avro | fastavro | [PASS](vertica-storage-results.json) |
| 14 | MinIO ORC → StarRocks 4.0.18-bebaa45 | SELECT | [PASS](star-results.json) |
| 15 | HDFS + MinIO → Join → StarRocks | SELECT | [PASS](star-results.json) |
| 16 | PostgreSQL + Local → Union → Aggregate → MinIO Parquet | DuckDB по партициям | [PASS](live-sftp-hdfs-s3-browser.json) |
| 17 | MinIO Parquet → HDFS Parquet | DuckDB по партициям | [PASS](live-sftp-hdfs-s3-browser.json) |
| 18 | HDFS Parquet → Transform → SFTP Parquet | DuckDB | [PASS](live-sftp-hdfs-s3-browser.json) |

При первом испытании №17 публикация не подтверждена, manifest отсутствовал. Исправлена передача разделителя = в пути WebHDFS. Успех подтверждён новыми запусками, включая [повторный прогон](live-sftp-hdfs-s3.json).

## Отказы, безопасность и нагрузка

[Реальная остановка worker](fault-results.json) после первой части оставила одну подтверждённую часть без manifest. После перезапуска сохранён IN_DOUBT, новый запуск заблокирован. Отказано без grant, без подтверждения и при изменении входа. Отмена до старта проверена отдельно. На SFTP и HDFS инъекция утраты ответа после реального rename дала unknown_write_result без повтора. Конкурентное создание дало ровно одного победителя. На MinIO проверены условные операции PUT и CompleteMultipartUpload, версии и адресная отмена по UploadId. Нет общего rollback. [Локальные инъекции](test_storage.py) охватывают нехватку места, бюджет памяти, ошибки частей и manifest. Реального заполнения системного диска не было.

[Проверки путей и полномочий](test_storage.py), [SSH, TLS и redirect](test_remote.py), [архивы, XML и формулы](test_formats.py), [проверка известных значений, маркеров ключей и шести синтетических секретов](integrity.json). Сканирование ограничено перечисленными в протоколе файлами и точными значениями. Оно не охватывает внешние копии или произвольные преобразования. Нужны отдельные доверенные корни без посторонних писателей, изоляция серверов и контроль происхождения входных файлов.

[Нагрузка Local CSV](performance-results.json) составила 100 005 строк, 309 609 475 байт, 204 файла, 4 партиции, 51 пакет записи и 404 чтения. Независимый csv и SDK сверили все значения, отбор вернул 25 001 строку. Запись заняла 7,504 с, независимая проверка 3,049 с, чтение 4,929 с, всего 16,943 с. Пиковый RSS 197 812 224 байта меньше объёма набора. Ограничение DuckDB 32 МиБ применялось к генератору. Жёсткого ограничения памяти процесса средствами ОС нет.

## Браузер

[Chromium 159.0.8154.6](browser-results.json), установленный wheel, живой HTTP. Десять групп действий включают создание и Check четырёх источников, Explorer, выбор файла и набора, явную схему, лист, фильтр партиций, Preview, снимок, отказ пути, создание потока дублированием шаблона, сохранение лимита строк в снимке назначения, настройку Target, сохранение версии, подтверждение, запуск и историю публикации. Выходной Parquet запуска 1dbb150e-b2cb-4bec-9e97-6da29e6d685e дополнительно сверен через DuckDB. Offline означает доступ к сохранённой схеме без перечитывания файла. Отключение сети целиком не имитировалось.

Все шесть кадров просмотрены. Viewport 1536 × 960, DPR 2. Физическая панель MacBook владельца отдельно не проверялась.

| Тема | 100% | 125% | 150% |
|---|---|---|---|
| Светлая | [кадр](screenshots/light-100-retina.png) | [кадр](screenshots/light-125-retina.png) | [кадр](screenshots/light-150-retina.png) |
| Тёмная | [кадр](screenshots/dark-100-retina.png) | [кадр](screenshots/dark-125-retina.png) | [кадр](screenshots/dark-150-retina.png) |

## Регрессия и поставка

- Python 3.12.6 на macOS 15.7.3 Intel. pytest без integration дал 1519 PASS за 94,06 с и два предупреждения. В предыдущем параллельном прогоне recovery_budget_exhausted занял 5,04 с при пороге 5 с. При параллельном выполнении итогового браузерного сценария один раз возник SupervisorCleanupFailure в test_ipc_loss_revokes_admission_and_external_restart_recovers (1518 PASS, 1 FAIL). Полный отдельный повтор прошёл без изменения порогов. Причина нестабильности при нагрузке не установлена. [Сводка](regression.json). Frontend дал 100 PASS в 11 наборах за 8,43 с. [Legacy integration](integration-results.json) дал 22 PASS на отдельном PG18.6.
- [Миграция 0009 → 0010](migration-results.json) сохранила данные девяти таблиц, расшифровку credentials, историю, версии, права и старый S3 binding. Синтетические записи подготовлены текущим harness на прежней схеме с использованием wheel v0.5.3 для старого S3. Проверены результаты PG и MinIO. Прежние полные матрицы bulk и Upsert не повторялись целиком. Сохраняются ранее полученные свидетельства для неизменённых SQL-профилей.
- [Сборка](build.json), [шесть вариантов установки](optional-results.json), uv lock --offline --check и installed smoke. Совпали две сборки frontend, Python и статика wheel со своим исходным срезом. Побайтовая идентичность двух архивов sdist не заявляется. Проверка метаданных лицензий не определяет права на распространение серверных образов.
- [Backend review](REVIEW.md) и [UI review](REVIEW_UI.md) после исправлений дали APPROVE в указанных областях. Они не охватывают произвольные недоверенные файлы и любые серверные конфигурации.
