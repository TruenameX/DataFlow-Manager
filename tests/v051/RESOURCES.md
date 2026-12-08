# Реестр ресурсов v0.5.1

Все endpoints только loopback. Проверка идентичности/версий/процесса и Alembic head — [resource-audit.json](resource-audit.json). Защищённые PostgreSQL127.0.0.1:5432, volume dataflow_pgdata, TASK-004, прежние credentials не изменялись. Credentials/private keys/raw driver failures находятся только в ignored owner-only directories; здесь значений секретов нет.

| Ресурс | Идентичность | Endpoint / состояние |
|---|---|---|
| PG14.17 Homebrew | own run47a22ab7ce2c43aa99ae58bdb2bb5488; tests/v05/pg14-reference.json |127.0.0.1:63151; retained baseline fixture server |
| PG18.6 Debian | own run36ccbf2f60d24ff3b75f1811c5925fdc; tests/v05/stand-reference.json |127.0.0.1:49676; service head0007_dataset_metadata; retained |
| ClickHouse25.8.33.6 | run992e89eed11d4f1aaa33d56001b01046; container7e48a489d5e45164fe0b32ca350188e7dbe8a7605ea94e5974cf762b33f30d68 | HTTPS127.0.0.1:49891; own labels,2CPU/1536MiB/512PIDs/tmpfs512MiB |
| MinIO RELEASE.2025-09-07T16-13-09Z | official native macOS binary, commit07c3a429bfed433e49018cb0f78a52145d4bedeb | HTTPS127.0.0.1:49892; console49893; currentPID only from registry |
| Networks | dfm_v051_992e89eed11d4f1aaa33d56001b01046 and _loopback | Both own labels; loopback port publish |
| Synthetic bucket | dfm-synthetic, runs/ allowlist | Owned data directory under tests/v051/.private; retained object evidence and preview outputs |
| Preview | [preview-reference.json](preview-reference.json), created when running preview | Installed wheel API +6synthetic pipelines, dynamic loopbackURL |

ClickHouse image pinned digest sha256:0152dd511befe6a2c2ef53e930726179669b08116da78500b37c51c96ff5ee77. MinIO binary SHA2564759080aeef7385aaceaac1131c30aaeb99605921553967dc6d3ef4e16ac64f9 сверена с официальной checksum. Docker registry official image был недоступен для MinIO, поэтому использован официальный release binary, не сторонний mirror. TLS verification сохранена.

Общий public reference — [stand-reference.json](stand-reference.json), private registry path указан в нём. PID/port нельзя угадывать по старым строкам документа; перед lifecycle action требуется сверка purpose/runID/exactcontainerlabel или exactPIDcommand. Virtual-host test использует локальный controlled resolver storage.test/bucket.storage.test и реальный pinnedTLS; system hosts не менялись.

Harness creates UUID databases/roles/sources/pipelines/runs and tracks them explicitly. Законченные cross-platform/migration/crash fixtures очищены: [v051-cross-results](v051-cross-results.json), [v051-migration-results](v051-migration-results.json), [multipart-recovery-results](multipart-recovery-results.json). Нет blanket cleanup неизвестных service rows или buckets. Confirmed synthetic object artifacts сохранены; engine не удаляет объекты после публикации. Незавершённые multipart из fault/crash проверок отменены по собственным uploadID.

Во время активного preview его UUID fixtures намеренно retained; Ctrl+C останавливает только API/harness и удаляет зарегистрированные им service/PG fixtures. Сами base PG/CH/MinIO остаются для оценки владельца. Не запускать одновременно другие execution harness. Не удалять stable evidence и неизвестные ресурсы; массовые prune/drop/kill запрещены.
