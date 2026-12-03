# DataFlow Manager

## Project purpose
Educational application for managing ETL source configurations.

Release v0.1.0 is RELEASED LOCALLY (technical acceptance: ACCEPTED) in the documented trusted local macOS profile. It provides PostgreSQL source CRUD and explicit connection checks; ETL execution and a web UI are outside v0.1.0.
Acceptance evidence and current state: PROJECT_HANDOFF.md and tests/release_acceptance/REPORT.md.

## Technology stack
- Python 3.12
- FastAPI
- PostgreSQL 18.6 for the service database; target PostgreSQL 14.17 verified
- pytest
- uv

## Development rules
- Read the relevant code before making changes.
- For non-trivial tasks, propose a plan first.
- Keep changes small and focused.
- Do not introduce new dependencies without explaining why.
- Add tests for new behavior.
- Run relevant tests after making changes.
- Never claim tests passed unless they actually ran.
- Do not commit or push changes without approval.
- Do not access files outside this repository.

## Architecture
- Keep business logic separate from API routes.
- Prefer simple, maintainable solutions.
- Existing PostgreSQL and Docker test resources must not be changed without task-specific authorization. Do not add infrastructure or expand the release scope without a new request.

## Communication
- Communicate in Russian.
- Explain significant architectural decisions.
- Summarize changed files and test results.

## Active v0.2 scope
Owner authorized DataOps Console implementation B01–B06, frontend dependencies, compatible backend browser security/static serving and isolated test infrastructure. Work on develop/v0.2; v0.1.0 tag/evidence immutable. Normative specification and acceptance: docs/v0.2/SPECIFICATION.md. No commit/push/public deployment. Existing protected PostgreSQL resources remain untouched. Frontend: React/strict TypeScript/Vite, local same-origin production.

Status: v0.2 technically ACCEPTED / ready for local release; evidence tests/v02/REPORT.md and ACCEPTANCE.md. Changes remain uncommitted on develop/v0.2; no automatic commit/tag/push/publication. Preserve v0.1.0 and private test resources.

UI Scaling amendment: implemented/verified (tests/ui_scaling/REPORT.md), awaiting owner visual review on their laptop. No release commit/tag/push before that review; do not start v0.3. Backend/API/dependencies unchanged; do not repeat full backend acceptance for this UI-only change.

GitHub delivery authorization (2026-12-03): owner explicitly requested adding the changes to GitHub. Ordinary commit/push of the current implementation to origin develop/v0.2 is authorized, superseding previous commit/push restrictions for this delivery only. Preserve master/v0.1.0; do not create v0.2.0 release tag or publish a release. Owner visual review remains the release gate.

## Active v0.3 authorization (2026-12-03)
Owner accepted v0.2 design/scaling and authorized its local release commit and annotated tag v0.2.0, followed by develop/v0.3 Metadata Management M01–M07. Preserve all stable tags/evidence. No push/publication; no v0.3.0 tag before owner UI review. Use isolated registered test resources only; never migrate protected PG5432. New instruction supersedes historical v0.2 gates above. Checkpoint in PROJECT_HANDOFF.md and NEXT_CHAT_PROMPT.md after each functional block.
