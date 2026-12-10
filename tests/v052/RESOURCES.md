# Собственные ресурсы v0.5.2

Все внешние порты привязаны к127.0.0.1. Credential/private key values не входят в этот документ; private registry по reference хранится в ignored owner-only directory. Проверка актуальных PID/identity/ports/head — [resource-audit.json](resource-audit.json), живой preview — [preview-reference.json](preview-reference.json). Строка старого URL не доказывает работающий процесс.

| Ресурс | Идентичность / reference | Подтверждённый endpoint |
|---|---|---|
| PG14.17 | run47a22ab7ce2c43aa99ae58bdb2bb5488, tests/v05/pg14-reference.json |63151, Homebrew, retained |
| PG18.6 | run36ccbf2f60d24ff3b75f1811c5925fdc, tests/v05/stand-reference.json |49676, Docker, servicehead0008 |
| ClickHouse25.8.33.6 | run992e89eed11d4f1aaa33d56001b01046, tests/v051/stand-reference.json |49891 HTTPS, retained; tmpfsdata |
| MinIO2025-09-07 | тот же registeredv051run, currentPID только изprivate registry |49892 HTTPS; console49893, ownnativebinary/data |
| OracleFree23.26 | run9ac5887241804ae2b15bd54f82c87553, [reference](oracle-reference.json) |64584 TCPS, FREEPDB1, 3GiB/2CPU |
| SQLServer2022Developer16.0.4335.5 | run8488872fb3ff4ee6828dd64a0376ca72, [reference](mssql-reference.json) |65171 TLS, 3GiB/2CPU |
| MySQL8.4.13 | run5d86a733b7c549b9bf70c625999ecbdf, [reference](mysql-stand-reference.json) |64133 TLS, InnoDB, 1GiB/1CPU, tmpfs |
| MariaDB11.4.14 | тотжеrun, отдельныйcontainer/descriptor/nativeprofile |64136 TLS, InnoDB, 1GiB/1CPU, tmpfs |
| Oraclelite superseded | exactstoppedID/digest в oracle-reference.json | retained stopped, TCPS tests к нему не относятся |
| Preview | ownAPI/harness, selectedprofile, exactUUID/nativeobjects registry | dynamicloopbackURL, текущий reference |

Официальные amd64 image digests закреплены в reference files. Oracle иSQLServer data в собственных контейнерах; Docker Desktop/systemsecurity не изменялись. Серверные images/данные не входят в wheel/sdist. MinIO — официальныйnativebinarySHA изacceptedv051, не перепакованный стороннийimage. MySQL/MariaDB/ClickHouse нельзя бездумноrestart: tmpfs. Helper `--profile` выбираетfixtures, не автоматическийstop/restart. Для ограниченной памяти допускается запуск соответствующих серверов владельцем по registryidentity; текущее распределение memory — audit.

## Lifecycle и cleanup

Завершённые v052cross/Upsert/migration/Browser harness удаляют только свои зарегистрированные UUID Source/Target DB/roles/service rows и явно созданные native tables. Nativeedge/admission/metadataextras используют exactnames и сохраняют cleanupresults. Опубликованные synthetic S3 flowoutputs retained как результат; cleanup незавершённых загрузок прежнегоS3контракта, не удаление пользовательскогоprefix/bucket. PreviewCHreference table и один exactParquetkey journaled и удаляются только при остановке этогоpreview; source/snapshots encrypted текущимключом.

Базовые нативные fixturetables (и некоторые ранние MSSQLattempttables) сохранены в ownstand; blanket deletion не выполнялась. Read-only аудит также обнаружил семь прежних синтетических PG UUID DB из ledger tests/v05/preview-results.json и tests/v051/v051-cross-results.json (2наPG14,5наPG18). Это исторические retainedfixtures, не новыйv052cleanup и не пользовательские данные. Они не удалялись и не пересоздавались; нельзя заявлять ноль всехfixtureDB. Новые завершённые v052ledgers фиксируют собственные fixtures как removed. Во время текущегоpreview его новыеUUIDfixtures намеренноживы, поэтому totalcounts увеличиваются.

Исторические PG/CH/MinIO certs истекли: обновлены только identity-attested собственные standcerts. PGpasswords/portsunchanged; CHhotreload безrestart; MinIOточныйPID перезапущен с теми же credentials/data/ports,95существующихobjectfileSHAunchanged. [PG](pg-tls-results.json), [legacyTLS](legacy-tls-refresh-results.json). Protected127.0.0.1:5432, volume dataflow_pgdata, TASK004, существующие credentials и acceptedreleaseevidence не изменялись.

Для завершения живогоpreview — Ctrl+C только его harness, дождаться exactcleanup. Для любого удаления/остановки сверять privatepurpose/runid/containerlabel илиexactPIDcommand, не делатьmassprune/drop/kill и не угадыватьPID по старомудокументу. ДействующиеstableGit tags сохранены; ниpush/publication/destructiveGit ниfinalv052tag не выполнялись.
