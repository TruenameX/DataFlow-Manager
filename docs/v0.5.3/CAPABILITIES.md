# Capability Matrix — 11 коннекторов

В ограниченный релиз входят **10 проверенных коннекторов**. Одиннадцатый descriptor сохраняется для разработки. [TERADATA-LIVE-ACCEPTANCE](../BACKLOG.md#teradata-live-acceptance) охватывает все отложенные проверки.

Нормативный resolver — `Descriptor.capability(Capability,Operation)`, не эта обзорная таблица. Машиночитаемые contextual decisions и причины: tests/v053/capability-matrix.json; воспроизведение: `uv run --all-extras python tests/v053/capability_matrix.py`. Backend повторно проверяет actual native version/object/storage/keys/grants непосредственно перед операцией. Driver availability отдельно от подтверждённого профиля.

| Коннектор | Read / Preview | Append / bulk | Upsert | Commit / publication |
|---|---|---|---|---|
| PostgreSQL14/18 | batch; native plan | COPY | validated key | per-Target transaction/rollback |
| ClickHouse25.8.33.6 | batch; quoted projection | verified MergeTree batches | нет | batch ACK, partial/unknown, без retry/rollback |
| S3/MinIO | Parquet/CSV/JSONL | новые objects/prefixes, conditional create/multipart | нет | object/manifest publication, не глобальная транзакция |
| Oracle23.26 | native batch/projection | parameter batches | native verified profile | per-Target transaction |
| SQLServer16.0.4335.5 | native batch/projection | parameter batches | locked transactional profile | per-Target transaction |
| MySQL8.4.13 | native batch/projection | InnoDB batches | однозначный integral key | InnoDB transaction |
| MariaDB11.4.14 | отдельный native batch/projection | InnoDB batches | отдельный verified profile | InnoDB transaction |
| Greenplum7.1.0 | batch; proven AST pushdown | COPY heap/AO/partitioned | heap + validated key/distribution | coordinator transaction |
| Teradata | **NOT VERIFIED** | запрещено | запрещено | создание, проверка, grants и ETL заблокированы |
| Vertica25.4.0-0 | batch; quoted projection | COPY NO COMMIT | bounded MERGE | native transaction; no hidden COPY commit |
| StarRocks4.0.18-bebaa45 | batch; quoted projection | DUP_KEYS Stream Load | PRIMARY_KEYS full-row int≤64 key | per-load publication, no rollback |

`bulk_read=false`: native external extract не заявлен; bounded batch reader не переименован в bulk. `bulk_write` — PG/GP/Vertica COPY Append либо StarRocks разрешённый Stream Load; Upsert GP/Vertica использует parameter batches, не COPY. Teradata capabilities fail-closed независимо от установленного драйвера.

Новые distribution_metadata/partition_metadata/storage_model_metadata доступны только применимым native table objects и сохраняют unknown/estimates. `transaction_support`, `query_cancellation`, `publication_confirmation`, `asynchronous_load`, `load_status` не получают случайный True из исторического PostgreSQL catch-all. Read-only и неподтверждённый Target не получают write capabilities.

Pushdown: Greenplum7 exact scalar/C-collation proof разрешает Filter/Select/Cast/Join/Aggregate/Sort/Distinct/Union; неподдерживаемые функции/casts/AVG и неоднозначные профили уходят в прежний local runtime или reject. Остальные новые адаптеры не получают приблизительный SQL pushdown. Полный PostgreSQL профиль сохраняется. Локальная обработка не требует Spark и не обещает распределённый runtime.
