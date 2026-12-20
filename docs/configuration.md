# Configuration

Every setting is an environment variable. The backend reads them (and a `.env` file in the working directory) through
`app/core/config.py`; copy `.env.example` to `.env` to start. **Never commit `.env`**, and never put a real secret in an
example file, a Dockerfile, a workflow or the frontend. Variables marked secret are masked by the settings class, so they
do not appear in logs or error messages.

## Backend settings (`app/core/config.py`)

| Variable | Purpose | Required | Default | Type |
|---|---|---|---|---|
| `APP_NAME` | Title shown in the generated API documentation (`/docs`). | Optional | `'ITSM AI Agent'` | `str` |
| `DATABASE_URL` | SQLAlchemy URL of the PostgreSQL database, driver `psycopg` (`postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME`). | **Required** | `none (required)` | `str` |
| `LLM_PROVIDER` | Provider used for classification and resolution. Only `anthropic` exists. | Optional | `'anthropic'` | `Literal['anthropic']` |
| `LLM_MODEL` | Model name. Unset: classification and resolution fail safely and the ticket goes to `awaiting_human`. | Optional to start; needed for real AI use | `unset` | `str \| None` |
| `LLM_API_KEY` | Provider API key (a secret). Unset: same fail-safe as above. | Optional to start; needed for real AI use | `unset` | `SecretStr \| None` (secret) |
| `LLM_TIMEOUT_SECONDS` | Per-request timeout for the LLM. | Optional | `30.0` | `float` |
| `LLM_MAX_RETRIES` | How often the SDK retries transient errors (429, 5xx, connection). | Optional | `1` | `int` |
| `EMBEDDING_PROVIDER` | Embedding provider. Only `openai` exists: any service with an OpenAI-style `POST /embeddings` endpoint. | Optional | `'openai'` | `Literal['openai']` |
| `EMBEDDING_MODEL` | Embedding model name. Unset: indexing and retrieval fail safely, never returning made-up results. | Optional to start; needed for real AI use | `unset` | `str \| None` |
| `EMBEDDING_API_KEY` | Embedding provider key (a secret). | Optional to start; needed for real AI use | `unset` | `SecretStr \| None` (secret) |
| `EMBEDDING_BASE_URL` | Base URL of the embeddings service. | Optional | `'https://api.openai.com/v1'` | `str` |
| `EMBEDDING_DIMENSION` | Vector size. Must equal the model's output size; an index built with another model or size is refused (`index_incompatible`). | Optional | `1536` | `int` |
| `EMBEDDING_TIMEOUT_SECONDS` | Per-request timeout for the embedding service. | Optional | `30.0` | `float` |
| `INTEGRATION_API_KEY` | Shared secret the `/integrations/*` endpoints require in the `X-Integration-Key` header (a secret). Unset: those endpoints answer 503 and never open. | Optional | `unset` | `SecretStr \| None` (secret) |
| `FRONTEND_ORIGIN` | The single browser origin allowed by CORS. Not a secret. | Optional | `'http://localhost:5173'` | `str` |
| `SESSION_COOKIE_SECURE` | Mark the session cookie `Secure` (sent only over TLS). `true` whenever the dashboard is served over HTTPS; plain-HTTP localhost needs `false`, or the browser never sends the cookie. | Optional | `False` | `bool` |
| `SESSION_TTL_HOURS` | Absolute lifetime of a login (1 to 72 hours); a new sign-in is required afterwards. | Optional | `8` | `int` |
| `RETRIEVAL_TOP_K` | Most chunks returned per search (1 to 20). | Optional | `5` | `int` |
| `RETRIEVAL_MIN_SCORE` | Minimum cosine similarity (0 to 1) for a chunk to count as relevant. A starting value for `text-embedding-3-small`, **not validated**: tune it with real data. | Optional | `0.3` | `float` |

Used by: the FastAPI backend and the scripts in `scripts/`. A missing AI key never stops the application from starting: the
AI steps fail safely and a person handles the ticket.

