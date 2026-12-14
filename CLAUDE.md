# InsightFlow AI

One user uploads one table (CSV or Excel, first sheet), asks questions in plain English, and gets a report in which **every number traces to a query**. Source of truth: "InsightFlow AI — Revised build spec and plan" (Himanshu Majithiya, 14 Dec 2026).

Out of scope for v1: joins across files, live database connections, accounts, billing, free-form Python.

## Hard rules (never break)

- **Numbers never come from LLM text.** The Report node writes placeholders like `{{f2.pct_change}}`; code fills them from stored query results. Target: 0 ungrounded numbers.
- **DuckDB answers every numeric question.** Only 4 nodes call an LLM: Supervisor, Planner, SQL Agent, Report. The Critic, charts, profiler, stats and RAG retrieval are plain code.
- **Every LLM output is parsed into a Pydantic model.** A parse failure counts as the one allowed retry.
- **SQL guard:** parse with `sqlglot`; one `SELECT` statement only; reject file and extension functions. Add a `LIMIT`.
- **DuckDB sandbox:** one read-only connection per run to one Parquet file; external access off; allowed paths limited to the dataset file; config locked; memory cap; 20 s timeout that interrupts the connection.
- **Postgres is the only durable store.** Local disk holds only re-fetchable copies of Parquet files from object storage.
- **One backend container + one Postgres.** No Redis, queue or separate vector service.
- **Never render raw HTML** from the model or the data; sanitise markdown.
- Keys only in environment variables. Random UUIDs for sessions, datasets and runs. CORS limited to the frontend origin.
- Data and documents go to the model inside clearly marked sections; all tools are read-only and scoped to one dataset.
- Hard caps: 1 retry per sub-task, 4 sub-tasks, 20 s per step.

## Architecture

React UI → FastAPI (input checks, per-IP rate limit, daily LLM budget) → cache layer → LangGraph graph (only on cache miss) → stores: DuckDB+Parquet, Postgres, object storage (Supabase Storage), LLM API (Gemini or OpenRouter, three tiers).

A cache hit returns without starting the graph. On a miss FastAPI starts one LangGraph run as a background task. Each finished node saves state (Postgres checkpointer) and writes an event to the `events` table **before** the browser sees it; the SSE stream reads from that table.

### Graph nodes

| Node | Built as | Model tier | Output |
|---|---|---|---|
| Supervisor | LLM router | Fast | Route `metadata` / `simple` / `investigation`, or a clarifying question |
| Planner | LLM | Strong | 2–4 independent sub-tasks (validated JSON) |
| SQL Agent | LLM, parallel | Mid | SQL, rows, one-line finding (relevant columns only as input) |
| Report | LLM | Mid | Narrative with number placeholders |
| Profiler | Code | — | Profile JSON + schema card |
| Stats toolbox | Code | — | 5 fixed functions: growth rate, correlation, significance test, contribution split (spec names only 4; 5th TBD) |
| Charts | Code (rules) | — | Plotly JSON |
| Critic | Code; fast LLM only to word a failure | Fast | Pass, or a named error for one retry |
| RAG retrieval | Code | — | Top 3–5 chunks with source; runs only if a document was uploaded |

### Request flow

1. API checks the answer cache (layer 5); exact hit returns at once.
2. Supervisor picks a route. Unclear question → graph pauses (interrupt) with a clarifying question; resumes on `POST /runs/{id}/clarify`. **Pause only in the Supervisor**, never inside parallel branches.
3. `metadata` route: answer from the profile, end.
4. `simple`: one SQL Agent.
5. `investigation`: RAG (if docs) → Planner → one SQL Agent per sub-task in parallel. De-duplicate sub-tasks with the same canonical SQL; compute the overall total once per run.
6. Critic checks each finding; a failed sub-task retries once on its own; a second failure is reported as unanswered.
7. Chart rules → Report → code fills numbers → save to answer cache → final event.

Run status: `answered`, `needs_clarification`, `unanswered`, `failed`.

### Critic checks

1. Query ran and returned ≥1 row.
2. Segment values add up to the overall total (small tolerance).
3. Result dates fall inside the dataset's date range.
4. Columns used are not mostly null.
5. Row count and value sizes plausible against the profile.
6. Every number in the report maps to a stored query result.

It cannot catch a valid query that answers a different question; report the catch rate as measured.

## Caching (6 layers)

All entries in Postgres table `cache_entries` with a small in-memory cache in front.

