# algo-trading

Multi-system algo-trading platform (signal-engine, execution, market-data, accounts, web). Architecture and roadmap: `docs/architecture.md`; project-specific rules and gotchas: `CLAUDE.md`.

Instructions for any AI coding agent (Claude Code, Hermes, Codex, ...) and for people. Agent-specific notes live in that agent's own file (e.g. `CLAUDE.md`), which imports this one.

## Stack

- Python 3.12, FastAPI backends in `systems/{signal-engine,execution,market-data,accounts}/backend`, pytest
- React + TypeScript + Vite frontends in `systems/*/frontend` (current product: `systems/web/frontend`)
- PostgreSQL (schema in SQL under `infra/postgres/`, no ORM migrations), Redis Streams, Docker Compose

## Commands

| Task | Command |
|---|---|
| Install (backend) | `pip install -r requirements-dev.txt` (in a system's `backend/`) |
| Install (frontend) | `npm install` (in a system's `frontend/`) |
| Run stack | `make up` (dev) / `make test-up` (isolated test stack) |
| Frontend dev server | `npm run dev` |
| Lint | not defined |
| Typecheck + build (frontend) | `npm run build` (`tsc -b && vite build`) |
| Tests (backend) | `pytest -q` (in a system's `backend/`) |
| Tests (frontend) | `npm test` where defined (vitest) |
| DB migrations | `scripts/migrate.sh status|detect|apply` |

### Quality checks (run by the ship step in this order)

1. Backend `pytest -q` for each touched system · 2. Frontend `npm run build` (typechecks) and tests for each touched frontend · 3. Contract check if `docs/contracts/` changed (contract-guardian agent) · 4. Docker build of touched services

## How we work (lean SDLC)

Every change follows the `sdlc` skills. Standards live in `docs/sdlc/`.

- Any development request: run the **route** skill (the `/sdlc` command) unless the user names a specific sdlc skill. It detects whether this is an idea, new work, an issue at some stage, a PR or backlog work, and runs the right step.
- No code without a GitHub issue. Branch names: `feat|fix|chore/<issue>-<slug>`. Branch flow here is solo-dev: `main` + `dev` + `prod`, direct merges, no PR gate. Cherry-pick fixes to `prod`; never merge `dev` into `prod` wholesale. Git hooks and branch protection are not installed.
- Track decides the path: Fast (intake → build → ship → review), Standard (+ discover lite, mockup if needed, spec), Full (+ full interview, mockup approval, spec sign-off).
- UI changes labelled `mockup/required` need `mockup/approved` before UI code.
- Tests first. Test names include the acceptance criterion id (`AC-2 ...`). Bugs start with a failing test.
- Conventional Commits with the issue number: `feat(scope): summary (#123)`.
- Definition of Ready / Done: `docs/sdlc/definition-of-ready-done.md`.

## Working efficiently (tokens, cost, speed)

- One issue per session. State lives in GitHub labels and `docs/` files, so finish a step, start a fresh session, and resume with the route skill and the issue number.
- Read narrowly: `grep`/`rg` first, then only the needed line ranges. Never read lockfiles, `dist/`, `build/`, `node_modules/`, `target/`, coverage reports or generated code. Don't re-read a file you just edited.
- Fetch narrowly: `gh ... --json <only needed fields>` and `--jq` to trim; add `--comments` only when the discussion matters.
- Run narrowly: targeted tests for the files changed while building; the full suite once at ship. Use quiet flags and `| tail -n 40`; quote only failing lines, never whole logs.
- Broad searches across many files go to a sub-agent if your agent has them, so only the conclusion enters the session.
- Write long output (specs, reports, discovery notes) to files; reply with a few lines and the path.
- Use a strong model for Full-track discovery and specs and for hard bugs; a cheaper model is fine for Fast-track work.

## Conventions

- Systems in `systems/*` never import each other; cross-system calls use HTTP against `docs/contracts/*.schema.json` or Redis streams. Contract changes update every hand-written Pydantic mirror.
- Backends: `app/domain/` for logic, `app/api/routes/` for HTTP, `app/adapters/` for DB/external. DB schema lives in `infra/postgres/init/*.sql`; changes need a `infra/postgres/migrations/NNN-*.sql` plus a line in its `markers.txt`, and the ORM mirror updated by hand.
- Errors: raise domain errors in `app/domain`, translate to HTTP in routes. Retry only transient market-data failures.
- Logging: standard logger; never log broker tokens, API keys or user credentials.
- API style: JSON over REST, FastAPI validation (422) for bad input.
- Reuse components listed in `docs/sdlc/design-system.md`; add new ones only with a reason.

## Do not

- Edit `.env*` or credential files; add placeholders to `.env.example`.
- Use real patient, customer or financial data in tests, fixtures or seed files.
- Lower coverage thresholds or skip git hooks (`--no-verify`).
