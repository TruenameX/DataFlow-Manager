# AC01–AC19 · v0.5.7

Сохраняются [утверждённые формулировки](../../docs/v0.5.7/PROPOSAL.md#матрица-приёмки). PARTIAL обозначает проверенную часть. BLOCKED означает отсутствие требуемого стенда или безопасного пути выполнения. Ни один критерий не принят целиком.

| AC | Статус | Доказательство и недостающая проверка |
|---|---|---|
| AC01 | PARTIAL | [test_local и test_no_default](test_spark.py), [интеграция](integration-results.json). Нет полного live-сравнения Target старых Pipeline. |
| AC02 | PARTIAL | test_real_mtls с временным CA, TLS 1.3, несовместимым протоколом и недоверенным CA. Не проверены все сетевые отказы и кластер. |
| AC03 | PARTIAL | test_unsupported, test_join, test_gateway_instructions. Детализация node ID на уровне компилятора. Не все типы и ранние ошибки проверены. |
| AC04 | PARTIAL | test_plan проверяет изменение fingerprint. Нет повторной сверки удалённого запуска после Prepare. |
| AC05 | PARTIAL | test_registry проверяет коллизии TTL, digest и ревизии в SQLite. Нет Submit и потерянного ACK реального приложения. |
| AC06 | BLOCKED | Отсутствуют две отдельные машины, журнал исполнителей и допустимый ресурсный профиль. |
| AC07 | PARTIAL | test_filter_cast_count_local_reference, test_join, test_wire. Проверены локальный эталон и компиляция. Паритет Spark не установлен. |
| AC08 | BLOCKED | Нет ни одного сквозного Spark ETL и независимого чтения его Target. |
| AC09 | PARTIAL | test_wire и test_index отвергают повреждённые данные. [Локальная регрессия](regression.json) не доказывает проверку Grant удалённого запуска. |
| AC10 | BLOCKED | Нет работающего приложения для разрыва связи. test_preview_does_not_submit подтверждает запрет локального fallback только в API. |
| AC11 | PARTIAL | test_real_mtls отменяет REGISTERED, test_registry проверяет промежуточный CANCEL_REQUESTED. Нет отмены активного shuffle и фактического timeout Spark. |
| AC12 | BLOCKED | Executor и Driver не запускались. |
| AC13 | PARTIAL | test_registry повторно открывает журнал и сверяет application_id. Нет совместного восстановления DFM и Gateway. |
| AC14 | BLOCKED | Не проводилась потеря подтверждения реального commit Spark-маршрута. Исторический локальный механизм сохранён. |
| AC15 | PARTIAL | test_local, test_wire и test_index. Нет принудительной суммарной квоты внешнего контура. |
| AC16 | PARTIAL | [Settings 6/6](browser.json), [геометрия](geometry.txt), [тесты UI](frontend.txt). Нет Spark от Check до History. |
| AC17 | PARTIAL | [Python](regression.json), [Integration](integration-results.json), [Frontend](frontend.txt) пройдены. Изменённый маршрут не подтверждён на live ETL. |
| AC18 | PARTIAL | [Wheel, Sdist и маршруты](build.json) проверены в подготовленном окружении. Чистая установка и JAR не проверены. |
| AC19 | PARTIAL | [Ревью](REVIEW.md) CHANGES REQUESTED, [целостность](integrity.json) и очистка локального стенда подтверждены. |

Итого 0 PASS, 14 PARTIAL, 5 BLOCKED. Manual UAT — NOT PERFORMED.
