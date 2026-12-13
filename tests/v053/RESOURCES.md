# Реестр синтетических стендов

Активный preview использует [два сохранённых конвейера](preview-readiness.json) и [собственный процесс](preview-reference.json). Только loopback. Профиль bridge удерживает PostgreSQL, [Greenplum](greenplum-reference.json) и [Vertica](vertica-reference.json). Для остановки завершить только указанный harness через SIGINT и дождаться очистки. Одновременно работает один владелец исполнения.

[StarRocks](starrocks-reference.json), [Oracle и SQL Server](resource-profiles.json) остановлены с сохранением данных. После запуска опубликованный порт проверяется заново. Для Oracle требуется повторная регистрация службы в TCPS listener. [Прежняя PostgreSQL](../v05/stand-reference.json), [ClickHouse и MinIO](../v051/stand-reference.json) и MySQL/MariaDB из tests/v052 сохранены. Временные файловые системы работающих прежних контейнеров не перезапускать. Синтетические объекты прежних тестов хранения могут сохраняться согласно их политике. Очистка прерванного preview v0.5.2 полностью не подтверждена. Групповое удаление не выполнялось.

Проверки v0.5.3 не обращались к защищённым 5432, dataflow_pgdata или TASK-004. Реестр не содержит паролей. Для Vertica отдельно зарегистрирована [замена management CA](vertica-management-security.json).
