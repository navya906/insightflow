# InsightFlow AI

Upload one table (CSV or Excel), ask questions in plain English, get a report in which every number traces to a query. Build spec and plan: [CLAUDE.md](CLAUDE.md).

## Week 0 decisions (2026-12-14)

| Question | Decision | Notes |
|---|---|---|
| LLM provider and tiers | Gemini + OpenRouter | Fast and Mid tiers on the Gemini free tier (candidates: `gemini-3.1-flash-lite`, `gemini-3.6-flash`); Strong tier (Planner) on an OpenRouter model. Exact RPM/RPD per model come from the AI Studio dashboard; OpenRouter free models allow 50 requests/day (1,000 after buying 10 credits), 20 RPM. Exact model ids are pinned in config when the LLM wrapper is built (week 3). |
| Hosting | Render free (backend), Supabase free (Postgres + storage), static host (frontend) | Render: 512 MB RAM, 0.1 CPU, sleeps after 15 min idle (~1 min wake), disk wiped on restart. Supabase: 500 MB DB, 1 GB storage, pgvector (`vector` extension), pauses after 1 week idle. 20 MB upload cap stays until a memory test. |
| Datasets | Sample Superstore (retail), IBM HR Attrition (HR), a bank-transactions sample trimmed under 20 MB | Sources and licences recorded when the files are added in week 2. |
| Embedding model | Gemini embedding API (`gemini-embedding-001`, 768 dims via `output_dimensionality`) stored in pgvector | FAISS considered and rejected: it is an index, not an embedding model; its in-memory/local index would be lost on every Render restart and breaks "Postgres is the only durable store". Free-tier limits for the embedding model not confirmed; check the AI Studio dashboard. |

### Verified on 2026-12-14

- **LangGraph** 1.3.3 / `langgraph-checkpoint-postgres` 3.3.0 (docs): `interrupt()` needs a checkpointer and `thread_id`; resume with `Command(resume=...)` on the same thread. The interrupted node re-runs from its start, so code before `interrupt()` must be safe to repeat. Async saver: `from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver`; call `await saver.setup()` once; own connections need `autocommit=True` and `row_factory=dict_row`.
- **DuckDB** 2.0.1 (tested locally): `allowed_paths` cannot be passed to `connect(config=...)`; it must be `SET` after connect, before `SET enable_external_access=false`, then `SET lock_configuration=true`. After that: the allowed Parquet file reads; other files, `COPY ... TO` (even to the allowed file), `INSTALL`, and any `SET` are blocked. `con.interrupt()` from another thread cancels a running query within the timer and raises `duckdb.InterruptException`; the connection stays usable. No built-in statement timeout exists.
- **Python** 3.12 via `uv`; dependencies pinned in `uv.lock`.

## Run locally

```powershell
docker compose up -d --build
```

API on http://localhost:8000 (`GET /healthz`, `POST /datasets`). Tests against the compose Postgres:

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://insightflow:insightflow@localhost:5432/insightflow"; uv run pytest -q
```

## Deploy (Render + Supabase)

1. Supabase: create a project; in Storage create a private bucket `datasets`. Copy the **Session pooler** connection string (Render free has no IPv6, so not the direct one) and change its scheme to `postgresql+psycopg://`. Copy the project URL and the service-role key.
2. Render: New → Blueprint → this repo (uses `render.yaml`). Fill `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `CORS_ORIGIN`. Migrations run on every start.
3. Check `https://<service>.onrender.com/healthz`.

## Change log

- Week 0: decisions above; `uv` project with core dependencies locked; DuckDB sandbox and interrupt verified.
- Week 1: FastAPI skeleton, all tables via Alembic, upload → SHA-256 → Parquet → profile → schema card with cache layers 1–2, local/Supabase storage, Docker, CI, Render blueprint. Measured: re-uploading the same file returns `cached: true` (local Docker). Not yet deployed.
