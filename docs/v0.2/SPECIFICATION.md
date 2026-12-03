# DataFlow Manager v0.2 — DataOps Console

Утверждено владельцем 02.12.2026. Нормативный scope v0.2; документы v0.1 и evidence сохранены без изменений. Baseline: tag v0.1.0, commit 3da93cf9290b9f3a3ea47392a6689b689350d003.

## PRD v0.2
Локальная рабочая среда Data Engineer: Dashboard, каталог PostgreSQL, CRUD сохранённых конфигураций, явный Connection Check, поиск/фильтр/сортировка, настройки и вкладки. Backend — источник бизнес-правил. Нет ETL, SQL, metadata, мониторинга, серверной истории, multi-user или публичного deploy. Проверки только по явной команде пользователя. Результаты и операции живут в текущей сессии.

## UX/UI specification

Поправка UI Scaling & Readability имеет приоритет по размерам: [аудит и правила](UI-SCALING.md), [фактическая проверка](../../tests/ui_scaling/REPORT.md). Повторная визуальная проверка владельцем ожидается; release commit/tag/push до неё запрещены.

Семь зон: header 56px, activity bar 60px (расширяемый), Explorer 220–420px, tabs 40px, workspace, output (изменяемый/сворачиваемый/максимизируемый), status bar. Dashboard показывает только факты текущей сессии. Каталог: name, PostgreSQL, host, port, database, username, последняя проверка и действия. Карточка не получает пароль. PATCH отправляет только изменённые поля, пароль — по отдельному opt-in. Закрытие dirty формы требует подтверждения. DELETE явно удаляет только конфигурацию.

Проверка закреплена за updated_at конфигурации и локальным поколением; поздние ответы после PATCH/DELETE не делают новую конфигурацию проверенной. Один активный запрос на источник; retry отсутствует. Клиентская отмена не означает остановку worker. HTTP-время не называется серверной длительностью.

Клавиши: Cmd/Ctrl K, Shift N (Alt N при browser conflict), S, Enter, B, J; Escape закрывает диалог. При вводе текста глобальные команды не мешают редактированию. Desktop 1920/1440/1280/1024; таблица прокручивается, вторичные панели скрываются.

## Design system
Semantic CSS tokens, системные sans/mono без CDN. Light: bg #F1F5F8, workspace #FFF, panel #F8FAFC, nav #23313D, header #18232E, accent #0D9488, border #DCE3EA, text #243447, muted #64748B. Dark: #10151D/#171F29/#141C25/#111820/#0D131B/#2DD4BF/#2B3744/#E2E8F0/#94A3B8. База100%: заголовки28/20px, текст16px, auxiliary14px, таблица15px. Main icons22/nav24px, header56/activity60/status36px. Сетка4px; radius4–6px. Standard button/input/row-token/tab40/42/46/40, compact36/38/40/36, comfortable44/46/54/44; row с collapsed border фактически47px в standard. Scale90/100/110/125/150 (default100), quick125. Root font relative to browser default и rem geometry; density управляет только spacing/heights. Border hairlines1CSSpx. Цветовые токены сохранены. Доступные названия, focus, семантические диалоги и таблицы.

## Frontend architecture / ADR-010
React + strict TypeScript + Vite; TanStack Query для server state, API client для безопасной проекции ошибок; Zustand для preferences, вкладок и безопасных session событий, без credentials. React Hook Form для краткоживущих форм, Lucide для иконок; CSS tokens вместо Tailwind/shadcn, поскольку отдельный utility/component framework не нужен для небольшой оболочки. Зависимости устанавливаются с exact versions и lockfile. Native HTML dialog обеспечивает focus/escape, CSS resize и pointer/keyboard separators — панели. Router отражает активный workspace в URL. Нет сторонних runtime сервисов.

## Integration / ADR-011
FastAPI обслуживает dist и API с одного origin, Vite только development через loopback proxy. Host — только loopback имена/адреса, Origin — точный origin текущего Host (или явно заданный loopback dev origin), Sec-Fetch-Site cross-site блокируется. Native API без Origin сохраняется; content types остаются строгими. Никакого permissive CORS. CSP self scripts/styles, no framing/object/base, no external connections. SPA fallback не захватывает API, health, docs и неизвестные asset пути. Не меняются Fernet, TLS, allowlist, workers, DB и API DTO. Production только loopback.

## Backlog
| Блок | Результат | Статус |
|---|---|---|
| B01 | Foundation, design tokens, shell, router, typed API | ACCEPTED |
| B02 | Explorer, table, detail, forms, CRUD | ACCEPTED |
| B03 | explicit check, concurrency, safe output | ACCEPTED |
| B04 | tabs, panels, dashboard, shortcuts, settings | ACCEPTED |
| B05 | same-origin serving, browser protections, secret lifecycle | ACCEPTED |
| B06 | unit/component/integration/E2E, visual QA, review, release | ACCEPTED |

## Acceptance matrix
Все 15 критериев владельца обязательны; единственный актуальный реестр статусов и evidence: [tests/v02/ACCEPTANCE.md](../../tests/v02/ACCEPTANCE.md). Не дублируем нормативную матрицу здесь.
