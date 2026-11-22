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


def to_bool(s):
    """Convert a column to true/false: numbers are true when not zero; text accepts
    true/false, yes/no, y/n, t/f, 1/0 (and Portuguese sim/não, verdadeiro/falso); anything
    else becomes missing."""
    if pd.api.types.is_bool_dtype(s.dtype):
        return s.astype("boolean")
    if pd.api.types.is_numeric_dtype(s.dtype):
        return (s != 0).astype("boolean").mask(s.isna())
    words = {"true": True, "false": False, "yes": True, "no": False, "y": True, "n": False, "t": True,
             "f": False, "1": True, "0": False, "sim": True, "não": False, "nao": False,
             "verdadeiro": True, "falso": False}
    return s.astype("str").str.strip().str.lower().map(words).astype("boolean").mask(s.isna())


def single_value(s):
    """The value of a column from a table with exactly one row (such as a table of
    parameters), used as a single number in a formula of another table."""
    if len(s) != 1:
        raise ValueError(f"Column “{s.name}” of another table is used as a single value, but that table has "
                         f"{len(s)} rows. Give it exactly one row, or use an aggregate such as FIRST or SUM.")
    return s.iloc[0]


HELPERS = {"flat_columns": flat_columns, "summary": summary, "to_bool": to_bool, "single_value": single_value}

_ = np  # keep numpy imported for helpers that may need it
