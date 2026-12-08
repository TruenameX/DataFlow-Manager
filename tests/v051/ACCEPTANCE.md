# v0.5.1 — фиксированная матрица30AC

Техническая матрица 07.12.2026. PASS относится к испытанным профилям и evidence, не к пользовательской UI-приёмке. Подробные28сценариев, ограничения и команды — [REPORT](REPORT.md). Финальный tagv0.5.1 запрещён до оценки владельца.

| ID | Критерий | Статус |
|---|---|---|
| AC01 | Независимость универсального ядра | PASS |
| AC02 | Connector SDK и Registry | PASS |
| AC03 | Версионируемые конфигурации | PASS |
| AC04 | Capability Matrix/backend enforcement | PASS |
| AC05 | Dataset model | PASS |
| AC06 | Universal Type System | PASS |
| AC07 | Миграция данных | PASS |
| AC08 | PostgreSQL без регрессии | PASS |
| AC09 | ClickHouse Check/Metadata | PASS |
| AC10 | ClickHouse batch read | PASS |
| AC11 | ClickHouse Append semantics | PASS |
| AC12 | MinIO Check/Explorer | PASS |
| AC13 | Parquet | PASS |
| AC14 | CSV | PASS |
| AC15 | JSONL | PASS |
| AC16 | Multipart/publication/cleanup | PASS |
| AC17 | Metadata Repository | PASS |
| AC18 | Designer integration | PASS |
| AC19 | Capability-aware planner | PASS |
| AC20 | Все 6 cross-platform flows | PASS |
| AC21 | Type semantics | PASS |
| AC22 | Partial/unknown effects | PASS |
| AC23 | Connector Manager/forms | PASS |
| AC24 | UX/UI preservation | PASS |
| AC25 | Network security | PASS |
| AC26 | Credentials/data protection | PASS |
| AC27 | Resources/cancellation/recovery | PASS |
| AC28 | Real integration/Browser E2E | PASS |
| AC29 | v01–v05 regression | PASS |
| AC30 | Build/docs/independent review | PASS |

AC01–06: SPECIFICATION + test_contracts/independent suite; AC07: migration-results; AC08: pg-regression +integration; AC09–16: adapter/fault/crash-results; AC17–22: contracts+cross-platform+history; AC23–24: installedbrowser/48screens visual-results; AC25–27: security/independent/fault/resource tests; AC28–29: REPORT test ledger; AC30: build/install/baseinstall/integrity/REVIEW.