| # | Layer | Key | Stores | Week |
|---|---|---|---|---|
| 1 | Dataset | SHA-256 of file bytes | Parquet + profile JSON | 1 |
| 2 | Schema card | Dataset hash | Prompt-ready columns, types, samples, date ranges | 1 |
| 3 | LLM response (eval/dev only) | Model, prompt, params | Raw response on disk | 2 |
| 4 | SQL result | Dataset hash + `sqlglot` canonical SQL | Capped rows | 4 |
| 5 | Answer (exact) | Dataset hash, normalised question, prompt version, model | Report, charts, trace | 6 |
| 6 | Question-to-SQL (similar) | Dataset hash + question embedding | Validated SQL (re-run) | 6 |

Correctness rules:
- Every key includes the dataset hash and a prompt version.
- Only Critic-passed results are written to layers 5 and 6.
- A layer-6 hit must also match every number and date word in the question ("Q3" ≠ "Q4"). Similarity threshold starts at 0.95, tuned on the eval set. False hits target: 0.
- Cache entries are deleted with their dataset after 24 hours.
- Every step records `cache_hit`; report cold and warm latency separately.
- Layers 5 and 6 are **off** for ablation configs A–D.

## Data model (Postgres, SQLAlchemy + Alembic)

- `datasets`: id, session_id, file_hash, storage_key, row_count, profile (JSON), schema_card, expires_at
- `chunks`: id, dataset_id, text, embedding (pgvector), search text (full-text)
- `runs`: id, dataset_id, thread_id, question, route, status, report_md, charts (JSON), total_ms, total_tokens, cache_hit
- `steps`: id, run_id, node, started_at, ended_at, model, tokens_in, tokens_out, sql, cache_hit, error
- `events`: id, run_id, seq, type, payload (JSON), created_at
- `cache_entries`: kind, key, dataset_hash, value (JSON), hits, created_at
- `eval_results`: id, config_name, question_id, run_no, correct, latency_ms, cost, cache_hit, failure_cause
- Checkpoint tables: created by the LangGraph Postgres checkpointer's setup step.

Graph state (one TypedDict): `question`, `dataset_hash`, `schema_card`, `route`, `rag_context`, `plan`, `findings` (list, appended by parallel branches via a reducer), `verdict`, `charts`, `report`, `cache_hits`, `errors`.

Run durability: run id = LangGraph `thread_id`. On startup, runs left `running` are resumed from their checkpoint or marked failed with a clear message.

## API

| Endpoint | Purpose |
|---|---|
| `POST /datasets` | Upload; returns dataset id + profile (cached if same file) |
| `POST /datasets/{id}/documents` | Optional data dictionary / PDF for RAG |
| `DELETE /datasets/{id}` | Remove dataset, files and cache entries |
| `POST /runs` | Start a question; returns run id, or the cached answer |
| `GET /runs/{id}/events` | SSE from `events`; reconnect resumes from last seen seq |
| `GET /runs/{id}` | Report, charts, SQL, step trace |
| `POST /runs/{id}/clarify` | Answer a clarifying question, resume the graph |
| `GET /healthz` | Liveness |

Input limits: one data file per session, 20 MB to start (raised only after a memory test), row/column caps; question length cap; clarify only on a paused run; session id issued by the server only. When the daily LLM budget is spent, serve cached answers only.

## Tech stack

Python ≥3.12, `uv` with lock file, FastAPI, Pydantic v2, LangGraph + Postgres checkpointer, one LLM wrapper `llm.py` (tiers, retries, token counts), DuckDB over Parquet, `sqlglot`, PostgreSQL (Supabase) + SQLAlchemy + Alembic, pgvector + Postgres full-text search, Supabase Storage (S3-compatible), React + Vite + Tailwind + Plotly (TypeScript), own `steps` table for tracing (Langfuse/LangSmith optional), pytest + ruff + mypy + GitHub Actions, Docker + docker-compose. Versions pinned in week 0. Qdrant may replace pgvector behind the same retrieval interface.

## Evaluation

- The test set exists before any agent does. Harness: `eval/run.py` over `questions.jsonl`, runs a named configuration and writes to `eval_results`.
- 3 public single-table datasets from different domains. 30 questions by week 2 (20 simple, 10 investigation), 60 by week 7 (40/20), each tagged easy/medium/hard. Plus 20 RAG-only questions.
- Gold: hand-written SQL and checked result per simple question. Investigation rubric (3 points): correct top driver segment, correct direction of change, all figures traceable.
- Match rule: compare result sets ignoring row order and column names; numbers equal within a relative tolerance set in week 2.
- 3 runs per configuration; report mean, min and max. Differences under ~5 points are noise.
- Metrics: execution accuracy (also per difficulty tag), p50/p95 latency (overall, per node, cold vs warm), LLM calls/tokens/cost per question, Critic catch rate, ungrounded numbers (0), cache hit rate per layer, false cache hits (0), retrieval recall@5.
- Ablations: A single agent all tools · B multi-agent sequential · C multi-agent parallel with router · D = C + RAG · E = C + caches, second pass. A beating C is a valid result; report as measured.
- Tag every failure: wrong column, date ambiguity, wrong aggregation, wrong filter, timeout. Top 3 causes + fixes go in the README.

