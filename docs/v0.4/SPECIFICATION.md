Владелец разрешил release commit/tag v0.4.0 и push. Runtime-версия0.4.0; прежние owner-gate формулировки ниже — исторические условия до нового распоряжения.

# DataFlow Manager v0.4 — ETL Pipeline Designer

Статус: TECHNICALLY ACCEPTED,22/22ACPASS; OWNER UI REVIEW REQUIRED. Разрешено владельцем; baseline v0.3.0/8dc9ea3 локально принят и неизменяем. Без ETL/SQL execution, пользовательских records, outbound design connections, target writes, DDL, runtime infrastructure, push/publication или v0.4.0 tag до пользовательской оценки.

## PRD и архитектура

Pipeline — независимый от UI DAG. Строгий ограниченный JSON definition, типизированный AST, единый node registry и backend validation/type propagation. PostgreSQL Service/UoW хранит editable draft с optimistic revision и immutable versions. Невалидный незавершённый draft можно сохранить; готовой спецификацией он не считается. Validated version фиксирует deterministic logical plan, а layout хранится отдельно и в семантику плана не входит. Внешние подключения не нужны: binding читается из Metadata Repository.

Историческая воспроизводимость обеспечивается встроенной структурной спецификацией binding (без comments/default expressions/SQL definitions/credentials). Source/snapshot references сохраняются для provenance. Metadata/source deletion не блокируются и не меняют API v0.3; current binding validation обнаруживает stale/missing/changed и не выдаёт исторический VALID за текущий. Rebinding только явно, без автоматической замены.

## Definition Schema — совместный implementation contract

Graph: `{format_version:1,nodes:[{id,type,label,config}],edges:[{id,source,source_port,target,target_port}]}`. IDs — стабильные строки до80ASCIIсимволов, уникальные в pipeline; порты registry `in/out` либо `left/right/out`. Один edge на input, out может ветвиться. Source имеет0inputs, Target0outputs. Несколько источников/targets поддерживаются. Layout отдельно: `{nodes:{[nodeId]:{x,y,width?,height?}},viewport:{x,y,zoom},grid,snap_to_grid}`.

Binding (только server-canonical): `{source_id,source_revision,snapshot_id,object_index,schema,name,kind,columns:[{id,name,data_type,nullable,has_default,identity,generated}],unique_keys:[{name,columns,validated,deferrable}],has_checks,constraints_fingerprint?}`. Последнее поле — SHA256 структуры constraints/indexes, позволяющий выявлять изменения без сохранения выражений в pipeline. Column id `c<original ordinal>` внутри bound object; Source output id `<nodeId>:<columnId>`, computed IDs node-scoped. Join IDs содержат node/port и bounded hash внутреннего input ID; output schema сохраняет lineage input_id/input_port. Server берёт структуру из repository; импортированные binding excerpts не считаются доверенными и требуют явного mapping к metadata. Уже сохранённый excerpt может пережить retention. Исторический plan immutable; current validation возвращается отдельно.

Expr discriminated AST: attribute `{kind:'attribute',id,input?}` (`in` default, `left/right` for Join); literal `{kind:'literal',data_type,value}`; binary `{kind:'binary',op,left,right}`; unary `{kind:'unary',op,arg}`; call `{kind:'call',name,args}`; case `{kind:'case',cases:[{when,then}],else}`; cast `{kind:'cast',to,arg}`. Unknown functions/fields/raw SQL запрещены; никакого eval/exec. Missing expression допустим в draft как validation ERROR.

## Node Registry и Expression Specification

| Type | Inputs | Config |
|---|---|---|
| Source | none | binding,columns (column IDs) |
| Filter | in | condition AST |
| Select | in | fields [{attribute,name}] |
| Transform | in | fields [{id,name,expression,replace?}] |
| Cast | in | fields [{attribute,to,name?}] |
| Constant | in | fields [{id,name,data_type,value}] |
| Join | left,right | join_type inner/left/right/full,condition AST |
| Union | left,right | mode all/distinct,fields [{id,name,left,right}] |
| Aggregate | in | group_by IDs,aggregates [{id,name,function,attribute?}] |
| Sort | in | fields [{attribute,direction:asc/desc,nulls:first/last}] |
| Distinct | in | {} (вся строка) |
| Mapping | in | binding (target structure),fields [{target,expression}] |
| Target | in | binding,mode append/upsert (explicit),conflict_keys,update_columns |

