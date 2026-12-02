# Независимый release review

Reviewer: отдельный агент `/root/independent_reviewer`, не участвовавший в реализации. Read-only review кода, нормативных AC/DoD и фактических evidence.

## TASK-023a и TASK-023 — APPROVE

Проверены окончательные DNS fixture+C, production resolver/connector/worker, dns.log/xml и все 14 cases dns_evidence.json. Mixed A/AAAA и mixed mapped, mapped denied/literal denied, unlisted host/port/no policy дают network_policy_denied и 0 connect. Per-worker constructor PID совпадает с admitted PID; interposition вызывает исходный connect, неблокирующий EINPROGRESS подтверждён accepted peer и TLS Startup положительного контроля. Rebinding: один symbolic resolver call, далее только numeric parsing, ровно один connect к pinned 127.0.0.1. Wrong-name с тем же trusted cert даёт EOF до Startup, matching имя достигает Startup. Group/worker/replenishment отсутствие и reclaim listen port проверяются для всех cases.

Блокирующих замечаний нет. TASK-023 одобрен с учётом уже принятых b/c/d, совместимого профиля и неизменного production-кода. Ограничения: controlled Python resolver, process-scoped dyld и текущая macOS/psycopg/libpq сборка; результат не kernel-wide/системный DNS/все ОС.

## TASK-024 — APPROVE

Окончательный независимый verdict: рекомендуется ACCEPTED для v0.1 в документированной доверенной локальной среде. Прочитаны PRD30AC/DoD, backlog gates/B11, B01/B02/B03/B09/B10/ADR, полная матрица и existing accepted evidence, окончательные DNS14cases, live_summary и final pytest XML/log.

Reviewer самостоятельно подтвердил: 738 total / 717 passed / 21 skipped / 0 failures / 0 errors; 21 skip — opt-in integration, покрыты отдельным 22 passed live. Real HTTP PG18→PG14 TLS/SCRAM, runbook, backup/restore PASS; readiness fix не меняет production no-retry. Все 23 production hashes совпали, 102 durable tested file hashes совпали. Замечание по двум ephemeral manifest entries исправлено с сохранением correction record; повтор тестов не требуется.

Блокирующих функциональных/security/cleanup замечаний в согласованном scope нет. Релиз допускается без публикации/commit/push. Ограничения: текущая macOS/libpq сборка; process-scoped наблюдение/controlled resolver; local API без auth; same-UID/privileged/collectors и protected deployment/backup — ответственность оператора; нет hard-real-time/универсальных гарантий.

Финальные статусы фиксирует основной агент по этому заключению и фактическим результатам; независимый reviewer не менял production, тесты или evidence.
