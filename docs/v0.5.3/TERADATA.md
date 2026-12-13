# Teradata — Compatibility Profile v0.5.3

**Native database profile: NOT VERIFIED; connector unavailable for working connections.** Ни Connection Check к настоящей Teradata, ни metadata/read/Append/Upsert/bulk/ETL не получили native PASS. Реализован закрытый candidate adapter; driver presence, unit contracts и transport-negative proof не заменяют реальный сервер.

## Проверенный стек и граница сети

Реально загружен `teradatasql20.0.0.76` на macOS15.7.3/x86_64/Python3.12. [Официальная документация](https://github.com/Teradata/python-driver) описывает native Go library, TLS VERIFY-FULL, COP discovery, session redrive/reconnect, ANSI transactions и дополнительные FastLoad sessions. [Лицензия драйвера](https://github.com/Teradata/python-driver/blob/master/LICENSE) proprietary; приложение только ссылается на optional dependency, binary не копируется и не перепубликуется.

Candidate принимает только numeric loopback host, HTTPSport, database и literal TD2 username/password. CA берётся из действующего trusted profile; сертификат обязан соответствовать IP SAN. Собственный CONNECT broker проверяет exactauthority и соединяет только policy-resolved IP/port. HTTP/1.0 и1.1 CONNECT допустимы; redirects/другие endpoints/обычные proxyGET отклоняются. Native proxy bypass перекрыт, ambient proxies/COP/redrive/retry/startup SQL выключены; TLS1.2minimum/VERIFY-FULL сохранены. Credential-file magic в password запрещён.

Настоящая nativeGo библиотека испытана на synthetic TLS/HTTP peers: неверный CA и IP SAN дали ноль application bytes; trusted WebSocket HTTP307 не привёл к соединению с другим endpoint. Каждый случай использовал mandatory broker; фактический TLS1.3. [Transport evidence](../../tests/v053/teradata-transport-results.json). Это не доказательство всех серверных redirect/failover paths — они требуют genuine stand.

## Candidate metadata, types и исполнение

Database→Table/View→Fields без фиктивной SQL schema. Bounded queries к DBC.TablesVX/ColumnsVX/IndicesVX, direct-user/public rights, partitioning catalog и SHOW TABLE/VIEW. RequestText хранится как lastDDL, не выдаётся за полное CREATE. Visibility ограничена; role-derived/implicit rights и неиспытанные FK сведения остаются unknown. Primary Index — распределение, а не Primary Key; только native IndexTypeK помечается PK. SET/MULTISET берётся из authoritative SHOW; неизвестная модель не становится writable.

Native mapper сохраняет integer width, precision/scale, length, nullable, charset, temporal timezone и binary. NUMBER без определённых precision/scale не превращается во float. INTERVAL/PERIOD/ARRAY/UDT/XML отмечены unsupported; JSON/LOB metadata описывается шире исполнения. Local runtime не получает скрытый string fallback. Candidate read ограничен128полями,10000rows/batch,1MiB/cell и8MiB/batch; fetch по1строке и native row-width admission предшествуют accumulation. Непроверенные LOB/JSON execution отклоняются.

Write candidate: только явно разрешённый MULTISET Target, ANSI/autocommitFalse, bounded parameter batches. Неиспытанный FastLoad отключён: дополнительные сессии и error tables требуют отдельного контракта. Upsert candidate использует transaction-held table WRITE lock и UPDATE/INSERT с nonnullable validated unique numeric/date keys; duplicate input отвергается. Реальная семантика lock/affected rows/concurrency пока NOT VERIFIED. Commit failure→unknown_write_result; cancellation не означает rollback; rollback подтверждается отдельно. Никаких DDL/TRUNCATE/DROP/автоматических retry в adapter.

## Доступность настоящего стенда

[Официальный Vantage Express download](https://downloads.teradata.com/download/database/teradata-express/vmware) предлагает x86_64 VM20.00.31.88 (13.11.2026), но требует login. [Официальный quickstart](https://github.com/Teradata/quickstarts/blob/main/modules/ROOT/pages/getting.started.vbox.adoc) требует регистрацию и VM runtime. В проверенном Docker inventory Teradata отсутствует; CLI VirtualBox/Fusion/QEMU не найден. Free hosted ClearScape требует отдельного account и внешнего endpoint, который не входит в trusted loopback policy. Не создавались аккаунты, не обходился login, не приобретались лицензии/облачные ресурсы и не использовались корпоративные БД или неподтверждённые mirrors.

Для снятия blocker нужен законно полученный isolated distribution и подготовка настоящего TLS-enabled synthetic stand. До него AC07–AC10, соответствующие части AC19/AC26/AC37 и native performance остаются NOT VERIFIED. [Availability evidence](../../tests/v053/teradata-availability.json). Контракты и wire tests дополняют это состояние, а не маскируют отсутствие сервера.
