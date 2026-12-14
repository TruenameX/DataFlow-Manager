# Техническая приёмка v0.5.4 · 13.12.2026

**39 PASS, 1 PARTIAL, 0 NOT VERIFIED**. Сборка 0.5.4.dev0 пригодна для изолированной пользовательской оценки. Полная приёмка не закрыта. PASS ограничен конкретными профилями [спецификации](../../docs/v0.5.4/SPECIFICATION.md) и [отчёта](REPORT.md). Ссылки на тесты означают проверки текущего прогона, на JSON — соответствующий стенд. Оценки v0.5.3 остаются в прежней матрице.

| ID | Фиксированный критерий | Оценка | Основание и граница |
|---|---|---|---|
| AC01 | Обратно совместимое расширение Connector SDK | PASS | [Миграция и старый S3 binding](migration-results.json), [регрессия](integration-results.json) |
| AC02 | Независимость Storage Adapter и File Format Adapter | PASS | [Общие форматы](test_formats.py), [четыре транспорта](REPORT.md#чтение-и-запись) |
| AC03 | Универсальная модель File Dataset | PASS | [Выбор, инвентарь, схемы](test_storage.py), [смена входа](fault-results.json) |
| AC04 | HDFS Connection Check и защищённый профиль доступа | PASS | [HTTPS gateway](../../docs/v0.5.4/REMOTE.md), [реальный стенд](remote-hdfs.json), внутренний simple исключительно в изоляции |
| AC05 | HDFS Metadata и Directory Explorer | PASS | [Листинг, снимок](browser-results.json) |
| AC06 | HDFS пакетное чтение | PASS | [Семь форматов](remote-hdfs.json), [поток 9](gp-storage-results.json) |
| AC07 | HDFS запись и безопасная публикация | PASS | [Конкуренция и потеря ответа](remote-hdfs.json), [партиции](live-sftp-hdfs-s3-browser.json) |
| AC08 | Local FS Connector и изоляция разрешённых корней | PASS | [Корень 0700, проверка identity, запрет пересечений](test_storage.py) |
| AC09 | Local FS Metadata и Directory Explorer | PASS | [Браузер](browser-results.json) |
| AC10 | Local FS чтение и запись | PASS | [Семь форматов](test_storage.py), [многофайловый набор](performance-results.json) |
| AC11 | Local FS защита от traversal, symlink, hard link и TOCTOU | PASS | [Подмена корня, ссылки, специальные файлы, гонка создания](test_storage.py). Выделенный корень с доверенным владельцем |
| AC12 | SFTP Connection Check и SSH host key verification | PASS | [Пароль, Ed25519, неверный ключ](remote-sftp.json) |
| AC13 | SFTP Metadata и Directory Explorer | PASS | [Интерфейс и снимок](browser-results.json) |
| AC14 | SFTP чтение и запись | PASS | [Семь форматов и range](remote-sftp.json) |
| AC15 | SFTP изоляция путей и безопасная публикация | PASS | [OpenSSH chroot, symlink, один победитель](remote-sftp.json) |
| AC16 | CSV read/write | PASS | [NULL, пустая строка, табличный экспорт](test_formats.py), [нагрузка](performance-results.json) |
| AC17 | JSONL read/write | PASS | [Строгие объекты](test_formats.py), [поток 7](sql-storage-results.json) |
| AC18 | JSON read/write | PASS | [Ограниченный массив](test_formats.py), [поток 8](live-sftp-hdfs-s3-browser.json) |
| AC19 | Parquet read/write | PASS | [Проекция, типы](test_formats.py), [потоки 2, 16–18](live-sftp-hdfs-s3-browser.json) |
| AC20 | ORC read/write | PASS | [Stripes, пределы](test_formats.py), [поток 10](gp-storage-results.json), sysctl macOS |
| AC21 | Avro read/write | PASS | [OCF, nullable, logical types](test_formats.py), [поток 11](oracle-storage-results.json) |
| AC22 | Excel XLSX read/write | PASS | [Архив, XML, формулы](test_formats.py), [независимое чтение](mssql-storage-results.json) |
| AC23 | Полная матрица форматов и хранилищ: 28 комбинаций | PASS | [28/28 чтение и запись](REPORT.md#чтение-и-запись) |
| AC24 | Universal Type Mapping и корректность преобразований | PASS | [Матрица](../../docs/v0.5.4/FORMATS.md), [проверки](test_formats.py). Map и нативные UUID/JSON ограничены Parquet SDK. Неподдерживаемые преобразования закрыты |
| AC25 | Schema Discovery и безопасный Data Preview | PASS | [Explicit, embedded, inferred](test_formats.py), [явный просмотр](browser-results.json) |
| AC26 | Partitioned Dataset Model | PASS | [Пути, кодирование и чтение](test_storage.py), [поток 17](live-sftp-hdfs-s3-browser.json) |
| AC27 | Partition Discovery, Filtering и Pruning | PASS | [Проверка выбранной партиции](performance-results.json), равенство по логическому пути |
| AC28 | Расширенный S3/MinIO Connector | PASS | [MinIO, STS, версии, range, multipart, manifest](minio-results.json) |
| AC29 | File Publication Contract и защита от перезаписи | PASS | [Конкуренция](test_storage.py), [SFTP](remote-sftp.json), [HDFS](remote-hdfs.json), [MinIO](minio-results.json) |
| AC30 | Fault handling, cancellation, recovery и cleanup | PASS | [Убитый worker и перезапуск](fault-results.json), [инъекции](test_storage.py), [multipart](minio-results.json) |
| AC31 | Resource limits и потоковая обработка | PARTIAL | [Пакеты и RSS](performance-results.json), [review](REVIEW.md). Возможен краткий пик нативного декодера между измерениями RSS при недостоверных метаданных |
| AC32 | Все 18 обязательных межплатформенных ETL-потоков | PASS | [18/18 с сопоставлением значений](REPORT.md#межплатформенные-etl) |
| AC33 | Capability-aware Physical Planner | PASS | [Проверка планировщика](REVIEW_UI.md), [запрет старта](fault-results.json), predicate pushdown выключен |
| AC34 | Storage Explorer и Metadata Repository | PASS | [Четыре профиля и offline](browser-results.json), [снимки](migration-results.json) |
| AC35 | ETL Designer и Execution Workspace | PASS | [Сохранение, подтверждение, запуск и история](browser-results.json). [Ограничение строк на файл](test_storage.py), имена и manifest фиксированы безопасной стратегией |
| AC36 | Сетевая, файловая безопасность и защита credentials | PASS | [Сеть](test_remote.py), [файлы](test_storage.py), [сканирование](integrity.json). Только доверенный изолированный профиль |
| AC37 | Нагрузочные испытания и независимая проверка результатов | PASS | [100 005 строк](performance-results.json) |
| AC38 | Реальные интеграционные и Browser E2E испытания | PASS | [Установленный пакет](browser-results.json), [стенды](RESOURCES.md) |
| AC39 | Регрессия предыдущих версий, тем, масштабирования и Retina | PASS | [Регрессия и шесть кадров](REPORT.md#браузер), Chromium DPR 2 |
| AC40 | Воспроизводимая сборка, документация и independent review | PASS | [Сборка](build.json), [установка](optional-results.json), [backend](REVIEW.md), [UI](REVIEW_UI.md), [запуск](../../docs/v0.5.4/RUNBOOK.md) |
