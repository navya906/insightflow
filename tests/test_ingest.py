import io
import json

import pandas as pd
import pytest

from insightflow import ingest
from insightflow.config import settings


def _df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "n": [1, 2, 3, 4, 5, 6, 7, 8, 9, 1000],
            "f": [1.5, None, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5],
            "b": [True, False] * 5,
            "d": ["2024-01-01", "2024-02-01", "03/15/2024", "2024-04-01", None] * 2,
            "t": ["a", "b", "a", "c", "a", "b", "a", "d", "e", "f"],
        }
    )


def test_profile() -> None:
    df = ingest.load_table(_df().to_csv(index=False).encode(), "x.csv")
    p = ingest.profile(df)
    cols = {c["name"]: c for c in p["columns"]}
    assert p["row_count"] == 10 and p["column_count"] == 5
    assert cols["n"]["dtype"] == "integer" and cols["n"]["outlier_count"] == 1
    assert cols["f"]["dtype"] == "float" and cols["f"]["null_count"] == 1
    assert cols["b"]["dtype"] == "boolean"
    assert cols["d"]["dtype"] == "datetime" and cols["d"]["null_count"] == 2
    assert cols["d"]["min"].startswith("2024-01-01")
    assert cols["t"]["dtype"] == "text" and cols["t"]["top_values"][0] == {"value": "a", "count": 4}
    json.dumps(p, allow_nan=False)
    card = ingest.schema_card(p)
    assert "Rows: 10" in card and "n (integer)" in card
    assert ingest.to_parquet_bytes(df)[:4] == b"PAR1"


def test_load_xlsx() -> None:
    buf = io.BytesIO()
    _df().to_excel(buf, index=False)
    assert ingest.load_table(buf.getvalue(), "x.xlsx").shape == (10, 5)


def test_rejects() -> None:
    with pytest.raises(ValueError):
        ingest.load_table(b"a", "x.txt")
    with pytest.raises(ValueError, match="Too many columns"):
        ingest.load_table(
            b",".join(b"c%d" % i for i in range(settings.max_cols + 1)) + b"\n", "x.csv"
        )
    with pytest.raises(ValueError):
        ingest.load_table(b"a,b\n", "x.csv")
    with pytest.raises(ValueError, match="Duplicate"):
        ingest.load_table(b"a, a\n1,2\n", "x.csv")
