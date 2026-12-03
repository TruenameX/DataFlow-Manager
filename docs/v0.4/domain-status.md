# P02/P05: domain checkpoint

Реализован чистый домен без подключения к БД, исполнения выражений или SQL:

- `definition.py`: строгий allowlist-parser графа, конфигураций, привязок и AST; неполные настройки сохраняются как draft и проверяются отдельно.
- `registry.py`: единый registry 13 обязательных типов, портов, defaults, config schema и разрешённых функций.
- `types.py`, `expressions.py`: консервативная совместимость guaranteed/risk/impossible, nullable и runtime checks; функции, CASE, CAST, арифметика, логика и фиксированные операции с датами.
- `validation.py`: DAG, cardinality портов, достижимость Target, все компоненты, schema propagation, стабильная идентичность, Mapping и декларативный Append/Upsert.
- `planning.py`: детерминированный логический план без UI layout; invalid draft не получает готовый план.
- `compiler.py`: SELECT-only PostgreSQL fragments с quoted identifiers и отдельными параметрами. Target остаётся логической операцией; cross-source соединения не маскируются под единый SQL.

## Проверка

Выполнено:

```sh
uv --cache-dir .uv-cache run pytest tests/v04/test_domain_core.py tests/v04/test_expression_core.py tests/v04/test_compiler_core.py -q
```

Фактический результат: **44 passed in 0.59s** (2026-12-03).

Покрыты registry/defaults, безопасный parser, секреты и неизвестные поля, duplicate JSON keys, AST depth, cycle, отсутствующие атрибуты, nullable/type risks, generated/required target columns, Upsert, Join lineage и outer nullability, cross-source preview, Union/Aggregate, все unary-компоненты, 13 функций, CASE/NULL semantics, literal bounds, опасные identifiers/literal values, детерминизм и отсутствие мутации входного определения.

## Ограничения и интеграционный контракт

- 2 MiB определения; 200 узлов; 400 связей; 1 600 атрибутов на выход; 32 000 атрибутов суммарно по производным структурам; AST depth 16, 128 AST-элементов на выражение и 4 000 на граф.
- SQL preview ограничен 2 MiB текста; превышение сохраняется как явно отмеченная логическая операция.
- Явные CAST поддержаны для известных встроенных типов. Пользовательские типы сохраняются в структуре, но недоказанная совместимость требует runtime проверки, а неподдержанный SQL остаётся логическим.
- Типы/операции с неизвестной ordering/equality семантикой консервативно отклоняются для Sort/Distinct/Union DISTINCT и неподдержанных MIN/MAX.
- Join ID: `<node>:<port>:sha256(inputId)[:20]`, UTF-8. Выход также содержит `input_id`/`input_port`; вложенные копии пересчитываются в топологическом порядке.
- `structural_valid` отделён от runtime гарантий. WARNING даёт `REVIEW_REQUIRED`, ERROR — `INVALID`; SQL/ETL не исполняется.
- Server-canonical binding допускает дополнительный `constraints_fingerprint` (SHA256). Исходные определения ограничений и credentials в excerpt не включаются.
- Актуальность источников/снимков поставляет repository через `binding_issues`; домен не инициирует сетевые операции.

Результаты этих unit tests не заменяют реальные PostgreSQL, API/browser E2E, регрессию и независимый review. Общие критерии приёмки здесь не объявляются PASS.
