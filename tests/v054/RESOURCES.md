# Реестр синтетических ресурсов v0.5.4

Все опубликованные порты привязаны к loopback. Ни один тест не направлен на 127.0.0.1:5432. Данные и credentials прежних стендов, dataflow_pgdata и TASK-004 не используются в качестве целей. Идентификаторы ниже относятся к запуску 13.12.2026, порты после перезапуска могут измениться.

| Назначение | Идентификация | Жизненный цикл |
|---|---|---|
| Служебный PG18.6, ETL и preview | dc168a8f387f, 62923, label dfm.v054, .secrets/pg-v054 | выделен для preview, отдельная база на сессию |
| SFTP | [4f8ed7ae8fb1](remote-sftp.json), 62802 | управляемый профиль OpenSSH, отдельный chroot |
| HDFS | [33d9012986af](remote-hdfs.json), 62988 | NameNode, DataNode, HTTPS gateway, общий namespace контейнера |
| Local | tests/v054/.private/<run>/files, alias demo | изолированные корни, привязка dev/ino |
| MinIO | [native TLS + STS](minio-results.json), новый порт, bucket dfm-v054 | временное дерево и процесс закрываются контекстом |
| Greenplum, Oracle, Vertica, StarRocks | [GP](gp-reference.json), [Oracle](oracle-reference.json), [Vertica](vertica-reference.json), [StarRocks](star-reference.json) | индивидуальные метки и тома, остановлены |
| ClickHouse, MySQL, MariaDB, SQL Server | [5–7](sql-storage-results.json), [4](mssql-storage-results.json) | временные контейнеры удалены |
| Остальные служебные PG | 74e74db474e6, d10e9d729883, 93942b16719d, b8fc69074a77, 6a3fdc13ae08 | остановлены после профильных ETL и миграции |
| Legacy integration | [93ff39e230334d1c9f06c45dae6be6a4](integration-results.json), 49890 | отдельный контейнер остановлен, журнал и том сохранены |
| Проверка остановки worker | [изолированный fault database](fault-results.json) | один намеренный IN_DOUBT без повторной записи |

Вспомогательные фабрики v053 переиспользованы с отдельными реестрами и метками. В ссылке StarRocks относительный registry разрешается внутри tests/v054/.private/sr. Для проверки принадлежности использовать фактический container ID и labels. Не останавливать по префиксу имени. Приватные реестры, ключи, содержимое файлов и необработанные логи исключены из Git. [Управление preview](../../docs/v0.5.4/RUNBOOK.md).
