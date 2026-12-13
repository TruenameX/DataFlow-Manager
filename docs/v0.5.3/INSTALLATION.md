# Установка v0.5.3

Python3.12; служебный PostgreSQL; uv. Базовая установка сохраняет PostgreSQL и не требует остальных драйверов:

```sh
uv sync --frozen --no-dev
uv sync --frozen --extra greenplum
uv sync --frozen --extra vertica
uv sync --frozen --extra starrocks
uv sync --frozen --extra teradata
uv sync --frozen --extra analytical
```

Каждая команда выбирает свой профиль. Для сочетания прежних адаптеров указывайте несколько `--extra`, например `--extra relational --extra analytical --extra clickhouse --extra s3`. Полная developer-проверка: `uv sync --frozen --all-extras`. Для wheel: `uv pip install 'dist/dataflow_manager-0.5.3.dev0-py3-none-any.whl[analytical]'` из разрешённого локального wheel; lock-aware воспроизведение использует `uv export --frozen --no-dev --no-emit-project` с нужным extra и установку с `--require-hashes`.

| Extra | Locked Python driver | Системные зависимости |
|---|---|---|
| greenplum | psycopg[binary]3.3.8 | Binary libpq в установленном wheel; не устанавливать сервер в систему |
| teradata | teradatasql20.0.0.76 | Native Go library из vendor wheel; macOS Intel import проверен; сервер **NOT VERIFIED** |
| vertica | vertica-python1.4.0 | Pure Python, native server отдельно |
| starrocks | PyMySQL[rsa]1.2.0 | Прежний проверенный TLS/socket transport; native FE и отдельный pinned HTTPS load endpoint |
| analytical | четыре группы выше | Не включает все прежние семь extras автоматически |

Доступность драйвера отделена от verified compatibility profile. Установленный Teradata driver не разрешает создание рабочего подключения до реального испытания сервера. Приложение не устанавливает драйверы через UI и не загружает произвольный код из JSON.

Psycopg распространяется по LGPL3; vertica-python и PyMySQL — лицензии из upstream package metadata (Apache2/MIT соответственно). teradatasql — proprietary vendor license: зависимость скачивается из официального distribution channel, её native library не включается в wheel/sdist проекта. Серверные образы используются только локально и не распространяются. Greenplum profile: Apache2 source archive fork; Vertica: фактически активная Community Edition Perpetual; StarRocks: Apache2 official image. Термин "доступен образ" не заменяет native verification. Платные лицензии/подписки/облачные ресурсы не приобретались, настройки безопасности macOS/Docker глобально не менялись.

Проверки упаковки: `tests/v053/{build,install-results,base-install-results,optional-install-results}.json`. После последнего изменения runtime требуется повторная сборка перед installed Browser испытаниями.
