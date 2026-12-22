# Application Manager

Track your job applications: company, role, status (Wishlist → Applied → Interview → Offer / Rejected / Withdrawn), dates, job links and notes.

| Layer    | Tech                                  | Port (host)           |
|----------|---------------------------------------|-----------------------|
| Frontend | React 19 + Vite, served by nginx      | `80` (`FRONTEND_PORT`)   |
| Backend  | Python 3.12, FastAPI, SQLAlchemy      | `8001` (`BACKEND_PORT`)|
| Database | MySQL 8.4                             | `3306` (`MYSQL_PORT`)    |

Only Docker is needed to run the whole stack.

## Run everything with Docker Compose

```bash
cd ApplicationManager
docker compose up --build
```

Then open http://localhost.

- The `mysql` service starts first and the compose healthcheck waits until it accepts connections.
- The `backend` service creates the `applications` table on startup (it also retries while MySQL is warming up).
- The `frontend` nginx container serves the React build and forwards `/api/*` to the backend, so the browser only talks to one origin.

To stop: `docker compose down`. To also delete the stored data: `docker compose down -v`.

### Configuration

The defaults work without any setup. To override them, copy the template and edit the values:

```bash
cp .env.example .env
```

| Variable              | Default               | Purpose                                  |
|-----------------------|-----------------------|------------------------------------------|
| `MYSQL_ROOT_PASSWORD` | `rootpassword`        | MySQL root password                      |
| `MYSQL_DATABASE`      | `application_manager` | Database name                            |
| `MYSQL_USER`          | `app`                 | Application database user                |
| `MYSQL_PASSWORD`      | `apppassword`         | Application database password            |
| `MYSQL_PORT`          | `3306`                | Host port for MySQL                      |
| `BACKEND_PORT`        | `8001`                | Host port for the API                    |
| `FRONTEND_PORT`       | `80`                  | Host port for the web app                |
| `GOOGLE_API_KEY`      | *(empty)*             | Required for resume/cover letter generation (Gemini API key) |
| `GEMINI_MODEL`        | `gemini-3.5-flash`    | Gemini model used for generation         |
| `OLLAMA_URL`          | `http://host.docker.internal:11434` | Ollama server on your machine (used from inside Docker) |
| `OLLAMA_MODEL`        | `Qwen3-Coder:latest`  | Local Ollama model, the last fallback. Set empty to turn off |

An empty value in `.env` falls back to the default. Change the passwords before using this beyond your own machine.

## Resume and cover letter generator

Open the **Resume & cover letter** tab, paste a job posting URL and click **Generate** (about 20–40 seconds).

1. The backend fetches the posting. If the page is rendered by JavaScript, tick *paste the job description instead* and paste the text.
2. One Gemini API call extracts the keywords from the posting and drafts the tailored text.
3. The skills section of the base resume (`backend/app/constants/resume.py`) gets every keyword added. Keywords that do not fit a category go under "Additional Keywords".
4. The cover letter (`backend/app/constants/cover_letter.py` supplies the "about me" facts) uses the keywords. Any keyword it misses is listed in a closing sentence.
5. Both are rendered to PDF and stored in MySQL with the job URL. The list shows them with download buttons.

