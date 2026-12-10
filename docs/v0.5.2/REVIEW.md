# Независимый review v0.5.2

Дата: 10.12.2026. Verdict: **APPROVE для проверенного code/security scope**. Открытых подтверждённых P1/P2 в этом scope нет. Это не итоговая приёмка всех 35 AC, не owner UI acceptance и не разрешение release/tag/push.

## Scope и метод

Read-only review реализации относительно baseline v0.5.1/1f35a6f: SDK/configuration/registry/network/metadata, Oracle/SQL Server/MySQL/MariaDB adapters и type mappers, relational runtime, pipeline bindings/compiler/planner, transaction effects и controller resolution. Финальный follow-up включает native mapping conversion gate, optional TransactionalDataWriter Protocol, MySQL TLS downgrade guard, R08 Manager/BindingPicker/Inspector и их async lifecycle. Производственный код reviewer не менял. Добавлены только независимые tests/v052/test_independent_review.py и этот отчёт.

Проверены default-deny/write grant и commit fence, unknown commit без утверждения rollback, SQL quoting/binding, pinned endpoints, запрет TDS routing, scoped TLS/CA/SAN, cancellation wire lock, ограничения до native fetch и catalog/LOB budgets. Frontend просмотрен на явные операции, offline-only browsing/binding/compare, отсутствие credentials в query cache/export и защиту от устаревших async результатов. Designer remount Inspector по node id проверен по коду.

Review не запускал внешние БД, Docker, миграции или ETL и не изменял protected resources. Отчёты root/native agents не представлены как собственные live испытания reviewer. Browser screenshots и окончательная визуальная оценка не входят в этот verdict.

## Найденные и закрытые дефекты

- P2: MySQL/MariaDB BIT принимал bytes короче native fixed width. Исправлен exact-width guard; отрицательные и положительные independent cases проходят.
- P2: MySQL DEFAULT_GENERATED ошибочно считался generated column. Классификация исправлена; independent catalog regression проходит.
- Oracle BINARY_FLOAT теперь проверяет finite/exact representability до driver; independent guard cases проходят.
- P2: SQL Server wide fixed rows могли материализовать чрезмерный Decimal batch. Адаптивный prefetch budget исправлен; independent 128-column regression проходит.
- Замечание SQL Server catalog budget закрыто: definitions ограничены SQL-side 65536 bytes, explicit *_limited сохраняются, наличие default/computed не теряется; _rows fetches по одному и проверяет cumulative 4 MiB до добавления результата.

Повторно проверены ранее исправленные controller effects resolution, native parameters в metadata comparison и materialized view identity. Конкретных новых дефектов финального follow-up не найдено. Mapping gate запрещает UNSUPPORTED/LOSSY для прямого attribute mapping; это сужение профиля требует актуальных engine evidence на финальном коде, прежние live результаты автоматически не переносятся.

## Фактически выполненная проверка

- Independent test file: 16 cases; в составе адресных успешных наборов.
- После resource fixes: independent + MSSQL + Oracle contracts — **51 PASS**, затем с SDK — **142 PASS**.
- Финальный follow-up: `.venv/bin/python -m pytest -q tests/v052/test_sdk.py tests/v052/test_independent_review.py tests/v05/test_planner.py tests/v051/test_contracts.py` — **125 PASS**, один существующий Starlette/httpx deprecation warning.
- Frontend: `./node_modules/node/bin/node ./node_modules/vitest/vitest.mjs run tests/connectors.test.tsx tests/pipeline.test.tsx` — **14 PASS**, 2 files.
- Попытка добавить `tests/v052/test_tls_negotiation.py` к финальному backend набору: **125 PASS / 1 environment failure**. `server.bind(('127.0.0.1', 0))` получил PermissionError/EPERM до handshake. Reviewer не утверждает PASS этого wire test по собственному запуску; production guard и zero-auth-byte test прочитаны по коду. Более широкое разрешение sandbox не запрашивалось.

## SHA256 проверенного snapshot

