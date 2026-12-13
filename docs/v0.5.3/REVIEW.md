# Independent code/security review — v0.5.3

11.12.2026 · независимый reviewer `/root/review_v053` · scope: shared SDK/configuration/registry/metadata/bindings/definition/compiler/planner/runtime/analytical_runtime/effects/controller и StarRocks/Teradata. Использован engineering:code-review skill. Это технический code review; он не означает пользовательскую UI-приёмку или PASS40AC.

Verdict: **APPROVE по проверенному коду**, после исправления одного P2. Reader StarRocks допускал prefix4.0.18 без actual-version capability gate; неподтверждённая4.0.180 могла дойти до SELECT. Constructor теперь принимает только точную4.0.18-bebaa45, reader принудительно проверяет actual context. Независимый regression сначала воспроизвёл дефект, после исправления PASS.

Дополнительно закрыты strict bool validation `nullability_known`, durable pre-HTTP label checkpoint и same-label final replacement. Проверен порядок: durable SUBMITTED/UNKNOWN label→controller ACK→effect_started→PUT; отказ checkpoint не передаёт данные. `tests/v053/test_independent_review.py`:14 PASS. После native CSV/LENGTH/PublishTimeout исправлений полная backend regression1362 PASS,2 deprecation warnings (tests/v053/backend.xml).

Проверены отсутствие автоматических redirects/proxy обходов в pinned HTTPS, ограниченный Teradata CONNECT broker, exact contextual profiles и сохранение старых binding defaults. Открытых P1/P2 в назначенном code scope reviewer не выявил. Teradata native DB остаётся **NOT VERIFIED**; TLS wire negatives не заменяют реальный сервер. Последующие cross-platform/native/browser результаты принимаются только по их отдельным evidence.

Greenplum/Vertica native proof, Stream Load exact-value tests, publication/unknown tests и реальные TLS negatives дополняют review. Защищённые ресурсы и корпоративные endpoints не использовались. Known-secret/public artifacts scan и финальная матрица находятся в tests/v053; не выдавать review за доказательство непроверенных возможностей.

Повторный [независимый review](../../tests/v053/INDEPENDENT_REVIEW.md) охватил исправления CSV, LENGTH и Publish Timeout. 16 независимых проверок прошли.

При восстановлении тестового Vertica приватный ключ управления NMA попал в диагностический вывод инструмента. У стенда заменены CA, серверная и клиентская пары ключей, старый сертификат отклонён. Проверка verify-full прошла. [Подтверждение ротации](../../tests/v053/vertica-management-security.json) содержит только отпечатки и результаты. SQL-ключи приложения не затронуты.
