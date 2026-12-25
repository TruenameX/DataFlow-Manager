# DataFlow Manager v0.5.7 · Distributed Execution · C01–C06

**Software implementation PARTIAL · Local real Spark validation BLOCKED · Full infrastructure acceptance BLOCKED.** Technical Acceptance NOT READY. Release NOT AUTHORIZED. Manual UAT NOT PERFORMED.

Ветка develop/v0.5.7, HEAD 5b20fc4c97eed0cdffbc8f77e5dea00784060f2e, master 7fdd6e8c1125dda8e4256c5b35b063dc62206826. Backend 0.5.7.dev0, frontend 0.5.7-dev.0, миграция 0010_storage. [Входной кандидат](cycle/integrity.json) 298c3600f2f0cd43c1d3df671c8a3eaa74554835844e88bdef387cf3a330c91e проверен по 235 файлам. [Предыдущий отчёт](cycle/previous-REPORT.md). [Новый манифест](integrity.json) d33572dd0b39539287855abdaaf053f7ef8abdb3721d0fd1c7cc8eb85beea3f8, 237 входов. Относительно входного манифеста добавлены distributed.py и lifecycle.py, изменены 15 входов. [Рабочее дерево относительно HEAD](changes.txt) включает также предыдущую разработку v0.5.7. Git-операций записи не выполнялось.

## Интеграция

| Участок | Статус | Реализовано | Остаток |
|---|---|---|---|
| C01 · D01, D04, D05 | PARTIAL | Отдельный Spark Prepare, сохранение в штатном ExecutionRun, повторная проверка Source, IPC и Exchange | Реальная передача через production Gateway отключена |
| C02 · D02, D03, D09 | PARTIAL | Выбор профиля и согласие на конкретные Source, кластер, операцию и план, отдельное от Grant | Подтверждение закрыто при отсутствии допуска |
| C03 · D05, D10 | PARTIAL | JAR, проверка SHA-256, регистрация, запуск фиксированной команды, Supervisor | Нет системного guard и подключения его к сервису, нет реального Submit |
| C04 · D06, D07 | PARTIAL | Проверки квитанций партиций и блоков, схема, digest, однократная выдача, существующий Writer | Отсутствует результат реальных Executors и независимое чтение Target |
| C05 · D08, D09 | PARTIAL | Java listener, раздельные ID, task, input/output, shuffle, spill, давность, Monitor и History | Реальные события кластера не получены |
| C06 · D05, D10 | PARTIAL | CAS, отмена, проверка отсутствующей регистрации, запрет replay, подтверждение очистки и сохранение IN_DOUBT | Нет сквозного перезапуска, аварии Driver и Executor, сетевых отказов и неопределённого COMMIT на реальном пути |

## Стенд и измерения

Docker Desktop linux/amd64, 9 CPU, 10 423 848 960 байт общей памяти VM. Свободно около 232 ГиБ на Mac, 154 ГиБ в overlay при сборке. Это не гарантия свободного бюджета в момент запуска. [Образ Spark](https://hub.docker.com/_/spark) закреплён по digest в [скрипте](cycle/linux.py). [Apache License 2.0](https://github.com/apache/spark/blob/v4.3.0/LICENSE), [условия Temurin](https://adoptium.net/about/faq/). [Протокол Linux](cycle/285c550af08e42a698fafc7c59d81d2c.json) фиксирует образ, контрольные суммы исходников, библиотеки, JDK 17.0.21.1 и побайтовое сравнение двух сборок. SHA-256 JAR 9c540645c47425ec9f43c9397e1d0374bc199f66d341d5b04b3e13b6d3f32765.

Для компилятора подтверждены cgroup 1024 МиБ и 2 CPU, tmpfs 128 МиБ. Сборка без сети, host mounts и привилегий. Для стенда пока не подтверждены суммарная квота 2048 МиБ для локальных копий, staging, shuffle и spill, закрытые RPC и доступ только к mount конкретного задания, независимое завершение Driver и Executors. Три JVM по 512 МиБ heap и 1024 МиБ на процесс плюс Gateway 256 МиБ дают предварительный бюджет 3328 МиБ. Master, Worker, PostgreSQL и DFM учитывать отдельно. Два слота. Локальные нормативы не менялись.

Ни одно Spark Application не отправлялось. Маршруты PostgreSQL и Parquet, JOIN, COUNT, независимый эталон, аварии и восстановление Spark — NOT RUN. Подтверждения обработки блоков двумя исполнителями нет. Сборочный контейнер не является Worker. [Порядок допуска и испытаний](../../docs/v0.5.7/RUNBOOK.md) сохраняет два физических хоста для AC06.

## Проверки

- [Итоговая Python regression без integration](regression.json) 1729 PASS, 2 предупреждения за 121,84 с. Включает проверки DuckDB, Hadoop и Iceberg. Отдельные повторные live-матрицы Hadoop и Iceberg не выполнялись. [Промежуточный запуск](cycle/during-supervisor-edit.json) дал AttributeError в test_driver_files при изменении Jobs во время прогона. Повтор выполнен с неизменным итоговым манифестом. Адресные тесты входят в общий итог.

- [Адресные проверки](targeted.txt) 30 PASS. [PostgreSQL](cycle/integration-final.json) 22 PASS, [147 входов](cycle/inputs-final.json) сверены после сборки. Тесты PostgreSQL не запускают Spark.
- [Frontend](frontend.txt) 111 PASS, TypeScript без ошибок. [Геометрия](geometry.txt) 360 профилей, 13 типов узлов и 14 связей. [Браузер](browser.json) обе темы × три масштаба. Settings, mTLS Check и переход к исполнению на FastAPI без lifespan, сервисной БД и активного контроллера. Проверен настоящий JAR при открытии шлюза. Prepare → Target Result целиком не проверен.
- [Исторические шесть отказов](completion/regression-first.json) относятся к запуску процесса, ожиданию готовности, сокетам и остановке. В этих тестах есть окна 2–4 с на отдельные события. [Повтор](cycle/timing.txt) 6 PASS. [Прежний Hadoop](completion/frontend-first.txt) 5610 мс при лимите 5000 мс. [Повтор](cycle/hadoop.txt) 1671 мс. Общее время теста DNS не равно сроку одного события. Чувствительность к конкуренции за CPU вероятна, точную причину старых отказов первичные логи не доказывают. Лимиты ожидания не увеличены.
- [Сборки](build.json) и [установка](cycle/install.json) подтверждены с подготовленными зависимостями. При offline --no-index не удалось развернуть весь набор в чистую область. Проверка установленного wheel выполнялась без Java в PATH, с локальным Host и импортом из выделенной области.
- [Ревью](REVIEW.md) и [AC01–AC19](ACCEPTANCE.md). Долг прежних версий остаётся отдельно, включая AC31 PARTIAL, Teradata BLOCKED и ограничения Iceberg.

## Очистка

Оба новых стенда PostgreSQL остановлены, остаток 0 по [первому](cycle/integration.json) и [финальному](cycle/integration-final.json) протоколам. По трём меткам сборки повторно проверено отсутствие контейнеров. Закрыты HTTPS, HTTP и браузер, временные сертификаты и каталог установки удалены. Сохранены JAR, проверенный образ в локальном кеше, пакеты и протоколы. Аварийное завершение работающего Spark не испытывалось.
