# Progress

Plan: [CLAUDE.md](CLAUDE.md) · Decisions and verified facts: [README.md](README.md)

Last updated: 2026-12-15

## Gates

| Gate | Passed when | Status |
|---|---|---|
| G0 | Models, datasets, hosting chosen; versions pinned | Passed 2026-12-14 |
| G1 | Config A measured over 3 runs on a deployed app | Not started (week 3) |
| G2 | Configs B, C, E in ablation table; killed run recovers | Not started |
| G3 | Full investigation in the browser on the public URL | Not started |
| G4 | A stranger can upload a file and get a correct report | Not started |

## Weeks

| Week | Status | Merged |
|---|---|---|
| 0 Preparation | Done | navya906/insightflow#1 |
| 1 Skeleton, upload, cache layers 1–2, first deploy | Code done; deploy pending | navya906/insightflow#1 |
| 2 Questions, eval harness, match rule, cache layer 3 | Harness done; datasets and questions pending | navya906/insightflow#2 |
| 3–12 | Not started | — |

## Done

**Week 0**
- Decisions: Gemini (Fast, Mid) + OpenRouter (Strong); Render free + Supabase free; Superstore, IBM HR Attrition, bank transactions; `gemini-embedding-001` (768 dims) in pgvector. FAISS rejected.
- Verified LangGraph interrupt/checkpointer facts; tested DuckDB sandbox (`allowed_paths` must be `SET` after connect) and `con.interrupt()` timeout.
- `uv` project on Python 3.12, dependencies locked.

**Week 1**
- FastAPI: `GET /healthz`, `POST /datasets` (SHA-256 → Parquet → profile → schema card), server-issued session cookie.
- Cache layers 1–2: same file reuses Parquet, profile and schema card.
- All spec tables + pgvector via an explicit Alembic migration.
- Local and Supabase object storage.
- Dockerfile, docker-compose, GitHub Actions CI, `render.yaml`.
- Verified in local Docker: second upload of the same file returns `cached: true`.

**Week 2 (partial)**
- `llm.py`: one wrapper over Gemini/OpenRouter, tiers, schema-validated output, retries, disk response cache (layer 3).
- `eval/match.py`: match rule (row and column order ignored, 1e-4 relative tolerance).
- `eval/run.py`: harness with the `gold` configuration; prints accuracy mean/min/max, p50/p95, per-difficulty accuracy; writes `eval_results`.
- Smoke run: gold 100% over 2 runs.

Tests: 14 passing; ruff and mypy clean; CI green on main.

## Open

- [ ] Datasets in `eval/datasets/` (`superstore.csv`, `hr_attrition.csv`, `bank_transactions.csv`) — user downloading from Kaggle
- [ ] 30 questions (20 simple, 10 investigation) with gold SQL in `eval/questions.jsonl`; gold scores 100%
- [ ] First deploy: Supabase project + `datasets` bucket, Render blueprint (steps in README)
- [ ] Gemini and OpenRouter API keys; first live LLM call
- [ ] Bump `actions/checkout` and `astral-sh/setup-uv` off Node 20 (CI warning)

## Next

Finish week 2 (datasets, questions, gold run), then week 3: single-agent NL-to-SQL in LangGraph, SQL guard, DuckDB sandbox and timeout, configuration A over 3 runs (G1).
