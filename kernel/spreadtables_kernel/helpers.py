"""Small helpers used both by the kernel and, copied verbatim, by exported scripts.

Each helper must be self-contained (only pandas/numpy), because script export embeds its
source with inspect.getsource.
"""

import numpy as np
import pandas as pd


def flat_columns(df):
    """Flatten multi-level column labels to text: ('sales', 2024) -> 'sales · 2024'."""
    def label(c):
        if isinstance(c, tuple):
            parts = [str(p) for p in c if str(p) != ""]
            return " · ".join(parts)
        return str(c)
    out = df.copy()
    out.columns = [label(c) for c in df.columns]
    return out


def summary(df):
    """One row per column: type, counts and the usual statistics."""
    rows = []
    for name in df.columns:
        s = df[name]
        num = pd.api.types.is_numeric_dtype(s.dtype) and not pd.api.types.is_bool_dtype(s.dtype)
        row = {
            "column": str(name),
            "type": str(s.dtype),
            "count": int(s.count()),
            "missing": int(s.isna().sum()),
            "unique": int(s.nunique(dropna=True)),
        }
        if num:
            q = s.quantile([0.25, 0.5, 0.75])
            row.update(mean=s.mean(), std=s.std(), min=s.min(), p25=q.iloc[0], median=q.iloc[1],
                       p75=q.iloc[2], max=s.max())
        else:
            vc = s.value_counts()
            row.update(top=str(vc.index[0]) if len(vc) else None, top_count=int(vc.iloc[0]) if len(vc) else None)
        rows.append(row)
    cols = ["column", "type", "count", "missing", "unique", "mean", "std", "min", "p25", "median",
            "p75", "max", "top", "top_count"]
    out = pd.DataFrame(rows)
    return out.reindex(columns=[c for c in cols if c in out.columns])


HELPERS = {"flat_columns": flat_columns, "summary": summary}

_ = np  # keep numpy imported for helpers that may need it
