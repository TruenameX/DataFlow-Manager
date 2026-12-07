# Собственные ресурсы v0.5

Старые v0.1–v0.4 ресурсы, PostgreSQL127.0.0.1:5432, volume `dataflow_pgdata`, TASK-004, прикладные данные и действующие credentials не менялись. ETL/миграции разрешены только для следующих новых аттестованных UUID ресурсов.

| Ресурс | Identity / назначение | Состояние |
|---|---|---|
| PG18.6 Docker |run `36ccbf2f60d24ff3b75f1811c5925fdc`, container `1a447f05b7c14bf9321bf3f81e7db776253b345e7bce1a6334c31c38d2bad175`, loopback port62756 | retained; serviceDB migration0005, отдельные synthetic SourceDB/TargetDB |
| NativePG14.17 |run `47a22ab7ce2c43aa99ae58bdb2bb5488`, loopback port63151, system identifier в private registry |retained; synthetic SourceDB fixtures, Unixsocketdisabled из-заmacpathlimit |
| Wheel runtime |`.release_install_verify/v05env` |отдельный local venv,25lockedruntime dependencies+0.5.0.dev0wheel |
| Build artifacts |`dist/dataflow_manager-0.5.0.dev0*.{whl,tar.gz}` |ignored; без БД/credentials/cache |
| Worker storage |owner-only `.pg18_<run>/execution_*`, Browserprivateworkerroots |завершённые runworkers reaped/temp удалены; localcleanupaudit отдельно |
| Browser/preview API |динамический loopbackport, argvбезcredentials |последний успешный Browser API завершён, live fixtureDB/roles удалены |

Public references: [stand-reference](stand-reference.json), [pg14-reference](pg14-reference.json). Актуальный динамический порт после Docker restart проверяется по этим references; не полагайтесь на старый URL. Private registries — `tests/integration/pg18_resources_<run>.json` и `pg14_resources_<run>.json`; они игнорируются Git. TLS/пароли/ключи/служебные логи — `.pg18_<run>`/`.pg14_<run>` с0700/0600. Не публикуйте их и не переносите credentials в shell arguments/environment.

Каждый harness регистрирует собственные UUID database/role/source/pipeline/run в `*-results.json`; после завершения flags `database_exists`/`role_exists` false и cleanupPASS. Для первого Append идентичности/cleanup ведутся самим `first_append.py`; synthetic names не совпадают с защищёнными ресурсами. Cleanup удаляет только перечисленные собственные fixtures, не делает FORCE DROP и не завершает чужие backend sessions.

`refresh_tls.py` проверяет run/purpose/owner/path/loopback/PG14systemid или Dockerlabels, затем запускает/продлевает TLS только этих stands при необходимости. Контейнер/cluster не удаляются массово. `create_stand.py`/`create_pg14.py` всегда создают новый ресурс; не запускать повторно без необходимости. Новые infrastructure dependencies не введены.

Owner preview использует те же два стенда и каждый раз новые synthetic UUID БД/роли. `preview-reference.json` указывает active private marker; verifier дополнительно проверяет DBowner+comment marker. Ctrl+C завершает preview и очищает его fixtures. Активный preview не запускается одновременно с real test harness.
