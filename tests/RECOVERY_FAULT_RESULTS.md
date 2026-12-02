# Recovery и DNS: проверка production supervisor

Команда `.venv/bin/python -m pytest -q -s tests/unit/test_recovery_lifecycle_live.py`: **3 passed in 24,01 с**. Время монотонное, внутри одного процесса теста. PostgreSQL SSL peer синтетический и намеренно не отвечает; service DB и HTTP не участвуют.

| Случай | Фактическое наблюдение |
|---|---|
| Медленный cleanup | Тест намеренно задерживает `_abort_slot_impl`, оставляя реальными production supervisor, launcher, worker, IPC и TCP socket. PID: worker 98102, launcher 98101, anchor 98100. NOT READY 2,323 с, безопасная ошибка 4,951 с, recovery 2,629 с, peer EOF 2,306 с, подтверждённая очистка группы 4,952 с после admission. Проверены одна recovery task, отказ нового admission, shutdown ждёт recovery, закрытие IPC и отсутствие собственного worker. |
| Неуспешный recovery | Аналогичная инъекция без снятия задержки до истечения настоящего 10-секундного бюджета. PID: worker 98121, launcher 98120, anchor 98119. NOT READY 2,324 с, ошибка 4,950 с, отказ recovery через 10,003 с от регистрации, peer EOF 2,306 с. Отменённая задача не считается подтверждённой очисткой; при живом собственном anchor операторская процедура очистила только идентифицированную группу, завершение подтверждено через 12,327 с после admission. Повторно создан supervisor и допущен новый одноразовый worker. |
| DNS fault | Production launcher/worker запущены тестовым bootstrap, который добавляет test-only `sitecustomize` и блокирует вызов `socket.getaddrinfo` для отдельного имени. Получен sentinel фактического входа в resolver API, ответ через 2,005 с, worker 98154 собран, pending IPC очищен. Это контролируемая подмена Python resolver API, а не наблюдение системного DNS-сервера или HTTP. |

Пределы: искусственное удержание recovery не моделирует все неисправности ОС; абсолютной hard-real-time гарантии нет. Перезапуск из этого теста подтверждает READY и обработку синтетического сообщения новым worker, но не доказывает успешный реальный Connection Check. Отдельный [F01 E2E](EXTERNAL_RECOVERY_F01_RESULTS.md) проверяет реальный check после внешнего восстановления в другом, idle-anchor сценарии. Никаких значений credentials в отчёте нет.
