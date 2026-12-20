# Operations dashboard

An internal operator interface (React + TypeScript + Vite) in `frontend/`. It shows what the
pipeline decided for each ticket; the backend remains the source of truth and the dashboard never
makes a decision itself.

    Dashboard (browser)  ->  FastAPI backend  ->  AI automation pipeline

Run it (backend already running on port 8000):

    cd frontend
    npm install        # first time only: this creates frontend/package-lock.json, which you commit; afterwards use `npm ci`
    cp .env.example .env.local     # only needed if the backend is not at http://localhost:8000
    npm run dev                    # http://localhost:5173
    npm test

**Configuration.** `VITE_API_BASE_URL` is the only setting. Vite bakes it into the public browser
bundle, so never put a secret in it. On the backend, `FRONTEND_ORIGIN` (default
`http://localhost:5173`) is the single origin allowed by CORS.

**Pages.** Overview (counts from `GET /tickets/stats` plus recent tickets), Tickets (server-side
filter, title search, sort and pagination), Ticket Detail (request, classification, routing,
retrieved knowledge with on-demand section text, AI suggested resolution, guardrails, executed
actions, audit timeline), Knowledge Base (list, activate/deactivate), Evaluation (the last report
written by `python -m scripts.run_evaluation`; nothing is computed in the browser).

**Operator actions.** Process ticket, Escalate, Mark resolved, Close. Each is a request to the
backend, which validates it against the lifecycle; a refused move is shown with the backend's own
reason, and the ticket and audit trail are refetched after every action. There is no way to skip
guardrails or force a resolution from the UI.

**Backend additions for the dashboard.** `GET /tickets` filters (status, priority, category,
assigned_team, guardrail_status), `q` title search, `sort_by`/`sort_dir`, and now returns
`{items, total, limit, offset}` instead of a bare list. New: `GET /tickets/stats`,
`GET /knowledge/chunks/{id}`, `GET /evaluation/latest`.

**Limits to know.** The dashboard requires a sign-in (see [Security and privacy](security-and-privacy.md)); it has no user-management screen (administrators use `python -m scripts.manage_users`) and no UI for running tools (the API route exists). The overview shows no automation rate, because no phase measures one yet. Tickets store references to retrieved chunks, not their text, so a source's text is fetched on demand and may no longer exist if its document was re-indexed. `frontend/src/types/api.ts` mirrors
the backend schemas by hand and must be updated when they change.