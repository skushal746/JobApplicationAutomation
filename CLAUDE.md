# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

See `AGENTS.md` for the working rules and file map, and `docs/ARCHITECTURE.md` for the full design.

## Commands

Whole stack (Docker; MySQL, backend on host port 8001, frontend on port 80):
```bash
docker compose up --build
docker compose up -d mysql          # only MySQL, for local development
```

Backend (run from `backend/`, dependencies managed with uv, `uv.lock` is committed):
```bash
uv sync
MYSQL_HOST=127.0.0.1 uv run uvicorn app.main:app --reload --port 8001
uv run pytest                                              # full suite, SQLite, no MySQL needed
uv run pytest tests/test_documents.py                      # one file
uv run pytest tests/test_documents.py::test_name           # one test
```

Frontend (run from `frontend/`): `npm install`, `npm run dev` (port 5173, `/api` proxied to 8001), `npm run build`.

No linter or formatter is configured in either part of the project.

## Architecture

Three services: React 19 + Vite frontend, FastAPI backend (SQLAlchemy, MySQL 8.4 in production and Docker, SQLite in tests), and MySQL. In Docker, nginx serves the frontend build and proxies `/api/*` to the backend, so the browser only talks to one origin. The Vite dev proxy does the same job locally.

**Two features share one database.**
- *Application tracker*: `routes.py` (`/api/applications`), `models.py` `Application`, status flow Wishlist → Applied → Interview → Offer / Rejected / Withdrawn.
- *Resume and cover letter generator*: `document_routes.py` (`/api/documents`), `models.py` `GeneratedDocument`. A generated set can link to an `Application` by normalized job URL (`urls.py`).

**Generation pipeline** (`generation.py` → `generator.py` → `llm.py`, `docx_template.py`, `convert.py`):
1. The UI calls `POST /api/documents/batch`, which saves one `GeneratedDocument` row per URL (max 20) with status `IN_PROGRESS` and returns `202` at once. The work runs in a background task. (The single synchronous `POST /api/documents` also exists.)
2. `generate_batch` processes rows one at a time, marking each `FINISHED` or `FAILED`. Rows left `IN_PROGRESS` by a restart are marked `FAILED` at startup (`fail_interrupted`).
3. For each row: `job_fetch.py` fetches the posting (or uses the pasted `job_description`), then `build_documents` runs.
4. `build_documents` loads the `.docx` templates from `backend/assets/`, sends the posting and template text to one LLM call (`llm.generate_bundle`), adds the returned keywords to the matching SKILLS categories (`apply_skills`), rewrites the cover letter body in the template (`rewrite_cover_letter`), and converts both files to PDF with LibreOffice (`convert.py`).
5. Only after generation succeeds does it create or link an `Application` (status Wishlist), so failed attempts leave no tracker entries.

**LLM providers** (`llm.py`): tried in order Gemini (retries on 429/5xx), then Groq, then a local Ollama model. Each attempt is recorded in `llm_meta`, which the frontend shows. Provider settings come from `config.py`. An empty `OLLAMA_MODEL` turns the fallback off. Tests blank all keys in `tests/conftest.py`, so they never call a real model.

**Configuration**: `config.py` reads everything once at import time into `settings`. `DATABASE_URL` overrides the MySQL settings, which is how tests use SQLite. `conftest.py` sets the environment before importing `app`, so new settings read at import time must be set there too.

**Startup** (`main.py` lifespan): `init_db()` creates tables (with retries while MySQL starts) and then runs `migrations.py`, `fail_interrupted` runs, then `seed.py` inserts sample data when `RUN_SEEDS` is on (the default).

**Frontend**: `App.jsx` holds the two tabs (applications, resume and cover letter generation). `api.js` is the single fetch wrapper for every backend call and turns FastAPI `detail` errors into messages. Components are in `src/components/`.

**Constants**: personal details and "about me" facts used by the generator live in `backend/app/constants/` (`profile.py`, `cover_letter.py`). They are the user's own content, so edit them rather than the generation code when changing what the model may say.