## Migrations

| Variable | Purpose |
|---|---|
| `ALEMBIC_DATABASE_URL` | Optional. Makes `alembic` use this database instead of `DATABASE_URL` (for example to rehearse a migration on a copy). Nothing else reads it. |

`DATABASE_URL` is still required by anything that imports the settings, `alembic` included.

## Tests and evaluation

| Variable | Purpose |
|---|---|
| `TEST_DATABASE_URL` | PostgreSQL database the test suite uses. Its name must end in `_test`: the tests drop and recreate its tables. Read by `tests/conftest.py`, not by the application. |

The suite never calls a real AI provider: it uses a mock LLM and a mock embedder.

## Frontend (build time)

| Variable | Purpose | Default |
|---|---|---|
| `VITE_API_BASE_URL` | Address **the browser** uses to reach the API. Compiled into the public bundle, so never put a secret in it. In Docker it is a build argument. | `http://localhost:8000` |

## Docker Compose (`.env`, read by `compose.yaml`)

Compose builds `DATABASE_URL`, `FRONTEND_ORIGIN` and the dashboard's API address itself from the values below, and passes each service
only the variables it needs: n8n never receives the database password, and the backend never receives `N8N_ENCRYPTION_KEY`.

| Variable | Purpose | Required | Default |
|---|---|---|---|
| `POSTGRES_PASSWORD` | Database password (letters and digits only: it is placed inside a URL). | **Required** | none |
| `POSTGRES_DB`, `POSTGRES_USER` | Database name and account. | Optional | `itsm`, `itsm` |
| `N8N_ENCRYPTION_KEY` | Encrypts credentials stored in n8n. Keep it and back it up: without it saved credentials cannot be decrypted. | **Required** | none |
| `INTEGRATION_API_KEY` | See above; also the value of the n8n credential "ITSM Integration Key". | Optional (endpoints disabled without it) | unset |
| `SESSION_COOKIE_SECURE`, `SESSION_TTL_HOURS` | Passed to the backend (see above). | Optional | `false`, `8` |
| `BACKEND_PORT`, `FRONTEND_PORT`, `N8N_PORT` | Host ports, published on `127.0.0.1` only. | Optional | `8000`, `3000`, `5678` |
| `TZ` | Time zone for n8n. | Optional | `UTC` |
| `POSTGRES_IMAGE`, `N8N_IMAGE_TAG` | Image versions. Do not change the PostgreSQL major version without a dump and restore. | Optional | `postgres:16-alpine`, `1.78.1` |
| All backend settings above | Passed through to the backend container (`LLM_*`, `EMBEDDING_*`, `RETRIEVAL_*`). | Optional | as above |

Set by `compose.yaml` for n8n (not in `.env`): `WEBHOOK_URL`, `N8N_HOST`, `N8N_PORT`, `N8N_PROTOCOL`, and `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`: the workflows read **no** environment
variable, so nothing but n8n itself sees these. The Slack bot token and the two Header Auth keys are n8n credentials, not environment variables (see [n8n integrations](n8n-integrations.md)).

## AWS (planned, not deployed)

| Where | Name | Purpose |
|---|---|---|
| SSM Parameter Store | `/itsm-ai-agent/POSTGRES_PASSWORD`, `/N8N_ENCRYPTION_KEY`, `/INTEGRATION_API_KEY`, `/LLM_API_KEY`, `/EMBEDDING_API_KEY` | Secrets, one `SecureString` each, read by the instance at deploy time. |
| SSM Parameter Store | `/itsm-ai-agent/LLM_MODEL`, `/EMBEDDING_MODEL` | Settings. |
| GitHub repository variables | `AWS_REGION`, `AWS_ROLE_ARN`, `INSTANCE_ID`, `BACKUP_BUCKET` | Non-secret identifiers used by the deploy workflow. |

See [AWS deployment](aws-deployment.md) for the CloudFormation parameters.