| Файл | SHA256 |
|---|---|
| src/dataflow_manager/connectors/metadata.py | 556d23d024ec127d95867e45ee82c45e7c84465823d67a3afaa958e5ecb37ef0 |
| src/dataflow_manager/connectors/sdk.py | c600046abe2f92942a4cb5f5f519806796819afcb42d2af61bbaf772b16a9f58 |
| src/dataflow_manager/connectors/mysql.py | 7c1663529f065f29f6075a432528ad980a74acde9fc0e9b7e07d9b0f232031b4 |
| src/dataflow_manager/connectors/mssql.py | 24847b2d6a6d32974f6ad224f798535ad3b595504eb0dd7da0edc2952354f5bb |
| src/dataflow_manager/connectors/oracle.py | bee10c441b754cd9e4703a1cfab1a68e60dff1ff3827e40e73d1d6a20c1396b6 |
| src/dataflow_manager/execution/planner.py | e99d8216e3eeb457ebc976a31d1eb596764ac1355cf18f5699d4ea5bf512142f |
| src/dataflow_manager/connectors/relational_runtime.py | 38656401480b5e17fae7e6539a5a7220eaecda4a3ff117515c091f2b89c1f1db |
| src/dataflow_manager/execution/controller.py | bab95d415a8f342df61997c1d155475f19c5eae6d061d3bdba2e2c87f29cf13d |
| frontend/src/features/connectors/Manager.tsx | 730625f96ba52ebe0055ff9e0f58ae2c7788517475c40e3f00e28f6d83f8162c |
| frontend/src/features/pipelines/BindingPicker.tsx | f35517acd2d72edae32d03a5245c442bb15b083fce4acc65860b83521457706b |
| frontend/src/features/pipelines/Inspector.tsx | cf57c804065f1a76cbc81ceaed4c4f43498535391f52b4aaa37c153b3149170d |
| tests/v052/test_independent_review.py | 49ec4bcc66edcef064640c3012cfc0b280fa785b28e0fef552f756d936d79295 |
| tests/v052/test_tls_negotiation.py | cad3fbafa7afa98451acec2fc7a458ae498fb5aef1990f4a32c17ad17ec4e9a7 |

Изменение production behavior после этих hashes требует адресного повторного review. Обновление descriptor verification status само по себе не подтверждает пользовательскую приёмку.

## Финальный Oracle discovery / descriptor follow-up

Oracle discovery теперь объединяет ALL_OBJECTS по owner/object_name до cursor pagination и отдаёт приоритет MATERIALIZED VIEW перед его TABLE storage entry. Prefix/cursor/count остаются bind parameters; grouping не открывает новые подключения и не меняет reader/writer. Проверен native artifact `tests/v052/oracle-metadata-extras-results.json`: один materialized_view identity, exact read, cleanup собственных fixtures. Это прочитанный evidence автора, не собственный live запуск reviewer.

Четыре relational descriptor получили status `available` и уточнённые ограничения после технических native/UI evidence. Supported versions и capability guards не расширены. Этот status не означает owner acceptance. Адресный текущий запуск reviewer: Oracle contracts + SDK + independent — **120 PASS за 0,77 с**. Новых P1/P2 нет; verdict **APPROVE** сохраняется.

Последние hashes заменяют соответствующие строки выше:

| Файл | SHA256 |
|---|---|
| src/dataflow_manager/connectors/oracle.py | 371323f0f3ae968eacbd57456e0e1b712027b661232b0bfb5b445cf7978741a9 |
| src/dataflow_manager/connectors/registry.py | f587d9971661830394579c0cc503025b3d5bca1812544455784d8c14c1786346 |

Root сообщил отдельный escalated backend run 1119 PASS/2 warnings, включая wire TLS test, и повтор всех 16 flows после mapping gate. Эти результаты не заменяют собственную ограниченную проверку reviewer и не являются утверждением всех 35 AC; окончательный acceptance report ведёт root.

## Review итоговых документов и evidence

Проверены README/CHANGELOG/RELEASE_NOTES, текущие SPECIFICATION/RUNBOOK/INSTALLATION, native type matrix и compatibility profiles, REPORT/RESOURCES и fixed35AC. Scope технических утверждений согласован: конкретные версии/типы/движки, metadata шире runtime, отдельная native TX на Target, failclosed непроверенные операции, отсутствие global atomicity/exactly-once. Пользовательская UI-приёмка и разрешение финального release не приписаны владельцу.

Read-only проверки сохранённых artifacts подтвердили:

- backend.xml: 1119 tests, 0 failures, 0 errors, 0 skipped;
- cross-platform-results.json: ровно 16 новых PASS с exact_destination_values=true и отдельно 6 legacy результатов;
- browser-results.json: 5 expected, 0 skipped/unexpected/flaky, installed wheel и exact native targets для всех четырёх новых adapters;
- visual-results.json: 86 записей; SHA256 каждого из 86 PNG совпадает с файлом. Утверждение фактического просмотра принадлежит автору visual evidence; reviewer в этом artifact follow-up не просматривал снимки заново;
- native adapter/edge/engine-upsert/install/optional-install JSON имеют PASS и явно ограниченный synthetic profile.

Локальные Markdown links проверены для 16 файлов. На момент проверки REPORT ссылался на отсутствующий legacy-cross-platform-results.json; root уведомлён о замене на существующий cross-platform-results.json с шестью legacy результатами. integrity-results.json и preview-reference.json ещё ожидали финального запуска root. Эти artifact gates должны закрыться до отметки всех 35 AC PASS. На момент проверки ACCEPTANCE.md сохранял PENDING, что не трактовалось как PASS.

Итог: **APPROVE технического code/security профиля**. Финальная сборка документов, integrity/preview readiness и актуализация 35AC остаются ответственностью root; этот review не подменяет их завершение.
