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
