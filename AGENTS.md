# AGENTS.md

Guidance for coding agents working in this repository. Read this first; `docs/ARCHITECTURE.md` has the detail behind it.

## What this is

Application Manager: a personal job-application tracker plus a generator that tailors a resume and cover letter to a job posting.

- **Frontend**: React 19 + Vite (`frontend/`), served by nginx in Docker.
- **Backend**: FastAPI + SQLAlchemy (`backend/`), Python 3.12, dependencies managed with uv.
- **Database**: MySQL 8.4 in Docker and production use; SQLite in tests.

## Commands

```bash
# Whole stack (app on http://localhost, API on :8001, MySQL on :3306)
docker compose up --build

# MySQL only, for local development
docker compose up -d mysql

# Backend (from backend/)
uv sync
MYSQL_HOST=127.0.0.1 uv run uvicorn app.main:app --reload --port 8001
uv run pytest                                   # full suite, SQLite, no MySQL needed
uv run pytest tests/test_documents.py::test_name   # single test

# Frontend (from frontend/)
npm install
npm run dev       # http://localhost:5173, /api proxied to :8001
npm run build
```

No linter or formatter is configured. Don't add one without being asked.

Backend tests call no real model APIs: `tests/conftest.py` blanks the API keys and the Ollama model, and stubs LibreOffice PDF conversion. Keep it that way.

## Where things are

| Need | Look at |
|---|---|
| API routes for applications | `backend/app/routes.py` |
| API routes for documents (batch, generate, PDFs) | `backend/app/document_routes.py` |
| Background generation of one batch | `backend/app/generation.py` |
| Building the resume and cover letter | `backend/app/generator.py` |
| LLM calls and provider fallback | `backend/app/llm.py` |
| Job posting fetching and parsing | `backend/app/job_fetch.py` |
| `.docx` editing (skills, cover letter body) | `backend/app/docx_template.py` |
| `.docx` to PDF | `backend/app/convert.py` |
| Tables, columns | `backend/app/models.py`, `backend/app/migrations.py` |
| Settings from environment | `backend/app/config.py` |
| Personal facts and profile | `backend/app/constants/` (user content) |
| Templates the generator fills | `backend/assets/*.docx` |
| Frontend API client | `frontend/src/api.js` |
| Frontend screens | `frontend/src/App.jsx`, `frontend/src/components/` |

## Rules that are easy to break

- **Generation is asynchronous for batches.** `POST /api/documents/batch` returns `202` with rows in `IN_PROGRESS`; a background task finishes them. The single `POST /api/documents` is synchronous and returns `201`.
- **No tracker entry until generation succeeds.** A failed generation must not leave an `Application` behind. Check `generation.py` and `document_routes.py` before changing either path.
- **Schema changes need two steps.** `create_all()` only creates missing tables. A new column on an existing table also needs an `ALTER` in `backend/app/migrations.py`, written so that it is safe to run on every start.
- **Seeds run once.** `seed.py` records each seed name in `seed_records`. A seed that fails is retried on the next start.
- **Settings are read at import time.** `config.py` builds `settings` once. `tests/conftest.py` sets the environment before importing the app, so any new setting a test needs must be set there.
- **Resume choices are a fixed list.** The keys `resume` and `resume1` are defined in `generator.py` (`RESUME_TEMPLATES`), validated in `document_routes.py` (`BatchItem`), and listed in `DocumentsPanel.jsx`. Change all three together.
- **Stored PDFs and documents are binary blobs** in `LONGBLOB` on MySQL. Don't return them in list endpoints.
- **Keep the frontend on one origin.** The browser calls `/api/...`; nginx (Docker) or the Vite proxy (dev) forwards it. Don't hard-code `localhost:8001` in the frontend.

## Things that are not what they look like

- `backend/app/constants/` holds the user's own personal details and "about me" text, which the model may use. Edit those files for content changes, not the generation code.
- The model only describes experience listed in the constants and the base resume. Generated output is meant to be reviewed by a human; don't remove that step from the UI.
- `docs/` and the README can lag behind the code. The code is the source of truth. The README's project layout is out of date (it omits the document and generation modules).

## Before finishing a change

1. `uv run pytest` in `backend/` passes.
2. `npm run build` in `frontend/` passes if you touched the frontend.
3. If you changed a route, model or migration, update `docs/ARCHITECTURE.md` and the API table in the README.
