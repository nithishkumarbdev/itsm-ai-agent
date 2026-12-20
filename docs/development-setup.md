# Development setup

## Setup

Requires Python 3.11+ and a running PostgreSQL server.

Create two databases: one to run the app, and a separate one for the tests.
The test database name must end in `_test` because the tests drop and recreate its tables.

    createdb itsm
    createdb itsm_test

Install dependencies and configure:

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements-dev.txt
    cp .env.example .env      # then edit DATABASE_URL

## Create the schema and the first user

The schema is created **only by migrations**: the application and the scripts never create tables.

    alembic upgrade head
    python -m scripts.manage_users create --username YOU --role admin     # asks for the password without echoing it
    python -m scripts.seed_knowledge
    python -m scripts.index_knowledge                                     # calls the real embedding API (needs EMBEDDING_* settings)

There is no default account. Passwords need at least 12 characters. Other commands: `set-password`, `deactivate`, `activate`, `list` (see `python -m scripts.manage_users --help`).

## Run

    uvicorn app.main:app --reload

API docs: http://localhost:8000/docs (sign in through `POST /auth/login` first; see the quickstart in the [README](../README.md) for a curl sequence).
The dashboard (in `frontend/`):

    cd frontend
    npm install        # first time only: this creates frontend/package-lock.json, which you commit; afterwards use `npm ci`
    npm run dev        # http://localhost:5173, so set FRONTEND_ORIGIN=http://localhost:5173 in .env (the default)

The browser sends the session cookie to the API, so the dashboard and API must be reached as `localhost` (not `127.0.0.1`) on both ports.
Without HTTPS keep `SESSION_COOKIE_SECURE=false` (the default), or the browser never sends the cookie.

If the backend logs "database schema is at revision ... but the application expects ...", run `alembic upgrade head`.
