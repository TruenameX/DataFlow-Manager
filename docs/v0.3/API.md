# Metadata API v1 — фактический контракт v0.3

Все старые endpoints/DTO сохранены. Fixed error envelope `{error:{code,message,fields?}}`, Host/Origin/Fetch Metadata guard и JSON-only mutation bodies действуют также здесь. UUID — canonical UUID4, индексы объектов0..4999. Ни один read endpoint не подключается к источнику.

| Method | Path после /api/v1 | Назначение |
|---|---|---|
| POST | /sources/{id}/metadata/schemas | Явное получение списка схем;202 Job |
| POST | /sources/{id}/metadata/collections | `{schemas:[original_name,...]}`;202 Job |
| GET / DELETE | /metadata/jobs/{id} | Состояние / cancel с конечным outcome |
| GET | /sources/{id}/metadata/current | SnapshotSummary или null |
| GET | /sources/{id}/metadata/snapshots | Последние до20 SnapshotSummary |
| GET / DELETE | /metadata/snapshots/{id} | Summary / удаление снимка |
| GET | /metadata/snapshots/{id}/objects | offset0..5000,limit1..200(default100),schema,kind,name(exact),search(max200) |
| GET | /metadata/snapshots/{id}/objects/{index} | CatalogObject из сохранённого массива |
| GET | /metadata/snapshots/{id}/objects/{index}/ddl | `{text,provenance:generated_incomplete,sensitive:true}` |
| GET | /metadata/search | search1..200, optional source/kind/offset;100 hits, current snapshot каждого источника |
| POST | /metadata/compare | left/right snapshot UUID, optional paired left_object/right_object,offset/limit |
| POST | /metadata/snapshots/{id}/export | format json/csv/markdown, include_sensitive false, optional object index |

Job: id,source_id,operation schemas/collect,status running/succeeded/failed/cancelled,started_at Unix seconds, optional finished_at/result/error. Result discovery — server_version и schemas{name,accessible}; result collect — SnapshotSummary. Error только закрытый безопасный код (policy/DNS/TLS/auth/timeout/unknown/privilege/scope/version/result_limit/config_conflict/retention/internal/cleanup и т.п.), без driver messages и credentials. Нет автоматического retry. Job не является долговременной серверной историей.

SnapshotSummary: id,source_id,source_revision (canonical six-fraction UTC Z),collected_at,format_version1,server_version integer,scope original names,completeness visible_only,stale. Current вычисляется по последнему атомарно опубликованному collected_at/id, scope никогда не объединяется. Source revision — updated_at всех полей конфигурации, включая rename/password; no-op PATCH её не меняет.

ObjectRow: stable within-snapshot id(integer array ordinal),schema,name,kind. CatalogObject: schema/name/kind,comment/definition/partition_key если доступны; ordered columns{ordinal,name,data_type,nullable,identity,generated,default,comment}; ordered constraints{type,name,column_names,referenced_schema/table/column_names,definition,validated,deferrable,deferred}; indexes{...definition,unique,primary,valid,attribute_numbers}; sequence parameters (без last_value), доступные category/base_type/not_null/default/enum_labels для пользовательских типов. Технические OID удаляются; original case/Unicode/quotes сохраняются. columns_complete отражает completeness атрибутов. Доступность полей зависит от kind и прав; отсутствие не выдаётся за полное определение.

Snapshot payload хранится только во внутреннем repository. Его JSON export содержит format/server/scope/completeness/schemas/objects/limitations и per-schema/kind absence_proof. Это доказательство строится по полному catalog coverage и совпадению количества с собранными объектами; не доказывает неизменность прав в будущем. Неизвестная область/видимость/неполные атрибуты дают unknown, а не removed. Comparison snapshots одного источника; выбранные objects могут быть из разных. Результат ограничен страницами, включает total/counts и changed_fields, без SQL synchronization scripts.

Сетевые ошибки создания/публикации не заменяют current. HTTP404 — source/snapshot/job not found,409 — active/admission/config revision/retention conflict,422 — безопасная validation,503 — локальная конфигурация/служебная БД недоступна. Collection-level failure отражается в завершённом Job, без ложного успешного снимка.
