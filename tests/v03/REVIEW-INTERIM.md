# Независимый промежуточный review v0.3

03.12.2026 · ветка develop/v0.3. Область: docs/v0.3/SPECIFICATION.md, metadata collector/worker/runner/repository/service/API/domain, migration0003, main integration; дополнительно frontend metadata workspace/inspector/comparison/export. Reviewer не реализовывал production-изменения и не запускал PostgreSQL, Docker или browser E2E.

**Вердикт промежуточного снимка: REQUEST CHANGES. Приёмка v0.3 не объявляется.** Real integration, M07 visual/regression/build и owner UI gate ещё не завершены. Строки ниже относятся к прочитанной реализации; основной агент исправляет её параллельно.

## Конкретные замечания

| ID | Приоритет | Место | Дефект, воспроизведение и требуемое поведение | Состояние при последней проверке |
|---|---|---|---|---|
| V03-R01 | MAJOR | frontend/src/features/metadata/Workspace.tsx, вычисление stale; metadata/repository.py summary | Изначально source_revision сериализовался datetime.isoformat() с +00:00, а SourceRead.updated_at — canonical six-digit Z. Сравнение строк помечало любой новый снимок stale. | FIXED разработчиком во время review: canonical UTC six-digit Z. Reviewer напрямую сверил summary с SourceRead: revision_equals_source_api=True, stale=False. |
| V03-R02 | MAJOR | src/dataflow_manager/metadata/service.py:94–102 | Первое cancel во время publication перехватывается, но затем выполняется незащищённый await publish. Второе cancel отменяет awaiter run_in_threadpool; физический DB commit продолжает работу, а job становится cancelled. Pure fake blocking publish воспроизвёл job_status=cancelled и publish_side_effect_completed=True. Нужен устойчивый к повторным cancel finalization fence: после начала публикации наблюдать её истинный final outcome, а не утверждать cancelled. | OPEN |
| V03-R03 | MAJOR | src/dataflow_manager/metadata/runner.py:76–96 | Аналогичный cancellation gap в cleanup: после shield(cleanup_task) выполняется незащищённый await cleanup_task. Третий cancel прерывает child.wait; finally освобождает admission независимо от reap. Fake child воспроизвёл active_slot_released=True, child_reaped=False, cleanup_wait_cancelled=True. Slot нельзя освобождать до реального reap; повторная отмена не должна отменять cleanup owner. | OPEN |
| V03-R04 | MEDIUM | src/dataflow_manager/metadata/catalog.py:144–158 | MAX_ROWS учитывает objects/columns/constraints/indexes/sequences, но не TYPES. Collector принял fixture с20001 object/detail rows при MAX_ROWS=20000 (плюс schema row); 8MiB limit не сработал, поскольку payload мал. Общий row budget должен включать возвращаемые type rows; schema/enum budget также следует определить явно в той же принятой границе. | OPEN |
| V03-R05 | MEDIUM | src/dataflow_manager/metadata/catalog.py:16 | SQL `nspname NOT LIKE 'pg_%'` воспринимает underscore как wildcard. Легальные пользовательские схемы pgdata/pgx исключаются вместе с настоящими pg_ system schemas. Нужен буквальный prefix pg_ либо escaped underscore. | OPEN |
| V03-R06 | MEDIUM | src/dataflow_manager/metadata/repository.py, objects search predicate | Поиск выполняет strpos по JSONB::text, а не по исходным значениям. Имя A"B или имя с backslash экранируется в JSON serialization, поэтому исходный quoted identifier не находится. Нужен поиск по извлечённым scalar values/полям без интерполяции SQL identifiers. | OPEN |
| V03-R07 | MEDIUM | frontend/src/features/metadata/Inspector.tsx:36–58 | FK navigation делает substring search по всему JSON и читает только первую страницу200. Для распространённого target name (например id) другие объекты могут совпасть по attributes/comments, и существующий exact target за200-й позицией ошибочно объявляется outside scope. Нужен exact schema/name lookup или исчерпывающая pagination до exact match. | OPEN |
| V03-R08 | MEDIUM | frontend/src/features/metadata/Comparison.tsx:35–61 и selectors | Во время async compare селекторы остаются активными. Пользователь меняет сторону — setResult(undefined), но старый response затем setResult(data) и рисуется уже под новыми selector values. Нужна фиксация/проверка request selection либо блокировка селекторов до завершения. | OPEN |

## Фактически выполнено

- `uv --cache-dir .uv-cache run pytest tests/v03/test_domain.py tests/v03/test_engine.py -q`: **22 passed**, 0.12s. Это имеющиеся изолированные tests, не integration evidence.
- Pure in-process reproducer с fake publication thread и двумя task.cancel: job cancelled при завершившемся side effect публикации (V03-R02). Никакого SQL/БД.
- Pure in-process reproducer с fake subprocess/streams и тремя task.cancel: admission освобождён до reap (V03-R03). Никакого дочернего OS process.
- Fake catalog cursor: принят20001 object/detail row при limit20000 (V03-R04).
- После фикса R01 summary сравнен с реальным SourceRead serializer на одном aware timestamp: canonical representations совпали, stale=False.

## Security и архитектура: что проверено чтением

Fixed pg_catalog queries используют bound schema arrays/OIDs, без пользовательского SQL или identifier interpolation; transaction задан REPEATABLE READ READ ONLY, search_path pg_catalog, statement/lock limits. Worker получает credential material через stdin и очищенное окружение, повторно использует destination/TLS validation, pinned hostaddr/verify-full/SCRAM. Connection Check код SQL-сбора не использует. Source UoW закрывается до внешней сети; publish повторно блокирует source row и проверяет revision; retention count выполняется под тем же row lock. Migration запрещает UPDATE snapshot trigger и задаёт source FK CASCADE. Эти свойства чтения не заменяют реальный PG14/18/permission/network/cleanup тест.

Comparison при отсутствии visibility/scope proof возвращает unknown, не объявляет удаление. Export opt-in по умолчанию false; recursive projection исключает comment/default/definition/partition_key/enum_labels, CSV защищает стандартные formula prefixes, Markdown экранирует HTML, frontend использует React text rendering. Обнаруженных прямых SQL/XSS/credential-storage утечек в просмотренном коде нет; это не финальный security approval.

## Что проверить в M07 без расширения scope

Повторные cancel на всех фазах, spawn failure и cleanup; фактическое соблюдение60s/cleanup2s (runner cleanup сейчас вне timeout); реальная READ ONLY session и отсутствие user-row SELECT; PG14/18 catalogs/privileges; runtime grants на новую таблицу после isolated migration; immutable update rejection, PATCH/DELETE race и retention20; quoted/Unicode identifiers, FK target после200-й строки; stale comparison response; sensitive export opt-in и CSV payloads; оба theme/scale с настоящими snapshots. Это проверка заявленных свойств v0.3, не новые продуктовые критерии.
