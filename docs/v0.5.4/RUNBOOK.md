# Установка и синтетический preview

Рабочая копия develop/v0.5.4, Python 3.12.6, macOS 15.7.3 Intel, uv, локальный Node из frontend, Docker Desktop с Linux amd64. Нужны доступ к loopback, системным показателям RSS и sysctl. База приложения остаётся PostgreSQL. Образы серверов, JVM и тестовые данные в wheel не входят.

## Установка

Из корня репозитория для разработки с файловыми коннекторами выполнить следующее.

```sh
export UV_CACHE_DIR="$PWD/.uv-cache"
uv sync --frozen --extra storage
(cd frontend && npm ci && npm run build)
.venv/bin/python scripts/build_release.py
```

Для избирательной установки заменить storage на local-fs, sftp, hdfs, file-formats либо s3. Адаптеры используют PyArrow. Для Avro/XLSX дополнительно нужен file-formats. База без extras не требует PyArrow, SSH или Hadoop. Для всех SQL-испытаний нужны ранее введённые дополнительные группы. На данной машине использован uv sync --frozen --all-extras. Установка Teradata не разрешает эксплуатацию.

Сборка проверенного пакета для preview и тестов выполняется из рабочего дерева.

```sh
sh tests/v054/package.sh
.venv/bin/python tests/v054/optional_install.py
```

Первый скрипт дважды собирает frontend, проверяет Python, статику и маршруты wheel, состав sdist и устанавливает wheel в .release_install_verify/v054env. Второй создаёт чистые временные окружения с зависимостями из кэша. Если кэш пуст, сначала получить соответствующие группы из uv.lock. Для существующей базы миграция разрешена только с явной проверенной SQLAlchemy connection через Alembic, без URL по умолчанию. В preview миграция 0010 выполняется автоматически **только в новой БД зарегистрированного контейнера**.

## Запуск preview на этой машине

Профили независимы от тяжёлых SQL-серверов. Контейнеры и порты сверяются по [реестру](../../tests/v054/RESOURCES.md). Если PostgreSQL остановлен или его двухсуточный тестовый сертификат истёк, создать новый командой `.venv/bin/python tests/v054/postgres.py` и подставить напечатанный идентификатор вместо dc168a8f387f. Для HDFS и SFTP после создания новых стендов вместо сохранённых сначала выполнить remote_live.py с их новыми ID, чтобы записать актуальные ссылки. Команды выполняются только из корня проекта.

```sh
.venv/bin/python tests/v054/remote_profiles.py start 4f8ed7ae8fb1 33d9012986af
.venv/bin/python tests/v054/live.py dc168a8f387f sftp hdfs s3 serve
```

После готовности HDFS harness создаёт временный TLS MinIO, новый service database, новый закрытый каталог и синтетические fixtures. Он фактически запускает примеры ETL с разрешениями на собственные тестовые Target. По окончании проверки ownership переходит от harness к одному установленному API. Открыть адрес из строки Synthetic preview. Примеры находятся в корне demo, в подкаталоге текущего запуска на SFTP и HDFS и в runs/ на MinIO. В каталоге потоков доступны сохранённые версии. Сессия MinIO действует час. Остановить Ctrl+C. MinIO закрывается, синтетические данные остальных стендов остаются на изолированных ресурсах. Для облегчённого профиля оставить только `live.py dc168a8f387f serve`. Можно отдельно добавить s3, sftp или hdfs. После сессии остановить удалённые адаптеры командой `.venv/bin/python tests/v054/remote_profiles.py stop 4f8ed7ae8fb1 33d9012986af`. Не использовать docker prune.

## Серверная регистрация и операции

DATAFLOW_FILE_ROOTS — JSON-словарь вида `{"demo":{"path":"/absolute/private/data","identity":[123,456]}}`. Числа заменить фактическими st_dev и st_ino отдельного каталога 0700, получить их на macOS командой `stat -f '%d %i' /absolute/private/data`. Только доверенная серверная настройка, без символических ссылок в пути. Не размещать внутри ключи, журналы, исходный код или runtime. В UI указывать только alias. Для удалённых профилей см. [требования изоляции](REMOTE.md) и [MinIO](MINIO.md). Использовать подключение и явный Check, открыть каталог, выбрать объекты, запросить схему или Preview, создать снимок. Для назначения нужен относительный путь с завершающим / и явные поля. Значения примеров доступны в [UI](UI.md).

При IN_DOUBT не повторять запуск. Проверить точный run_id и node_id, объекты, manifest, multipart по UploadId и журнал подтверждений. Разрешить исход только после внешней проверки в Execution Workspace. Не удалять найденные рядом файлы или неизвестные сессии. Остановка собственного тестового worker в fault_live.py оставляет отдельную тестовую БД заблокированной для проверки.

## Повторная проверка

```sh
.venv/bin/python -m pytest -q --ignore=tests/integration --tb=no
(cd frontend && npm test)
.venv/bin/python tests/v054/legacy_integration.py
.venv/bin/python tests/v054/minio_live.py
.venv/bin/python tests/v054/performance.py
.venv/bin/python tests/v054/live.py dc168a8f387f sftp hdfs s3 e2e
.venv/bin/python tests/v054/fault_live.py dc168a8f387f
.venv/bin/python tests/v054/integrity.py
```

Для Chromium нужны браузеры Playwright в frontend/.browsers. Режим e2e передаёт временные секреты только через stdin. Он проверяет UI на изолированном API и отдельно читает опубликованный Parquet. Перезапуск стендовых сценариев создаёт новые данные. Сохранить исходные отчёты перед новой серией. Тяжёлые сценарии запускать по очереди, сверяя ID стендов и происхождение образов.

В ограниченной песочнице macOS нативный декодер ORC может получить отказ sysctlbyname для hw.l1dcachesize. На синтетическом файле это воспроизведено как conversion_error. Повторная проверка семи форматов прошла в стандартном процессе пользователя macOS. Профиль с запрещённым чтением системных характеристик CPU для ORC не подтверждён.