## Build plan (12 weeks + week 0, 10–12 h/week)

| Week | Build | Done when |
|---|---|---|
| 0 | Learn basics; choose model tiers, 3 datasets, hosting; check free-tier limits; verify items below | Decisions in README; pinned lock file (**G0**) |
| 1 | Repo, uv, FastAPI skeleton, Docker, CI, Alembic tables; upload → hash → Parquet → profile → schema card (layers 1–2); object storage; first deploy | Live `POST /datasets`; same file again returns from cache |
| 2 | 30 questions + gold SQL; eval harness; match rule; layer 3 | One command prints accuracy/latency table; gold SQL scores 100% |
| 3 | Single-agent NL-to-SQL in LangGraph; SQL guard; DuckDB sandbox + timeout; Pydantic outputs; one retry | Config A measured over 3 runs; SQL guard unit-tested (**G1**) |
| 4 | Step tracing; `events`; hard caps; Critic; report placeholders; layer 4 | Every figure links to its query; ungrounded = 0 |
| 5 | Postgres checkpointer; background runs; SSE from `events`; clarify pause/resume | Killing the server mid-run → resumed or cleanly failed; clarify works |
| 6 | Supervisor 3 routes; model tiers; layers 5–6; cache metrics | p50 drop measured; cold/warm reported; false hits = 0 |
| 7 | Planner; parallel SQL Agents; sub-task de-dup; 60 questions | Ablation table has A, B, C, E (**G2**) |
| 8 | Stats toolbox; driver analysis; rule-based charts | "Why did revenue drop" → segment + volume-vs-value split; toolbox unit-tested |
| 9 | React UI 1: upload, profile view, chat, live stages | Simple question runs end to end in browser |
| 10 | React UI 2: report + charts, SQL/trace view, clarify dialog, error states, markdown sanitising | Full investigation on deployed URL (**G3**) |
| 11 | RAG: ingest, chunk, embed, hybrid search in pgvector, optional rerank; 20 RAG questions | Recall@5 measured; config D in table |
| 12 | Rate limits; daily LLM budget; 24 h cleanup job; README (diagram, results, failure analysis); 2-min demo video | A stranger can open the link and run a question (**G4**) |

**Definition of done, every week:** tests, lint (ruff) and types (mypy) pass in CI; main is deployed and `/healthz` is green; eval harness re-run and results table updated; one README change-log line on what changed and what was measured.

**If time runs short, cut in this order:** reranker → layer 6 → Langfuse → UI trace view → demo video polish. **Never cut:** the eval set, the safety layer, run durability, cache layers 1–5.

## Verify against current docs before use (week 0)

Results are in README "Verified on 2026-12-14". Key coding facts: DuckDB `allowed_paths` must be `SET` after connect (not via `connect(config=)`), then `enable_external_access=false`, then `lock_configuration=true`; timeout = `con.interrupt()` from a timer thread → `duckdb.InterruptException`. An interrupted LangGraph node re-runs from its start.

Original list:
- LangGraph `interrupt` needs a checkpointer + `thread_id`; resume with `Command` carrying the answer.
- Postgres checkpointer package name, table setup step, async variant for FastAPI.
- Interrupt behaviour with parallel branches (design avoids it: pause only in Supervisor).
- DuckDB sandbox setting names and order (read-only, external access, allowed paths, config lock).
- DuckDB query timeout: no built-in statement timeout confirmed; confirm the Python call that interrupts a running query from another thread.
- Provider prompt-prefix discounts and minimum size; free-tier RPM/RPD per tier; host memory and request-time limits.

## Open questions (week 0)

All answered; see README "Week 0 decisions": Gemini (Fast, Mid) + OpenRouter (Strong); Superstore, IBM HR Attrition, bank transactions; Render free + Supabase free; `gemini-embedding-001` at 768 dims in pgvector.

## Status

Current state lives in [progress.md](progress.md), not here.
- At the start of every session, read `progress.md` before planning any work.
- After finishing a piece of work (a week's item, a gate, a merge), update `progress.md`: gate and week status, Done, Open, Next, and the "Last updated" date.

Dev notes: on Windows, psycopg async needs a SelectorEventLoop (handled in `migrations/env.py` and `tests/conftest.py`). Set `UV_LINK_MODE=copy` to silence uv hardlink warnings.

## Model routing
The main session plans, decides and reviews.
- Delegate well-defined coding tasks to `implementer`.
- Delegate web fetching, doc lookups and file searches to `scraper`.
- Do small edits (a few lines) yourself; do not delegate them.
- Keep every brief to a subagent short and specific, and ask for short reports.
- Review each subagent report before moving on. Ask me if requirements are unclear.
