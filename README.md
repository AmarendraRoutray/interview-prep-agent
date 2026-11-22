# Interview Prep and Job Application Agent

An AI agent that analyzes job descriptions, compares them with your resume, tailors your
applications and runs mock interviews. Built with Django, DRF and PostgreSQL (pgvector).

**Status:** Week 1, Day 1-2 (project foundation and data models).

## Stack
Django 5.2, DRF, PostgreSQL + pgvector (Docker), pytest, ruff, GitHub Actions.
LLM provider is switchable between Gemini (free tier) and Ollama (local); added on Day 3.

## Setup

```bash
# 1. Python environment
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# 2. Environment file
cp .env.example .env        # then set DJANGO_SECRET_KEY

# 3. Database
docker compose up -d db

# 4. Migrate and run
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Check it works: http://127.0.0.1:8000/api/health/ should return `{"status": "ok"}`,
and http://127.0.0.1:8000/admin/ lets you inspect all models.

## Tests and linting

```bash
pytest
ruff check .
```

Tests run against whatever `DATABASE_URL` points to. Use
`DATABASE_URL=sqlite:///db.sqlite3 pytest` if Docker is not running.

## Project layout

| App | Responsibility |
|---|---|
| `accounts` | Custom user model |
| `resumes` | Resume model (raw text and parsed JSON) |
| `jobs` | Job descriptions, applications, gap reports |
| `agent` | LLM call logging now; LLM client, prompts and agent logic from Day 3 |

## Data model

- `Resume` belongs to a user, with `raw_text` and `parsed_json`.
- `JobDescription` belongs to a user, with `raw_text` and `analysis_json`.
- `Application` links a user, a JD and an optional resume, with a status.
- `GapReport` belongs to an application; many reports allowed, each tagged with model and prompt version.
- `LLMCallLog` records purpose, model, tokens, latency, estimated cost and success for every LLM call.