Providers are tried in order: Gemini, then Groq, then Ollama (a local model, the last fallback). Ollama must be running on your machine with the model pulled (`ollama pull Qwen3-Coder:latest` if it isn't listed by `ollama list`).

The backend reads `GOOGLE_API_KEY` from the environment. Docker Compose passes it through from your shell, so export it (or add it to `.env`) before `docker compose up`. Without it, generation returns 503 with a clear message.

The model only describes experience listed in the constant files. Review each generated document before you send it.

## Templates and personal details

- **`backend/assets/resume.docx`**: your resume. Each `Label: items` line under the SKILLS heading is a skills category. Keywords from each job are added to the matching line, and keywords that fit no line go on an "Additional Keywords" line. Nothing else in the resume changes. Replace this file to change your resume; the assets folder is mounted into the backend container, so a restart picks up the change.
- **`backend/assets/cover_letter.docx`**: the cover letter template. It must contain a `{{BODY}}` paragraph on its own line. The other placeholders are `{{FULL_NAME}}`, `{{FIRST_NAME}}`, `{{LAST_NAME}}`, `{{EMAIL}}`, `{{PHONE}}`, `{{ADDRESS}}`, `{{LINKEDIN}}`, `{{GITHUB}}`, `{{COMPANY}}`, `{{JOB_TITLE}}` and `{{DATE}}`. A placeholder with no value causes an error.
- **`backend/app/constants/profile.py`**: your personal details, used for the placeholders.
- **`backend/app/constants/cover_letter.py`**: facts the model may use when writing the cover letter body.

PDFs are made from the edited `.docx` files with LibreOffice, which is installed in the backend image.

## API

Interactive docs (Swagger UI) are at http://localhost:8001/docs when the stack is running.

| Method   | Path                              | Description                                              |
|----------|-----------------------------------|----------------------------------------------------------|
| `GET`    | `/api/health`                     | Liveness check, also pings the database                  |
| `GET`    | `/api/applications`               | List. Optional `status=` and `q=` (company/role search)  |
| `POST`   | `/api/applications`               | Create (`201`)                                           |
| `GET`    | `/api/applications/{id}`          | Get one                                                  |
| `PUT`    | `/api/applications/{id}`          | Partial update (only sent fields change)                 |
| `DELETE` | `/api/applications/{id}`          | Delete (`204`)                                           |
| `GET`    | `/api/applications/stats`         | Totals per status                                        |
| `POST`   | `/api/documents`                  | Generate resume + cover letter from `job_url` (optional `job_description`) |
| `GET`    | `/api/documents`                  | List generated document sets                             |
| `GET`    | `/api/documents/{id}/resume.pdf`  | Download the tailored resume                             |
| `GET`    | `/api/documents/{id}/cover-letter.pdf` | Download the cover letter                           |
| `DELETE` | `/api/documents/{id}`             | Delete a document set                                    |

Example:

```bash
curl -X POST http://localhost:8001/api/applications \
  -H 'Content-Type: application/json' \
  -d '{"company":"Acme","role_title":"ML Engineer","status":"Applied","applied_on":"2026-12-17"}'
```

## Project layout

```
ApplicationManager/
├── docker-compose.yml      # mysql + backend + frontend
├── .env.example            # optional overrides (copy to .env)
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml      # dependencies (managed with uv)
│   ├── uv.lock             # exact resolved versions, commit this
│   ├── pytest.ini
│   ├── app/
│   │   ├── main.py         # FastAPI app, CORS, health check, startup
│   │   ├── routes.py       # /api/applications endpoints
│   │   ├── models.py       # SQLAlchemy model
│   │   ├── schemas.py      # Pydantic request/response models
│   │   ├── database.py     # engine, sessions, table creation with retry
│   │   └── config.py       # environment-based settings
│   └── tests/              # pytest suite (runs against SQLite)
└── frontend/
    ├── Dockerfile          # build with node, serve with nginx
    ├── nginx.conf         # static files + /api proxy
    ├── vite.config.js     # dev server with /api proxy
    └── src/
        ├── App.jsx
        ├── api.js
        ├── components/    # StatsBar, ApplicationTable, ApplicationForm
        └── styles.css
```

## Local development (without Docker for the app)

Run only MySQL in Docker, then run the API and the dev server on your machine.

```bash
docker compose up -d mysql

# Backend
cd backend
uv sync                      # creates .venv from uv.lock
MYSQL_HOST=127.0.0.1 MYSQL_PORT=3306 uv run uvicorn app.main:app --reload --port 8001

# Frontend (new terminal)
cd frontend
npm install
npm run dev          # http://localhost:5173, /api is proxied to localhost:8001
```

### Tests

The backend tests use a temporary SQLite database, so no MySQL is needed:

```bash
cd backend
uv run pytest
```

### Backend dependencies (uv)

Dependencies are declared in `backend/pyproject.toml` and locked in `backend/uv.lock`.

- Add a runtime package: `uv add <package>`
- Add a dev-only package: `uv add --dev <package>`
- Upgrade everything within the constraints: `uv lock --upgrade`, then `uv sync`

The Docker image installs from `uv.lock` with `uv sync --locked`, so `docker compose up --build` uses the same versions you test with. Commit both `pyproject.toml` and `uv.lock`.
