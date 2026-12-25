# Development Checkpoint Closure v0.5.7 · 25.12.2026

Владелец принял ограниченную локальную контрольную точку Distributed Execution и завершил цикл стабилизации. Приняты реальный синтетический Spark ETL, автоматизированный пользовательский маршрут, Fault & Recovery, регрессия, независимое APPROVE WITH LIMITATIONS и очистка. Разрешён один локальный контрольный коммит на develop/v0.5.7. Релиз, публикация, теги и merge не разрешены.

| Область | Решение |
|---|---|
| SOFTWARE IMPLEMENTATION | PARTIAL |
| LOCAL REAL SPARK VALIDATION | PARTIAL |
| FULL INFRASTRUCTURE ACCEPTANCE | BLOCKED |
| PRODUCTION ENABLEMENT | BLOCKED |
| DEVELOPMENT CHECKPOINT READINESS | READY WITH LIMITATIONS |
| MANUAL UAT | NOT PERFORMED |

## Состав и применимость

Родитель 5b20fc4c97eed0cdffbc8f77e5dea00784060f2e. Backend 0.5.7.dev0, frontend 0.5.7-dev.0, миграция 0010_storage. [Манифест](integrity.json) содержит 239 входов, SHA-256 кандидата b53f90748d4d324b22e9a028d5b28abc93c92301fc316b6ae8f461aabdcc1498. Перед фиксацией повторно сверены входы, wheel, sdist и [проверенный JAR](cycle/285c550af08e42a698fafc7c59d81d2c.json) 9c540645c47425ec9f43c9397e1d0374bc199f66d341d5b04b3e13b6d3f32765. В Git входят исходники Java, сценарий сборки и протоколы. Локальные бинарные сборки исключены.

[Регрессия Python](regression.json) 1755 PASS, 0 skipped, 2 warnings. [PG18](closure/integration.json) 22 PASS. [Frontend](closure/frontend.txt) 111 PASS. [Сборка](build.json) PASS. Производственные входы не менялись при закрытии. Эти результаты применимы без новой полной регрессии. Новые адресные проверки учитываются отдельно. Ранее полученные live-протоколы применимы в границах [отчёта](REPORT.md) и [ревью](REVIEW.md), включая один Mac, два Worker и синтетические данные. Последнее изменение компиляторов только отклоняет COUNT без группировки. Проверка штатного timeout выполнена после этого изменения.

[Матрица](ACCEPTANCE.md) сверена с [AC01–AC19](../../docs/v0.5.7/PROPOSAL.md). 11 PASS, 7 PARTIAL, AC06 BLOCKED. FIN01, FIN05, FIN06 COMPLETE. FIN02, FIN03, FIN04, FIN07 PARTIAL. [Остаточные ограничения](../../docs/BACKLOG.md#distributed-execution-v057) выведены из активного цикла.

## Проверка запрета запуска

[Python, 4 PASS](closure/checkpoint-python.txt) и [UI, 16 PASS](closure/checkpoint-ui.txt). В [адресном тесте](test_checkpoint.py) используются настоящий ASGI-маршрут, ExecutionController и проверки worker с имитацией хранилища и шлюза. Внешние соединения и реальные записи не требуются.

| Путь | Наблюдение |
|---|---|
| API | Каталог возвращает local, engineering отсутствует, действует infrastructure_acceptance_pending. Preview доступен. Start с полным export получает 422 resource_limit, добавление engineering отклонено. Нет QUEUED. |
| UI | [Выбор](../../frontend/tests/backends.test.tsx) оставляет локальный режим по умолчанию, выбор Spark запрашивает preview. [Обработчик](../../frontend/src/features/execution/Workspace.tsx) проверяет blocked перед вызовом launch. Даже прямой запрос к API отклонён. |
| Сохранённый план | Сохранённые export_authorized и scope из стенда не создают допуск. Контроллер и worker заново проверяют полномочия. worker_exchange отклоняет до обмена. |
| Восстановление | Для RUNNING с intent наблюдались только close_missing, cancel и recover. При UNKNOWN сохранены RECOVERY_REQUIRED и запрет новых запусков. Повторного Submit нет. |

Доступность DuckDB дополнительно подтверждена [локальным запуском после Spark](runtime/7c1fc37ada294b31b3fa4450d3cea5d4.json). Стандартный local сохраняет действующий выбор pushdown.

## Ресурсы

Перед фиксацией повторно вычислена [сверка 65 операций](closure/verification.json) с проверкой меток контейнеров, сетей, томов, временных каталогов, образов диска и хешей сценариев. Результат совпал. Отдельно проверены метки dfm.test.run девяти зарегистрированных запусков PG18 и dfm.build трёх сборок. Остатков нет. Новых стендов не запускали.
