"""Eval harness: run a named configuration over eval/questions.jsonl and print accuracy and latency.

    uv run python eval/run.py --config gold --runs 3
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

sys.path.insert(0, str(Path(__file__).parent))
from match import results_match  # noqa: E402

from insightflow import ingest  # noqa: E402

EVAL_DIR = Path(__file__).parent
DATASETS = EVAL_DIR / "datasets"


@dataclass
class Answer:
    rows: list[tuple[Any, ...]]
    llm_calls: int = 0
    tokens: int = 0
    cache_hit: bool = False


@dataclass
class Result:
    qid: str
    difficulty: str
    run_no: int
    correct: bool
    latency_ms: int
    cache_hit: bool = False
    failure_cause: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def parquet_for(dataset: str) -> str:
    """CSV/XLSX in eval/datasets -> Parquet through the app's own loader, cached next to it."""
    out = DATASETS / f"{dataset}.parquet"
    if not out.exists():
        src = next(p for p in DATASETS.glob(f"{dataset}.*") if p.suffix in (".csv", ".xlsx"))
        out.write_bytes(ingest.to_parquet_bytes(ingest.load_table(src.read_bytes(), src.name)))
    return str(out)


def run_sql(parquet: str, sql: str) -> list[tuple[Any, ...]]:
    con = duckdb.connect()
    try:
        con.execute(f"CREATE VIEW data AS SELECT * FROM read_parquet('{parquet}')")
        return con.execute(sql).fetchall()
    finally:
        con.close()


async def gold(q: dict[str, Any], parquet: str) -> Answer:
    return Answer(rows=run_sql(parquet, q["gold_sql"]))


CONFIGS: dict[str, Callable[[dict[str, Any], str], Awaitable[Answer]]] = {"gold": gold}


async def evaluate(config: str, questions: list[dict[str, Any]], runs: int) -> list[Result]:
    fn = CONFIGS[config]
    results: list[Result] = []
    for run_no in range(1, runs + 1):
        for q in questions:
            parquet = parquet_for(q["dataset"])
            expected = run_sql(parquet, q["gold_sql"])
            t = time.perf_counter()
            try:
                ans = await fn(q, parquet)
                ok, cause, hit = results_match(expected, ans.rows), None, ans.cache_hit
                if not ok:
                    cause = "wrong_result"
            except Exception as e:  # a failed question is a result, not a crash
                ok, cause, hit = False, f"error: {type(e).__name__}: {e}"[:200], False
            ms = int((time.perf_counter() - t) * 1000)
            results.append(Result(q["id"], q["difficulty"], run_no, ok, ms, hit, cause))
    return results


def pct(xs: list[bool]) -> float:
    return 100 * sum(xs) / len(xs) if xs else 0.0


def report(config: str, results: list[Result]) -> str:
    by_run: dict[int, list[bool]] = {}
    for r in results:
        by_run.setdefault(r.run_no, []).append(r.correct)
    accs = [pct(v) for v in by_run.values()]
    lat = sorted(r.latency_ms for r in results)
    p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))]
    lines = [
        "| config | runs | accuracy mean (min-max) | p50 ms | p95 ms |",
        "|---|---|---|---|---|",
        f"| {config} | {len(accs)} | {statistics.mean(accs):.1f}% ({min(accs):.1f}-{max(accs):.1f})"
        f" | {statistics.median(lat):.0f} | {p95} |",
        "",
        "| difficulty | accuracy (all runs) |",
        "|---|---|",
    ]
    for d in ("easy", "medium", "hard"):
        xs = [r.correct for r in results if r.difficulty == d]
        if xs:
            lines.append(f"| {d} | {pct(xs):.1f}% ({len(xs)}) |")
    failed = [r for r in results if not r.correct]
    for r in failed[:10]:
        lines.append(f"FAIL {r.qid} run {r.run_no}: {r.failure_cause}")
    return "\n".join(lines)


async def save(config: str, results: list[Result]) -> None:
    from sqlalchemy import delete

    from insightflow.db import EvalResult, SessionLocal

    async with SessionLocal() as db:
        # Latest run of a config replaces the previous one; history lives in the README table.
        await db.execute(delete(EvalResult).where(EvalResult.config_name == config))
        db.add_all(
            EvalResult(
                config_name=config,
                question_id=r.qid,
                run_no=r.run_no,
                correct=r.correct,
                latency_ms=r.latency_ms,
                cost=0.0,
                cache_hit=r.cache_hit,
                failure_cause=r.failure_cause,
            )
            for r in results
        )
        await db.commit()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="gold", choices=sorted(CONFIGS))
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--questions", default=str(EVAL_DIR / "questions.jsonl"))
    ap.add_argument("--no-db", action="store_true", help="do not write eval_results")
    args = ap.parse_args()
    questions = [json.loads(line) for line in Path(args.questions).read_text().splitlines() if line]

    async def go() -> None:
        results = await evaluate(args.config, questions, args.runs)
        print(report(args.config, results))
        if not args.no_db:
            await save(args.config, results)

    # psycopg async cannot use Windows' default Proactor loop
    asyncio.run(go(), loop_factory=asyncio.SelectorEventLoop)


if __name__ == "__main__":
    main()
