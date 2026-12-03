# Release v0.4.0 — распоряжение владельца

Владелец прямо разрешил release commit, аннотированный tag v0.4.0 и push в GitHub. Это распоряжение заменяет прежний запрет фиксации/push до оценки UI. Релизная версия Python/frontend — 0.4.0, ветка develop/v0.4. Техническая приёмка22/22PASS и independentAPPROVE сохранены. Изменения runtime относительно принятого development snapshot ограничены версией; прежние live/screenshots evidence сохранены, адресные release-проверки записаны отдельно в tests/v04/release-preflight.json и release-build.json. Существующие stable tags не менять, force push и GitHub Release не создавать. v0.5 не начинать. Фактические release refs проверяются в Git/GitHub; исторические checkpoints ниже относятся к состоянию до этого распоряжения.

---

# Продолжение DataFlow Manager v0.4 — пользовательская оценка

Работай по-русски в этом репозитории. Прочти AGENTS.md, верх PROJECT_HANDOFF.md, tests/v04/REPORT.md и ACCEPTANCE.md, docs/v0.4/REVIEW.md и RUNBOOK.md. Нормативная модель/API/registry/AST/plan/UX — docs/v0.4/SPECIFICATION.md.

P01–P07 завершены,22/22 технических AC PASS, independent review APPROVE. Backend853passed(771старых+82новых), frontend55passed, отдельноreal legacyintegration22passed, realstorage11сценариевPASS,2BrowserE2E(legacyCRUD/Check+offlinePipeline)PASS/no skips.78screenshots обеихтем100/125/150,6contact sheets иresponsiveoriginals реально просмотрены. Все7reviewдефектов ивизуальныепроблемыshort150%canvas устранены. RuntimeSourceDB отключаетсяпередпроектированием,sourcePOST0/sourceSessions0;ETLexecution/userrecords/targetwrites отсутствуют.

Следующий шаг — оценка нового конструктора владельцем. Не начинатьv0.5,не создаватьv0.4.0tag,неpush/publish. v0.4измененияне закоммичены; stablelocaltagsv0.1.0/3da93cf,v0.2.0/3b5dd46,v0.3.0/8dc9ea3не менять. Старыеcheckpointsисторические;не возобновлятьзавершённоепроектированиеи не повторятьдостаточныепроверкибезновогоконкретногодефекта.

ДляоценкипослеDockerDesktop: `uv --cache-dir .uv-cache run python tests/v04/live.py --preview`. DynamicURL выводитсявstdout;Ctrl+Ccleanupsownfixtures/API. Толькоаттестованныйновыйv04stand изtests/v04/stand-reference.json/run1d18ad97a7b848ef961af13688d650af. Онrunningretainedдляpreview;API/UUIDfixturesудалены. FreshTLS+flockвстроены. create_stand.py создаётНОВЫЙресурс,не запускатьдляобычногоповтора. Credentials/rawdiagnosticsтольковignoredowner-onlyprivateкаталоге,невыводитьих.

ProtectedPG127.0.0.1:5432,volume dataflow_pgdata,TASK004,старыеstands/данные/действующиеcredentialsне трогать. Migration0004проверенатольконаизолированномstand,forward-only;protectedБДнемигрирована. Evidenceпринятыхv01–03неизменны. Source/live/build/secret/tagintegrityPASS,sdistвключаетmigrations/frontend/locks/scripts/docsбезлокальныхсекретов. ОграниченияиполныекомандывREPORT/RUNBOOK.
