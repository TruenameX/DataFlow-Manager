# AC01–AC19 · v0.5.7

Сохраняются [утверждённые формулировки](../../../docs/v0.5.7/PROPOSAL.md#матрица-приёмки). PARTIAL обозначает проверенную часть. BLOCKED означает отсутствие требуемого стенда или безопасного пути выполнения. AC18 относится к установке с подготовленными зависимостями.

| AC | Статус | Доказательство и недостающая проверка |
|---|---|---|
| AC01 | PARTIAL | [test_local и test_no_default](../test_spark.py), [интеграция](../cycle/integration-final.json). Нет полного live-сравнения Target старых Pipeline. |
| AC02 | PARTIAL | mTLS проверен также для передачи блоков, реальный JAR проверен [шлюзом](../browser.json). Не подтверждены все отказы политик и защита внутреннего RPC. |
| AC03 | PARTIAL | test_unsupported, test_join, test_gateway_instructions. Детализация node ID на уровне компилятора. Не все типы и ранние ошибки проверены. |
| AC04 | PARTIAL | [Смена Parquet после READY](../runtime/2efd3ac61f2a40579fbe3c8120ff5df2.json) оставила Target пустым до Submit. Не покрыты все смены схемы, ревизии, профиля и времени READY вместе со старыми bindings. |
| AC05 | PARTIAL | [Два конкурирующих запуска](../test_isolation.py) и [потеря ACK](../runtime/ef7a935c24dc47308d9e9ae0541a020f.json). Нет одновременных Confirm в сервисной БД. |
| AC06 | BLOCKED | [Два исполнителя и журнал задач](../runtime/5ba5aca7ca49453e80fda1b5dda8c9ed.json) на одном Docker Desktop. Отсутствуют разные физические Linux-хосты. |
| AC07 | PARTIAL | [Эталон и DuckDB](../runtime/609849fda2604c34b74dd77842f9e46b.json) для NULL, границ int32, COUNT. [Join](../runtime/89b99c4c41d84024b284f6a6944ec5d4.json) на дубликатах. Не доказан тройной паритет для пустых групп, Unicode и перекоса ключей. |
| AC08 | PASS | [PostgreSQL](../runtime/89b99c4c41d84024b284f6a6944ec5d4.json) и [Parquet](../runtime/609849fda2604c34b74dd77842f9e46b.json) на штатном контроллере с независимым SELECT. Инструментирование открытий неизменённого Reader в [PG](../runtime/5ba5aca7ca49453e80fda1b5dda8c9ed.json) и [File](../runtime/ef7a935c24dc47308d9e9ae0541a020f.json). |
| AC09 | PARTIAL | [Отзыв](../runtime/8631a63d42e743a58dc6d2b6d395d210.json) и [отмена](../runtime/8fad69bac4e04b49a1685139ad5f2ef9.json) до выдачи разрешения на COMMIT. Target пуст. Повреждение, неполнота и подмена попытки требуют сквозного теста с отдельным SELECT. |
| AC10 | PARTIAL | [Потеря ACK](../runtime/ef7a935c24dc47308d9e9ae0541a020f.json) и [разрыв ответа RUNNING](../runtime/89b99c4c41d84024b284f6a6944ec5d4.json) с восстановлением того же ID. Нужен разрыв на выдаче результата с проверкой устаревания метрик. |
| AC11 | PARTIAL | [Отмена работающего задания](../runtime/d7a0e5f776ae49abba7be4a453248aa0.json) и [короткий таймер стенда](../runtime/403425057906468b83e7a3785ab19242.json). Нет штатного timeout DFM при полностью недоступном шлюзе. |
| AC12 | PASS | [Отдельная JVM Executor при живом Worker](../runtime/1f9a5ab60f874fc8a67a32125856f5a7.json) и [Driver](../runtime/81129008a31f4088aaa14ed5070d188e.json) в разных запусках. Отказ без записи. PID при инъекции известен наблюдателю. |
| AC13 | PARTIAL | [Замена активного Gateway с UNKNOWN и подтверждённой отменой](../runtime/d871971c97b941d0a6549646b3570f7e.json). [Восстановление после выдачи](../runtime/149af8bd772e4bb7b13011aacac7c93e.json), [рестарт DFM после неопределённого COMMIT](../runtime/71c50f94f6ea4554a37f7bb1919ee063.json). Требуются потеря lease и аварийный рестарт контроллера на границах Submit и Result. |
| AC14 | PASS | [Блокировка Prepare до сверки](../runtime/faa0590a94b249e7b6808aabb9e4a360.json). [Фактический COMMIT с потерей ответа](../runtime/71c50f94f6ea4554a37f7bb1919ee063.json), IN_DOUBT до и после рестарта, SELECT, явная сверка, повтор без дублей. [Регрессия PARTIAL и публикации](regression.json). |
| AC15 | PARTIAL | [ENOSPC на Mac и в Linux](../runtime/89b99c4c41d84024b284f6a6944ec5d4.json), [аварийная очистка](../runtime/8ba807f2b75840e9978fe5ad4cd99176.json). Не подтверждены квота постоянного тома, ненулевой spill и полный баланс с журналами. |
| AC16 | PASS | [Отказ и отмена READY в браузере](../runtime/b9f439e61a8349f5a54a9ce66597886a.json). [Check → Target](../runtime/89b99c4c41d84024b284f6a6944ec5d4.json), шесть вариантов представления истории, [геометрия](../final/geometry.txt). |
| AC17 | PASS | [Python](regression.json), [интеграция](../final/integration.json), [frontend](../final/frontend.txt), [сборка](build.json), [паритет DuckDB](../runtime/609849fda2604c34b74dd77842f9e46b.json), [Iceberg](../final/v056.json), [Hadoop](../final/v055.json). |
| AC18 | PASS | [Две сборки frontend, wheel, sdist](build.json), [установка wheel на Intel](../cycle/install.json) с подготовленными зависимостями без Java в PATH и без кластера. [Два идентичных JAR в Linux](../cycle/285c550af08e42a698fafc7c59d81d2c.json), проверка манифеста Gateway. Чистая offline-установка зависимостей не подтверждена. |
| AC19 | PARTIAL | [Ревью](../REVIEW.md) ограничено инженерным профилем. [Манифест](integrity.json) и [сверка очистки](../runtime/verification.json). Остаются ограничения аудита внутреннего транспорта, квот и восстановления. |

Итого 6 PASS, 12 PARTIAL, 1 BLOCKED. Manual UAT — NOT PERFORMED.
