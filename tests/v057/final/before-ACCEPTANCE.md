# AC01–AC19 · v0.5.7

Сохраняются [утверждённые формулировки](../../docs/v0.5.7/PROPOSAL.md#матрица-приёмки). PARTIAL обозначает проверенную часть. BLOCKED означает отсутствие требуемого стенда или безопасного пути выполнения. AC18 относится к установке с подготовленными зависимостями.

| AC | Статус | Доказательство и недостающая проверка |
|---|---|---|
| AC01 | PARTIAL | [test_local и test_no_default](test_spark.py), [интеграция](cycle/integration-final.json). Нет полного live-сравнения Target старых Pipeline. |
| AC02 | PARTIAL | mTLS проверен также для передачи блоков, реальный JAR проверен [шлюзом](browser.json). Не подтверждены все отказы политик и защита внутреннего RPC. |
| AC03 | PARTIAL | test_unsupported, test_join, test_gateway_instructions. Детализация node ID на уровне компилятора. Не все типы и ранние ошибки проверены. |
| AC04 | PARTIAL | test_bridge[changed] отвергает изменение плана. Не проверена смена реального файла между Prepare и запуском Spark. |
| AC05 | PARTIAL | [Два конкурирующих запуска](test_isolation.py) и [потеря ACK](runtime/ef7a935c24dc47308d9e9ae0541a020f.json). Нет одновременных Confirm в сервисной БД. |
| AC06 | BLOCKED | [Два исполнителя и журнал задач](runtime/5ba5aca7ca49453e80fda1b5dda8c9ed.json) на одном Docker Desktop. Отсутствуют разные физические Linux-хосты. |
| AC07 | PARTIAL | Реальный INNER JOIN на дубликатах и COUNT с shuffle. Не проверен полный паритет NULL, границ типов, пустых групп, Unicode и перекоса ключей. |
| AC08 | PASS | [PostgreSQL](runtime/5ba5aca7ca49453e80fda1b5dda8c9ed.json) и [Parquet](runtime/ef7a935c24dc47308d9e9ae0541a020f.json) → Spark → PostgreSQL append. Два сканирования src и два открытия data.parquet соответственно. По восемь проверенных строк, кратность подтверждена отдельным SELECT. Инженерная авторизация. |
| AC09 | PARTIAL | test_writer_contract и test_bridge проверяют отказ Grant и целостность. [Повторный claim](runtime/ef7a935c24dc47308d9e9ae0541a020f.json) получил 409. Нужен реальный отзыв Grant через сервисную БД. |
| AC10 | PARTIAL | [Разрыв до ответа Submit](runtime/ef7a935c24dc47308d9e9ae0541a020f.json) и [потеря Gateway](runtime/403425057906468b83e7a3785ab19242.json). Нет полного разрыва на получении результата с контролем устаревания в UI. |
| AC11 | PARTIAL | [Отмена работающего задания](runtime/d7a0e5f776ae49abba7be4a453248aa0.json) и [короткий таймер стенда](runtime/403425057906468b83e7a3785ab19242.json). Нет штатного timeout DFM при полностью недоступном шлюзе. |
| AC12 | PASS | [Потеря Driver](runtime/81129008a31f4088aaa14ed5070d188e.json) и [Worker с Executor](runtime/7594c9d468df49c1a948d7b205973531.json). Независимый monitor установил потерю контейнера, в обоих случаях FAILED и пустой Target. Падение только JVM при живом Worker отдельно не проверялось. |
| AC13 | PARTIAL | [Рестарт процесса Gateway](runtime/403425057906468b83e7a3785ab19242.json) сохранил Application ID, вернул UNKNOWN. Не проверены потеря lease и перезапуск DFM вместе со шлюзом. |
| AC14 | PARTIAL | [Потеря ответа COMMIT](runtime/b3bab315fb784afd808214acef81cc0e.json). IN_DOUBT, в БД восемь строк, повторный claim получил 409. Не пройдена reconciliation в штатном DFM. |
| AC15 | PARTIAL | [ENOSPC на 32 МиБ](runtime/6994fa00475e4af6ae929cd641f37b38.json), cgroup и [пики](runtime/5ba5aca7ca49453e80fda1b5dda8c9ed.json). Не достигнут ненулевой spill, нет физической общей квоты с локальными копиями DFM на Mac. |
| AC16 | PARTIAL | [Settings и mTLS 6/6](browser.json), [геометрия](geometry.txt), [тесты UI](frontend.txt). Нет Spark от Check до History. |
| AC17 | PARTIAL | [Предыдущая Python regression](regression.json), [PG](cycle/integration-final.json), [frontend](frontend.txt) для неизменённых компонентов. [Новые тесты Gateway](runtime/contracts.txt) и live-сценарии. Полный путь через штатный контроллер закрыт. |
| AC18 | PASS | [Две сборки frontend, wheel, sdist](build.json), [установка wheel на Intel](cycle/install.json) с подготовленными зависимостями без Java в PATH и без кластера. [Два идентичных JAR в Linux](cycle/285c550af08e42a698fafc7c59d81d2c.json), проверка манифеста Gateway. Чистая offline-установка зависимостей не подтверждена. |
| AC19 | PARTIAL | [Ревью](REVIEW.md) инженерного профиля, [манифест](integrity.json), [внешняя очистка](runtime/verification.json). Нет полного допуска и проверки production-маршрута. |

Итого 3 PASS, 15 PARTIAL, 1 BLOCKED. Manual UAT — NOT PERFORMED.
