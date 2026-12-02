# Production DNS/IP policy: итог TASK-023a

Приёмка 02.12.2026: **PASS / TASK-023a ACCEPTED** после независимого review.
Профиль: macOS 15.7.3 x86_64, Python 3.12.6, psycopg 3.3.8, libpq 18.0.6.

Выполнена команда вне sandbox (разрешённый механизм require_escalated):

```bash
DFM_DNS_EVIDENCE=tests/release_acceptance/dns_evidence.json .venv/bin/python -m pytest -q -s tests/unit/test_production_dns_connect_observation.py --junitxml=tests/release_acceptance/dns.xml
```

Результат: **1 passed in 13.88s**, все 14 сценариев PASS. [JSON evidence](release_acceptance/dns_evidence.json), [pytest](release_acceptance/dns.log), [XML](release_acceptance/dns.xml).

| Сценарий | Worker PID | Фактическое назначение connect | Результат |
|---|---|---|---|
| allowed / `controlled-dns.test` | 62735 | 127.0.0.1:50615 | PASS |
| mixed / `controlled-dns.test` | 62858 | нет попыток | PASS |
| rebinding / `controlled-dns.test` | 62887 | 127.0.0.1:50615 | PASS |
| rebinding / `wrong-name.test` | 62910 | 127.0.0.1:50615 | PASS |
| mapped / `controlled-dns.test` | 62950 | 127.0.0.1:50615 | PASS |
| mapped_denied / `controlled-dns.test` | 62960 | нет попыток | PASS |
| mixed_mapped / `controlled-dns.test` | 62995 | нет попыток | PASS |
| literal_allowed / `127.0.0.1` | 63030 | 127.0.0.1:50615 | PASS |
| literal_mapped / `::ffff:127.0.0.1` | 63067 | 127.0.0.1:50615 | PASS |
| literal_mapped_denied / `::ffff:127.0.0.1` | 63099 | нет попыток | PASS |
| literal_denied / `::1` | 63135 | нет попыток | PASS |
| no_policy / `controlled-dns.test` | 63159 | нет попыток | PASS |
| unlisted_host / `unlisted.test` | 63187 | нет попыток | PASS |
| unlisted_port / `controlled-dns.test` | 63219 | нет попыток | PASS |

Политика разрешает только IPv4 `127.0.0.1/32` и точный порт; mapped-deny использует исключающий `127.0.0.2/32`. Mixed ответ — `127.0.0.1` + `::1`; mixed mapped — `127.0.0.1` + `::ffff:127.0.0.2`. Полный ответ отклонён, fallback отсутствует. Mapped разрешённый адрес нормализован к IPv4; mapped запрещённый не обходит CIDR ни как DNS-ответ, ни как literal.

Rebinding resolver возвращает `127.0.0.1` при первом вызове и `::1` при повторном. Зафиксирован ровно один вызов, соединение только с pinned `127.0.0.1`. Числовой вызов libc getaddrinfo для hostaddr допускается только для того же проверенного адреса; символическое повторное разрешение запрещено assertions. Matching TLS hostname проходит до StartupMessage; wrong-name с тем же trusted certificate закрывается до StartupMessage. Peer намеренно отклоняет аутентификацию: failed в разрешённых сценариях ожидаем и не означает отказ policy. Полный PostgreSQL success проверяется отдельным real HTTP E2E.

Наблюдение — test-only dyld interposition реальных libc connect/getaddrinfo в production worker: исходный connect выполняется, записываются PID, адрес, порт, rc/errno. `-1/36` — неблокирующий EINPROGRESS; accepted socket на реальном peer подтверждает сеть. Constructor marker проверен для каждого admitted PID, положительный контроль включает реальный TCP/TLS Startup. Проверяются все перехваченные connect, не только целевой адрес. Это process-scoped наблюдение и контролируемый Python resolver; результат не объявляется kernel-wide capture или тестом системного DNS/всех сборок.

Cleanup каждого сценария: использованный и пополненный workers отсутствуют, launcher/anchor завершены, принадлежащая группа отсутствует. Оба listeners закрыты, точный порт повторно занят контрольным bind и освобождён. [Проверка прежнего запуска](release_acceptance/interrupted_run_preflight.json): оставшихся тестовых Python/PostgreSQL-процессов и DNS partial каталогов не обнаружено; чужие процессы не завершались.

Первый расширенный прогон выявил чрезмерный assertion на числовой getaddrinfo, а не обход production policy; [неуспешное evidence сохранено](release_acceptance/dns_attempt1.json). После исправления выполнен полный повтор. Независимый reviewer одобрил TASK-023a и TASK-023 в указанном профиле; итоговый release review — [отчёт](release_acceptance/REVIEW.md).

## История прерванного запуска

# Production DNS/IP policy: состояние испытания

Подготовлены `tests/unit/test_production_dns_connect_observation.py` и test-only `tests/dns_policy_production_probe.c`. Они используют настоящий `ReadyCheckSupervisor`, launcher и worker с тестовым bootstrap, контролируемые ответы resolver API и process-scoped dyld interposition для наблюдения connect; положительный контроль соединяет trace с реальным loopback listener. Сценарии: mixed A/AAAA с отклонением, rebinding с единственным разрешением и pinned адресом, IPv4-mapped, literal denied. Независимый review перед запуском потребовал наблюдать все перехваченные connect и избегать недоступного адреса 127.0.0.2; исправления внесены, ограниченный запуск в loopback scope рекомендован. Это не kernel packet capture и не доказательство произвольных сборок, процессов или системного DNS.

Запрос запуска через `require_escalated` прерван с `aborted by user after 135.5s`; stdout, session ID и результат не получены. Read-only поиск содержимого `tests/dns_policy_observe_*` не нашёл файлов trace, dylib или bootstrap. Отсутствие файлов не доказывает, что процесс не стартовал или не завершился; состояние процессов и фактический результат не установлены. Повтор или обход прерванного разрешения не выполнялся. **Итог: NOT RUN, PASS не заявлен.**
