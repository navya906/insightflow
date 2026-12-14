import io
from typing import Any

import pandas as pd

from insightflow.config import settings


def load_table(data: bytes, filename: str) -> pd.DataFrame:
    name = filename.lower()
    if name.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(data))
    elif name.endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(data), sheet_name=0, engine="openpyxl")
    else:
        raise ValueError("Unsupported file type; upload a .csv, .xlsx or .xls file")
    if df.shape[1] > settings.max_cols:
        raise ValueError(f"Too many columns: {df.shape[1]} (max {settings.max_cols})")
    if df.shape[0] > settings.max_rows:
        raise ValueError(f"Too many rows: {df.shape[0]} (max {settings.max_rows})")
    if df.empty:
        raise ValueError("The table is empty")
    df.columns = [str(c).strip() for c in df.columns]
    if df.columns.duplicated().any():
        dupes = sorted(set(df.columns[df.columns.duplicated()]))
        raise ValueError(f"Duplicate column names: {', '.join(dupes)}")
    return _convert_dates(df)


def _convert_dates(df: pd.DataFrame) -> pd.DataFrame:
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
            continue
        if pd.api.types.is_datetime64_any_dtype(s):
            continue
        non_null = s.dropna()
        if non_null.empty:
            continue
        parsed = pd.to_datetime(non_null.astype(str), errors="coerce", format="mixed")
        if parsed.notna().mean() >= 0.9:
            df[col] = pd.to_datetime(
                s.astype(str).where(s.notna()), errors="coerce", format="mixed"
            )
    return df


def to_parquet_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    return buf.getvalue()


def _num(v: Any) -> float | int | None:
    if v is None or pd.isna(v):
        return None
    return v.item() if hasattr(v, "item") else v


def _col_type(s: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(s):
        return "boolean"
    if pd.api.types.is_integer_dtype(s):
        return "integer"
    if pd.api.types.is_float_dtype(s):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    return "text"


def profile(df: pd.DataFrame) -> dict[str, Any]:
    n = len(df)
    cols: list[dict[str, Any]] = []
    for name in df.columns:
        s = df[name]
        kind = _col_type(s)
        nulls = int(s.isna().sum())
        col: dict[str, Any] = {
            "name": str(name),
            "dtype": kind,
            "null_count": nulls,
            "null_share": nulls / n if n else 0.0,
            "distinct_count": int(s.nunique(dropna=True)),
        }
        non_null = s.dropna()
        if kind in ("integer", "float"):
            col.update(min=None, max=None, mean=None, outlier_count=0)
            if not non_null.empty:
                q1, q3 = non_null.quantile(0.25), non_null.quantile(0.75)
                iqr = q3 - q1
                out = (non_null < q1 - 1.5 * iqr) | (non_null > q3 + 1.5 * iqr)
                col.update(
                    min=_num(non_null.min()),
                    max=_num(non_null.max()),
                    mean=_num(non_null.mean()),
                    outlier_count=int(out.sum()),
                )
        elif kind == "datetime":
            col["min"] = non_null.min().isoformat() if not non_null.empty else None
            col["max"] = non_null.max().isoformat() if not non_null.empty else None
        elif kind == "text":
            top = non_null.astype(str).value_counts().head(5)
            col["top_values"] = [{"value": str(k), "count": int(v)} for k, v in top.items()]
        cols.append(col)
    return {
        "row_count": n,
        "column_count": int(df.shape[1]),
        "duplicate_rows": int(df.duplicated().sum()),
        "columns": cols,
    }


def schema_card(profile: dict[str, Any]) -> str:
    lines = [f"Rows: {profile['row_count']}; columns: {profile['column_count']}"]
    for c in profile["columns"]:
        if c["dtype"] in ("integer", "float", "datetime"):
            sample = f"range {c['min']} to {c['max']}"
        elif c["dtype"] == "text":
            sample = "top: " + ", ".join(f"{t['value']} ({t['count']})" for t in c["top_values"])
        else:
            sample = ""
        lines.append(
            f"- {c['name']} ({c['dtype']}), {c['null_share']:.1%} null, "
            f"{c['distinct_count']} distinct" + (f", {sample}" if sample else "")
        )
    return "\n".join(lines)
