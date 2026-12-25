# v0.5.7 · Spark Runtime Integration · 24.12.2026

**Software implementation PARTIAL. Local real Spark validation PARTIAL. Full infrastructure acceptance BLOCKED.** В инженерном профиле реальный ETL прошёл. Штатный Submit закрыт. Technical acceptance NOT READY. Release NOT AUTHORIZED. Manual UAT NOT PERFORMED.

## Контрольная точка

develop/v0.5.7, HEAD 5b20fc4c97eed0cdffbc8f77e5dea00784060f2e. Проверены 237 входов [исходного кандидата](runtime/input-manifest.json) d33572dd0b39539287855abdaaf053f7ef8abdb3721d0fd1c7cc8eb85beea3f8.
[Новый манифест](integrity.json) b0d21a618d705a9535c91193ed78a647ba337e3bc4e2381134f86404f788a33d содержит 237 входов. В нём изменились gateway/lifecycle.py и gateway/service.py. [Файлы стенда](runtime/verification.json) учтены отдельно. Использован [прежний JAR](cycle/285c550af08e42a698fafc7c59d81d2c.json) 9c540645c47425ec9f43c9397e1d0374bc199f66d341d5b04b3e13b6d3f32765 без изменения Java. Сохранены [предыдущий отчёт](runtime/input-REPORT.md) и [промежуточный манифест](runtime/prior-manifest.json).

## INF01–04

| Участок | Проверено в инженерном профиле | Граница |
|---|---|---|
| INF01 | stand.py, isolated.py, run.py и live.py на хосте. Блокировка стенда, уникальные ID и метки, контроль PID, календарный и монотонный сроки, отдельная остановка. Нет Docker socket в контейнерах. | Один Docker Desktop Intel. Требуется независимый постоянный guard для штатного контура. |
| INF02 | IsolatedSupervisor, атомарный захват запуска в SQLite, наблюдение за Driver и Worker, проверка четырёх выходных партиций и подтверждение остановки до выдачи результата. | Перезапуск процесса сохраняет реестр в контейнере. Потеря контейнера и совместное восстановление lease контроллера не подтверждены. |
| INF03 | cgroup v2, read-only root, ограниченные tmpfs. [Отказ ENOSPC](runtime/6994fa00475e4af6ae929cd641f37b38.json) при выходе за 32 МиБ. | Нет общей физической квоты с копиями DFM на Mac и испытания с ненулевым spill. |
| INF04 | mTLS и привязка сертификата Gateway, PostgreSQL TLS/SCRAM, закрытая сеть Spark без публикации портов, отключённые REST Submission и UI приложения, внутренние UI Standalone. Worker с неверным секретом отвергнут. | Включены аутентификация Spark, network crypto и шифрование локального I/O. Требуется независимая проверка защиты всех внутренних каналов. |

VM amd64, 9 CPU, 10 423 848 960 байт памяти. Перед последним ETL MemAvailable 9 281 000 КиБ. Driver и каждый из двух Worker вместе со своим Executor ограничены по 1024 МиБ, heap Driver и Executors по 512 МиБ. Gateway 256 МиБ. Итого 3328 МиБ. Отдельно Master 512 МиБ, PostgreSQL 768 МиБ. Probe 128 МиБ завершён до нагрузки. По одному CPU на контейнер, два слота, лимиты PID 192 для Spark, 96 для PG и Gateway. Файловые области стенда до 788 МиБ tmpfs входят в память cgroup. Пики отдельных контейнеров не означают одновременного пика группы.

Первые две попытки с Zstd завершились ошибкой загрузки native library на noexec tmpfs (failed to map segment). Target остался пуст. Для shuffle map status и IO выбран LZ4, noexec сохранён.

## Реальное исполнение

[Smoke](runtime/c07272d2e0c948aab668d8e6f01f83e5.json) обработал 32 строки на двух Executors. Далее синтетический профиль предоставил разрешения для runtime.probe и runtime.execute. Использованы Connector SDK, Exchange, mTLS Gateway, Spark Standalone 4.3.0, Java 17 и существующий Target Writer. Сервисная БД авторизации и штатный Confirm через ExecutionController не участвовали. Проверка production возвращает infrastructure_acceptance_pending.

[PostgreSQL](runtime/5ba5aca7ca49453e80fda1b5dda8c9ed.json) и [Parquet](runtime/ef7a935c24dc47308d9e9ae0541a020f.json) читались дважды для INNER JOIN по ключу i % 8 при i от 0 до 30. GROUP BY и COUNT дают для ключей 0–6 по 16, для 7 ровно 9. Оба append проверены независимым SELECT с точной кратностью. После изменения обнаружения аварий [повторён PostgreSQL](runtime/02cbc22ad5414458942f901f80016c16.json). Application app-20261224063305-0000, Spark Job 0, Stage 0, Executor 0 и 1 прочли 13 и 18 строк первой ветви. Всего 3 стадии, 36 задач, 62 входных строки, 8 выходных, shuffle read/write по 3530 байт, spill 0, 10 721 мс. ID задач и время наблюдения в events и stats. Parquet проверен до последней правки аварийной ветви.

## Отказы и приёмка

[Матрица AC01–19](ACCEPTANCE.md) содержит первичные протоколы потери ACK, отмены, перезапуска Gateway, остановки Driver и Worker и неопределённого COMMIT. При IN_DOUBT проверены 8 фактически записанных строк и отказ повторного захвата HTTP 409. Автоповтора нет. Падение только JVM при живом Worker отдельно не проверялось. Для production нужны проверка отзыва Grant, restart контроллера, timeout и reconciliation с сервисной БД. [Независимое ревью](REVIEW.md) одобрило исправления в пределах инженерной проверки.

[33 адресных теста](runtime/contracts.txt), [сборки](build.json), [установка](cycle/install.json) и [браузер 6/6](browser.json) прошли. Браузер проверил Settings, Spark Check и переход к Execution в двух темах при 100/125/150%. Полный путь до Monitor, History и Target заблокирован. 1729 Python, 22 integration, 111 frontend и 360 проверок геометрии относятся к предыдущей регрессии неизменённых участков.

[Аварийный выход владельца при подготовке](runtime/6c77760fe2b449e29ac8ad067a153800.json) проверен отдельным процессом очистки. [Внешняя проверка](runtime/verification.json) охватила 17 операций, осталось 0 ресурсов стендов. Поле cleanup=PENDING до удаления контейнера отражает более ранний снимок Gateway.

Итого 3 PASS, 15 PARTIAL, 1 BLOCKED. Сначала закрыть ограничения INF01–04 и проверить штатный путь с сервисной БД и UI. Для AC06 нужны два отдельных Linux-хоста с ненулевой обработкой в одной стадии. [Порядок запуска](../../docs/v0.5.7/RUNBOOK.md).
