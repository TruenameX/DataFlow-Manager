# Ресурсы v0.2

- Git: develop/v0.2 от v0.1.0/3da93cf; tag и release evidence v0.1 не меняются.
- Frontend: frontend/node_modules и frontend/.browsers — локальные игнорируемые инструменты; Node24 LTS, Chromium Playwright. Нет глобальной установки.
- Build: frontend/dist, src/dataflow_manager/static, dist — воспроизводимые generated artifacts, игнорируются.
- PG18: повторное использование зарегистрированного disposable e401f3ef1f594977801e4ce6c0321c85. Harness заново attest full ID, labels, image, volume, network, loopback port и SQL identity; endpoint берётся из локального registry, не из исторических отчётов. После прогона состояние exited.
- PG14: зарегистрированный tests/spike003_86d346a49a7e493a8e200143e77f401d. Start только при stopped и проверенной конфигурации, свежие owner-only UUID TLS files через postgres -c. После прогона stopped.
- API E2E: собственный listener 127.0.0.1:0, uvicorn --fd, дочерние workers; cleanup в finally.
- Browser: синтетические rows создаёт и удаляет сам тест. Пароли в окружении дочернего harness/browser, без trace/video/автоматических screenshots на ошибках. Raw results/logs private/ignored; публично только безопасная сводка и screenshots без паролей.
- Защищённые PostgreSQL 127.0.0.1:5432, dataflow_pgdata, TASK-004, административные credentials и посторонние ресурсы не используются.
