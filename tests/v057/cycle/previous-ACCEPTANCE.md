# AC01–AC19 · v0.5.7

Сохраняются [утверждённые формулировки](../../docs/v0.5.7/PROPOSAL.md#матрица-приёмки). PARTIAL обозначает проверенную часть. BLOCKED означает отсутствие требуемого стенда или безопасного пути выполнения. Ни один критерий не принят целиком.

| AC | Статус | Доказательство и недостающая проверка |
|---|---|---|
| AC01 | PARTIAL | [test_local и test_no_default](test_spark.py), [интеграция](completion/integration.json). Нет полного live-сравнения Target старых Pipeline. |
| AC02 | PARTIAL | mTLS проверен также для передачи блоков, версия и SHA-256 синтетического архива контролируются. Нужны проверенные JAR и изоляция RPC. |
| AC03 | PARTIAL | test_unsupported, test_join, test_gateway_instructions. Детализация node ID на уровне компилятора. Не все типы и ранние ошибки проверены. |
| AC04 | PARTIAL | test_bridge[changed] отвергает изменение плана. Не проверена смена реального файла между Prepare и запуском Spark. |
| AC05 | PARTIAL | test_real_mtls и test_bridge[lost_ack] проверяют повторное намерение и поиск по ключу. Нет подтверждения единственного Spark Application. |
| AC06 | BLOCKED | Отсутствуют две отдельные машины, журнал исполнителей и допустимый ресурсный профиль. |
| AC07 | PARTIAL | test_filter_cast_count_local_reference, test_join, test_wire. Проверены локальный эталон и компиляция. Паритет Spark не установлен. |
| AC08 | BLOCKED | Нет ни одного сквозного Spark ETL и независимого чтения его Target. |
| AC09 | PARTIAL | test_writer_contract и test_bridge проверяют отказ Grant, повреждённый блок, подмену манифеста, запрет повторной доставки. Требуется независимое SQL-чтение. |
| AC10 | BLOCKED | Потеря ACK моделировалась в test_bridge. Нет реального сетевого разрыва после Spark Submit. |
| AC11 | PARTIAL | test_job_quota_and_restart и test_bridge[late_cancel] проверяют сроки и запрет доставки. Нет остановки работающего Driver. |
| AC12 | BLOCKED | Executor и Driver не запускались. |
| AC13 | PARTIAL | test_registry повторно открывает журнал и сверяет application_id. Нет совместного восстановления DFM и Gateway. |
| AC14 | BLOCKED | test_writer_contract[lost_commit] подтверждает IN_DOUBT на заменителе DB. Не подтверждена реальная reconciliation Spark → PostgreSQL. |
| AC15 | PARTIAL | test_shared_quota, test_index, test_receipts. Нет принудительной суммарной квоты JVM, копий, spill и shuffle на хостах. |
| AC16 | PARTIAL | [Settings 6/6](browser.json), [геометрия](geometry.txt), [тесты UI](frontend.txt). Нет Spark от Check до History. |
| AC17 | PARTIAL | [Python](regression.json), [Integration](completion/integration.json), [Frontend](frontend.txt) пройдены. Изменённый маршрут не подтверждён на live ETL. |
| AC18 | PARTIAL | [Wheel, Sdist и маршруты](build.json) проверены в подготовленном окружении. Чистая установка и JAR не проверены. |
| AC19 | PARTIAL | [Ревью](REVIEW.md) доступных контрактов APPROVE. [Манифест](integrity.json) проверен. Нет полного профиля и подтверждения очистки реального Spark. |

Итого 0 PASS, 14 PARTIAL, 5 BLOCKED. Manual UAT — NOT PERFORMED.