Join output IDs квалифицируются Join node/left/right, отображаемые имена получают left/right prefix при неоднозначности. Union имеет explicit positional mapping с новыми стабильными IDs. Sort order сохраняется только пока последующие операции его гарантируют; после Join/Union/Aggregate/Distinct порядок неизвестен. Target принимает явно сопоставленный Mapping stream для той же target structure. Upsert требует совместимого validated nondeferrable PK/UNIQUE с non-null ключами, explicit conflict/update spec и runtime uniqueness checks; никаких DML scripts.

Type compatibility: guaranteed / risk / impossible, с длинами строк, numeric precision/scale, timezone, overflow/loss/nullability. Runtime-dependent проверки — отдельные WARNING/runtime checks; это не гарантия исполнения. Identity ALWAYS/generated columns не назначаются; defaults допускают пропуск. Минимальные функции COALESCE,NULLIF,UPPER,LOWER,TRIM,CONCAT,SUBSTRING,ROUND,ABS,LENGTH плюс ограниченные операции с датами; точные signature/type/null rules публикуются registry/expression API и JSON schema.

## Logical Plan Contract v1 для будущей v0.5

Детерминированные topological operations/dependencies,input/output schemas,typed AST/config,source IDs/binding structures,target intentions и runtime checks. Нет layout/credentials/DSN и physical execution promise. Только валидная immutable version даёт approved logical specification; historical plan не переписывается при refresh/retention. SQL Preview — read/copy SELECT fragments+bound parameters+explicit unsupported/logical operations; разные подключения никогда не объединяются в один SQL через FDW/dblink. Preview не исполняется.

## Service/API contract

`/api/v1/pipelines`: GET list,POST create; `/{id}` GET/PATCH(expected_revision,name,description,definition,layout),DELETE(expected revision); `/{id}/validate` POST, `/{id}/versions` GET/POST(expected_revision), `/{id}/versions/{version}` GET; restore/duplicate; version compare; import/export; `/{id}/versions/{version}/plan` и `/preview`. Shared endpoints `/pipelines/registry`, `/pipelines/bindings` POST(source_id,snapshot_id,object_index). Static routes до `/{id}`. Safe fixed error envelope. Metadata references собираются одним local UoW без network.

Import строго проверяет размер/структуру/AST/config complexity; source IDs/excerpts снимаются до явного rebinding. Registry/parser reject credential fields, DSN/Fernet/private-key patterns. Ошибки не echo untrusted payload. App model не получает источник passwords/tokens. Limits:2MiB definition/import,200nodes,400edges,AST depth16/128nodes per expression,4000expression nodes total; bounded localSQL. Optimistic revision409 для stale save/restore/version/delete.

## UX/UI и backlog

Прежние Console tokens/themes/scale90–150%/density сохраняются. Activity Bar «Потоки данных», Explorer/catalog, workspace tabs/dirty guard, canvas React Flow с palettes/ports/multiselect/drag/copy/paste/undo/redo/grid/snap/zoom/pan/minimap/fit/autolayout/contextmenus, resizable right Inspector. Structured configuration/expression builder и mapping table/selected visual links, без тысячи линий одновременно. Validation issues clickable node/port/attribute и safe Output; logical plan/SQL read-only views. JSON/plan/Markdown/SVG export и strict import/rebind UI. Preview на зарегистрированных isolated resources с metadata уже сохранёнными и отключёнными target DB.

P01 Domain/storage → P02 registry/expressions/types → P03 canvas → P04 mapping → P05 validation/planning/compiler → P06 management/version/import/export → P07 real storage/metadata/offline/browser/regression/build/independent review. Единственная матрица22AC — tests/v04/ACCEPTANCE.md; checkpoint PROJECT_HANDOFF/NEXT_CHAT_PROMPT после блоков. Tests/evidence v0.1–v0.3 не перезаписывать.
