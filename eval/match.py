"""Match rule: result sets equal ignoring row order and column names; numbers within REL_TOL."""

import math
from datetime import date, datetime
from decimal import Decimal
from itertools import permutations
from typing import Any

REL_TOL = 1e-4  # relative tolerance for numbers, set in week 2
ABS_TOL = 1e-9
MAX_PERMS = 5000  # shortcut: column-mapping search is capped; enough for results of <= 6 columns


def _norm(v: Any) -> Any:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v).strip()


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
    return a == b


def _key(row: tuple[Any, ...]) -> tuple[Any, ...]:
    # Sort key: numbers rounded so values equal within tolerance sort together.
    return tuple(
        (0, "") if v is None else (1, f"{v:.3e}") if isinstance(v, float) else (2, str(v))
        for v in row
    )


def _rows_equal(gold: list[tuple[Any, ...]], pred: list[tuple[Any, ...]]) -> bool:
    g, p = sorted(gold, key=_key), sorted(pred, key=_key)
    return all(_eq(a, b) for rg, rp in zip(g, p, strict=True) for a, b in zip(rg, rp, strict=True))


def results_match(gold: list[tuple[Any, ...]], pred: list[tuple[Any, ...]]) -> bool:
    """True when pred has the same rows as gold under some mapping of gold columns onto pred
    columns (pred may carry extra columns)."""
    if len(gold) != len(pred):
        return False
    if not gold:
        return True
    gold_n = [tuple(_norm(v) for v in r) for r in gold]
    pred_n = [tuple(_norm(v) for v in r) for r in pred]
    ng, np_ = len(gold_n[0]), len(pred_n[0])
    if np_ < ng:
        return False
    for i, cols in enumerate(permutations(range(np_), ng)):
        if i >= MAX_PERMS:
            break
        if _rows_equal(gold_n, [tuple(r[c] for c in cols) for r in pred_n]):
            return True
    return False
