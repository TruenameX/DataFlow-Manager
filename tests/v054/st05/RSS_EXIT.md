# ST05 · дефект гонки при выходе

До исправления, исходный срез fa11ceb01bc8. В первом потоке 7 подготовка завершилась FAILED cleanup_failed без Target. В миграции legacy MinIO выполнен SUCCEEDED с cleanup_failed при подтверждённой очистке. Прямой причинной связи с обоими запусками не установлено. На новых данных повтор 7 прошёл. В отдельном опыте macOS 4 из 30 дочерних процессов при завершении вернули ps rc 0 и RSS 0 до появления returncode. Runner интерпретирует worker_failed наблюдателя как cleanup_failed.

Детерминированное воспроизведение до изменения

```
.venv/bin/python -IB -m pytest -q -p no:cacheprovider --tb=no tests/v054/st05/test_rss_exit.py
FFFF..                                                                   [100%]
=========================== short test summary info ============================
FAILED tests/v054/st05/test_rss_exit.py::test_exit_notification_race[0-0- 0\n]
FAILED tests/v054/st05/test_rss_exit.py::test_exit_notification_race[0-1-] - ...
FAILED tests/v054/st05/test_rss_exit.py::test_exit_notification_race[-9-0- 0\n]
FAILED tests/v054/st05/test_rss_exit.py::test_exit_notification_race[-9-1-]
4 failed, 2 passed in 0.10s
```

Исправление находится в security/resource_limits.py. Для пары rc=0 с RSS 0 либо rc=1 с пустым stdout и без диагностики проверяется returncode, установленный существующим asyncio watcher, не позднее следующего интервала наблюдения внутри прежнего тайм-аута. Сохраняется отказ для процесса без подтверждённого завершения. При других ошибках контроль остаётся fail-closed. Проверка не вызывает wait4. Шесть детерминированных случаев PASS на итоговом срезе. Неизвестный SIGKILL остаётся worker_failed.

[Первичный опыт](TA06_DIAGNOSTICS_INITIAL.json) и [повтор](TA06_DIAGNOSTICS_FINAL.json). После изменения 0 ошибочных отказов из 30 процессов, 24 READY из 24 запусков runner. Это подтверждает проверенные случаи, не гарантирует отсутствие всех возможных гонок. Ожидание может добавить до 250 мс при неопределённом результате ps.
