# Architecture

How the pieces fit together. For commands and working rules, see `AGENTS.md`.

## Runtime topology

```
browser ──> nginx (frontend container, :80)
              ├── /        static React build
              └── /api/*  ──> backend (FastAPI, :8000 in container, :8001 on host)
                                ├── MySQL 8.4 (:3306)
                                ├── Google Gemini API   (primary LLM)
                                ├── Groq API            (second LLM)
                                ├── Ollama on the host  (local fallback LLM)
                                ├── job posting sites   (HTTP fetch, ATS JSON APIs)
                                └── LibreOffice         (docx -> PDF, inside backend image)
```

In local development without Docker for the app, Vite serves the frontend on :5173 and proxies `/api` to :8001.

## Data model

Two tables, both in `backend/app/models.py`.

**`applications`**: the tracker. `status` is one of Wishlist, Applied, Interview, Offer, Rejected, Withdrawn (stored as a string). `job_url` is optional.

**`generated_documents`**: one row per generated resume and cover letter set. Key columns:
- `application_id` links to an application (nullable, `ON DELETE SET NULL`).
- `status`: `IN_PROGRESS`, `FINISHED` or `FAILED`; `error` holds the reason for a failure.
- `job_description`: optional text typed by hand, used in place of fetching the URL.
- `resume_template`: `resume` or `resume1`.
- `resume_pdf`, `cover_letter_pdf`: binary PDFs (`LONGBLOB` on MySQL).
- `skill_report`, `llm_output`, `llm_meta`: JSON text. The first is where each keyword was placed; the second is the raw model answer; the third records which provider answered and each attempt.

`seed_records` stores the names of seeds that have run.

Tables are created by `Base.metadata.create_all` in `database.py` (retrying while MySQL starts). `migrations.py` adds columns that later versions introduced to existing MySQL tables. It is a no-op on SQLite.

## Startup sequence (`main.py` lifespan)

1. `init_db()`: create missing tables, then run migrations.
2. `fail_interrupted()`: rows still `IN_PROGRESS` from a previous run become `FAILED` with a message to generate again.
3. `run_seeds()` if `RUN_SEEDS` is on (default): inserts one dummy application and one placeholder document set, once.

## Application tracker flow

`routes.py` implements list (with `status` and `q` filters), create, get, partial update, delete and stats. Pydantic schemas in `schemas.py` validate input and shape output. Nothing else is involved.

## Document generation flow

There are two entry points in `document_routes.py`:

- **`POST /api/documents/batch`** (used by the UI): validates up to 20 URLs and their resume choice, creates one `IN_PROGRESS` row per URL, returns `202`, and schedules `generation.generate_batch` as a background task.
- **`POST /api/documents`** (single, synchronous): fetches the posting (or uses the pasted text), builds the documents, and returns `201` with the finished row. Failures return `422` or `502`/`503` straight away.
- **`POST /api/documents/{id}/generate`**: runs an existing row again, optionally with new pasted text. Returns `409` if it is already in progress.

The batch path, step by step (`generation.py`):

1. `generate_for_row` loads the row and uses its stored `job_description` if there is one, otherwise `job_fetch.fetch_job_description(url)`.
2. `generator.build_documents(job_text, url, resume_key)`:
   a. Loads the chosen resume `.docx` and reads its SKILLS categories (`docx_template.skill_categories`).
   b. Loads the cover letter template as the reference letter.
   c. Calls `llm.generate_bundle(...)`, which returns company, job title, keywords, skill additions per category, and the cover letter paragraphs.
   d. `docx_template.apply_skills` adds keywords under matching category lines; the rest go under "Additional Keywords". Returns a report of placed, skipped and additional keywords.
   e. `docx_template.rewrite_cover_letter` replaces the template's body with the model's paragraphs. `ensure_keywords_in_text` appends a sentence for any keyword the letter misses.
   f. `convert.docx_to_pdf` converts both files with LibreOffice.
3. The application is found by normalized URL (`urls.normalize_job_url`) or created with status Wishlist. This happens only after step 2 succeeds.
4. The row is updated to `FINISHED`. Any exception marks it `FAILED` with the message, and the batch continues with the next row.

Downloads: `GET /api/documents/{id}/resume.pdf` and `/cover-letter.pdf` stream the stored bytes. `GET /{id}/details` returns the JSON used by the detail view.

## LLM layer (`llm.py`)

`generate_bundle` tries providers in order and returns the first usable answer.

1. **Gemini** (`GOOGLE_API_KEY`, model `GEMINI_MODEL`): up to 3 attempts for retryable errors (429, 500, 502, 503, 504) with backoff.
2. **Groq** (`GROQ_API_KEY`, model `GROQ_MODEL`), over HTTP.
3. **Ollama** (`OLLAMA_URL`, model `OLLAMA_MODEL`), over HTTP. Disabled when the model is empty.

A provider with no key is skipped and recorded as a config error. The response schema is built at call time, and the skill-category enum comes from the resume file being used, so the model can only assign keywords to categories that exist. If every provider fails, `LLMError` (502) or `LLMConfigError` (503) is raised, and the message lists each attempt.

## Job posting fetch (`job_fetch.py`)

Tries these in order:

1. Known applicant-tracking systems through their public JSON APIs (Greenhouse, Lever, Ashby), selected by hostname and path.
2. The HTML page: JSON-LD `JobPosting` data if present, otherwise visible text with scripts and styles removed.

Text under `MIN_USEFUL_CHARS` (200) is treated as a failure, which usually means the page is rendered by JavaScript. The user is then asked to paste the description. Text is capped at `MAX_CHARS` (30,000).

## Templates and personal content

- `backend/assets/resume.docx` and `resume1.docx`: resume templates. Only the SKILLS block changes.
- `backend/assets/cover_letter.docx`: cover letter template. It needs a `{{BODY}}` paragraph and the placeholders listed in the README. The assets folder is mounted into the container, so a restart picks up changes.
- `backend/app/constants/profile.py` and `cover_letter.py`: personal details and "about me" facts. The generator uses these; the model may only draw on them.

## Frontend

- `App.jsx`: two tabs (applications, documents). Holds the top-level state and the refresh after each change.
- `api.js`: one `request` helper for every call. It turns FastAPI `detail` values into thrown errors with readable text.
- `components/ApplicationTable`, `ApplicationForm`, `StatsBar`, `ConfirmDialog`: the tracker.
- `components/DocumentsPanel`, `DocumentDetails`: the generator, its batch form, the list (which refreshes while rows are `IN_PROGRESS`), and the detail view.

## Tests

`backend/tests/` runs against a temporary SQLite file set up in `conftest.py`. Each module covers one area: applications, batch, documents, linking, job fetch, LLM providers, resume template, seed. LibreOffice and all model providers are stubbed or disabled.