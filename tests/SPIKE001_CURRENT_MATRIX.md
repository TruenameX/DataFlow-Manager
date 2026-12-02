# SPIKE-001 — матрица действующей редакции B03/B09

Пределы: пользовательская проверка 5 с; при неподтверждённом cleanup зарегистрированный recovery не более 10 с, NOT READY, при неуспехе внешнее восстановление. Значение 10 с — норматив, а не доказанный результат. Операционная ОС не даёт hard real-time гарантий. Process-level тесты не приравниваются к HTTP с реальной служебной БД.

| Сценарий | Свидетельство | Итог |
|---|---|---|
| Startup cancellation, повторная отмена, launcher/worker failure, replenishment, IPC EOF, anchor loss, поздний success | `tests/unit/test_ready_supervisor.py`, production процессы и unit fault injection; адресный supervisor/lifespan 34 passed | PASS в пределах отдельных тестов |
| TLS hang | production worker и локальный TLS-stall peer, EOF/reap в адресном тесте | PASS process-level |
| TCP hang | `tests/unit/test_ready_supervisor_network_hangs.py`: production worker, saturation positive control и принадлежащий PID в SYN_SENT, worker исчез; 2,007 с | PASS process-level; полный HTTP и IPC отдельно не наблюдались |
| SCRAM authentication hang | тот же файл: TLS peer получил SCRAM initial response, наблюдал EOF, worker завершён; 2,005 с | PASS process-level; полный HTTP отдельно не наблюдался |
| DNS hang | `tests/unit/test_recovery_lifecycle_live.py`: production worker, тестовая подмена `getaddrinfo`, sentinel входа, worker reaped и IPC pending очищен, ответ 2,005 с | PASS с instrumented resolver; системный DNS и HTTP не проверены |
| Успешный HTTP check и штатное закрытие | PG18→PG14 TLS E2E, первый check 0,067 с | PASS ограниченного E2E |
| Пять одновременных запросов и shutdown активных | `tests/check_api_cancel_live.py`: 4 допущены, пятый 503, EOF/reap; fake service DB | PASS ограниченной HTTP fixture |
| Медленный cleanup и recovery | [реальные процессы и fault injection](RECOVERY_FAULT_RESULTS.md): NOT READY 2,323 с, ответ 4,951 с, recovery 2,629 с, EOF 2,306 с, cleanup 4,952 с | PASS на проверенном профиле |
| Исчерпание recovery budget | та же fixture: NOT READY 2,324 с, ответ 4,950 с, recovery 10,003 с, EOF 2,306 с, внешний cleanup 12,327 с от допуска | PASS с ограничением: worker был собран до истечения recovery; 3 мс сверх таймера — наблюдение ОС без hard real-time гарантии |
| Внешнее recovery после потери ownership | [F01](EXTERNAL_RECOVERY_F01_RESULTS.md): idle anchor, 503 за 0,029 с, cleanup 0,259 с, перезапуск и успешный реальный PG18→PG14 check | PASS проверенного сценария |
| Shutdown во время recovery | `test_shutdown_waits_for_registered_recovery` и [реальная fixture](RECOVERY_FAULT_RESULTS.md): контролируемая задержка, production процессы и shutdown ожидает recovery | PASS проверенного сценария |

Независимый reviewer рекомендовал PASS в пределах проверенного macOS/Python/libpq профиля; контролируемая DNS injection не является наблюдением конкретного системного DNS. Предыдущие испытания не переоцениваются по новой редакции контракта.
