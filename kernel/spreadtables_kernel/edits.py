"""Edit log for source tables (SPEC section 4.1).

Every edit is a dict ("entry"). Rows are addressed by the stable `_row` label (the
DataFrame index), columns by id. `apply()` performs the entry; `code()` writes the
equivalent pandas statement using the column names in force at that point of the log.
Keys starting with "_" are kept in memory only (never saved).
"""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd

ROW = "_row"

KINDS = ("text", "int", "float", "bool", "date")


class EditError(ValueError):
    pass


# ---- types ------------------------------------------------------------------------

def kind_of(s: pd.Series) -> str:
    dt = s.dtype
    if pd.api.types.is_bool_dtype(dt):
        return "bool"
    if pd.api.types.is_integer_dtype(dt):
        return "int"
    if pd.api.types.is_float_dtype(dt):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(dt):
        return "date"
    if pd.api.types.is_string_dtype(dt) or dt == object:
        return "text"
    return "other"


def parse_value(text: Any, kind: str) -> Any:
    """Parse what the user typed into a value for a column of `kind`."""
    if text is None:
        return None
    if not isinstance(text, str):
        return text
    t = text.strip()
    if t == "":
        return None
    if kind in ("int", "float"):
        try:
            v = float(t.replace("_", ""))
        except ValueError:
            raise EditError(f"“{text}” is not a number. Change the column type to text first.") from None
        if kind == "int":
            if not v.is_integer():
                raise EditError(f"“{text}” is not a whole number. Change the column type to float first.")
            return int(v)
        return v
    if kind == "bool":
        low = t.lower()
        if low in ("true", "yes", "1", "sim", "verdadeiro"):
            return True
        if low in ("false", "no", "0", "não", "nao", "falso"):
            return False
        raise EditError(f"“{text}” is not true or false.")
    if kind == "date":
        try:
            return pd.Timestamp(t).isoformat()
        except (ValueError, TypeError):
            raise EditError(f"“{text}” is not a date (use YYYY-MM-DD).") from None
    return text


def jsonable(v: Any) -> Any:
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (np.generic,)):
        v = v.item()
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.isoformat()
    if isinstance(v, pd.Timedelta):
        return str(v)
    return v


def _coerce(v: Any, s: pd.Series) -> Any:
    if v is None:
        return np.nan if kind_of(s) in ("float",) else pd.NA if kind_of(s) != "date" else pd.NaT
    if kind_of(s) == "date" and isinstance(v, str):
        return pd.Timestamp(v)
    return v


def _lit(v: Any) -> str:
    if v is None:
        return "pd.NA"
    if isinstance(v, float) and math.isnan(v):
        return "np.nan"
    return repr(v)


def _block_lit(values: list[list[Any]], ncols: int) -> str:
    if len(values) == 1 and ncols == 1:
        return _lit(values[0][0])
    if len(values) * ncols <= 24:
        if ncols == 1:
            return "[" + ", ".join(_lit(r[0]) for r in values) + "]"
        return "[" + ", ".join("[" + ", ".join(_lit(x) for x in r) + "]" for r in values) + "]"
    return None  # too big to inline


# ---- the table being edited ---------------------------------------------------------

class Columns:
    """Column ids <-> names for one table, in order."""

    def __init__(self, pairs: list[tuple[str, str]]):
        self.pairs = list(pairs)

    def copy(self) -> "Columns":
        return Columns(self.pairs)

    def name(self, cid: str) -> str:
        for i, n in self.pairs:
            if i == cid:
                return n
        raise EditError(f"Unknown column id {cid}.")

    def id(self, name: str) -> str | None:
        for i, n in self.pairs:
            if n == name:
                return i
        return None

    def ids(self) -> list[str]:
        return [i for i, _ in self.pairs]

    def names(self) -> list[str]:
        return [n for _, n in self.pairs]

    def to_json(self):
        return [list(p) for p in self.pairs]


# ---- apply ----------------------------------------------------------------------------

def apply(df: pd.DataFrame, cols: Columns, e: dict) -> pd.DataFrame:
    """Apply an entry. May modify `df` in place; returns the resulting frame. Updates `cols`."""
    op = e["op"]
    if op == "at":
        name = cols.name(e["col"])
        if e["row"] not in df.index:
            raise EditError("That row no longer exists.")
        df.at[e["row"], name] = _coerce(e["value"], df[name])
        return df
    if op == "loc":
        names = [cols.name(c) for c in e["cols"]]
        rows = _rows(e)
        vals = e["values"]
        for j, n in enumerate(names):
            col_vals = [_coerce(r[j], df[n]) for r in vals]
            if len(col_vals) == 1:
                col_vals = col_vals[0]
            elif kind_of(df[n]) in ("int",) and any(v is pd.NA for v in col_vals):
                df[n] = df[n].astype("Int64")
            df.loc[rows, n] = col_vals
        return df
    if op == "insert_rows":
        labels = e["labels"]
        new = pd.DataFrame(index=pd.Index(labels, name=df.index.name), columns=df.columns)
        if e.get("values"):
            for j, cid in enumerate(e["cols"]):
                new[cols.name(cid)] = [r[j] for r in e["values"]]
        for c in df.columns:
            new[c] = _cast_like(new[c], df[c])
        p = e["pos"]
        return pd.concat([df.iloc[:p], new, df.iloc[p:]])
    if op == "delete_rows":
        missing = [r for r in e["labels"] if r not in df.index]
        if missing:
            raise EditError("Some of those rows no longer exist.")
        if "_prev" not in e:
            e["_prev"] = (df.loc[e["labels"]].copy(), [int(df.index.get_loc(r)) for r in e["labels"]])
        return df.drop(index=e["labels"])
    if op == "insert_column":
        dtype = {"text": "str", "float": "float64", "int": "Int64", "bool": "boolean", "date": "datetime64[ns]"}[e.get("kind", "text")]
        df.insert(e["pos"], e["name"], pd.Series(pd.NA if dtype != "float64" else np.nan, index=df.index, dtype=dtype))
        cols.pairs.insert(e["pos"], (e["col"], e["name"]))
        return df
    if op == "delete_columns":
        names = [cols.name(c) for c in e["cols"]]
        if "_prev" not in e:
            e["_prev"] = {c: (cols.ids().index(c), cols.name(c), df[cols.name(c)].copy()) for c in e["cols"]}
        cols.pairs = [p for p in cols.pairs if p[0] not in e["cols"]]
        return df.drop(columns=names)
    if op == "rename_column":
        old = cols.name(e["col"])
        cols.pairs = [(i, e["new"] if i == e["col"] else n) for i, n in cols.pairs]
        return df.rename(columns={old: e["new"]})
    if op == "retype":
        name = cols.name(e["col"])
        if "_prev" not in e:
            e["_prev"] = df[name].copy()
        df[name] = convert(df[name], e["kind"], e.get("format"))
        return df
    if op == "reorder_columns":
        order = e["order"]
        cols.pairs = [(i, cols.name(i)) for i in order]
        return df[[cols.name(i) for i in order]]
    raise EditError(f"Unknown edit {op}.")


def _rows(e: dict):
    if "rows" in e:
        return slice(e["rows"][0], e["rows"][1])
    return e["labels"]


def _cast_like(new: pd.Series, like: pd.Series) -> pd.Series:
    k = kind_of(like)
    try:
        if k == "date":
            return pd.to_datetime(new)
        if k == "float":
            return pd.to_numeric(new).astype("float64")
        if k == "int":
            return pd.to_numeric(new).astype("Int64" if new.isna().any() else like.dtype)
        if k == "bool":
            return new.astype("boolean")
        return new.astype(like.dtype)
    except (TypeError, ValueError):
        return new


def convert(s: pd.Series, kind: str, fmt: str | None = None) -> pd.Series:
    if kind == "text":
        return s.astype("str").where(s.notna())
    if kind == "float":
        return pd.to_numeric(s, errors="coerce").astype("float64")
    if kind == "int":
        return pd.to_numeric(s, errors="coerce").round().astype("Int64")
    if kind == "bool":
        if kind_of(s) == "text":
            m = s.str.lower().map({"true": True, "false": False, "yes": True, "no": False, "1": True, "0": False})
            return m.astype("boolean")
        return s.astype("boolean")
    if kind == "date":
        return pd.to_datetime(s, errors="coerce", format=fmt)
    raise EditError(f"Unknown type {kind}.")


def convert_code(name: str, kind: str, fmt: str | None = None) -> str:
    c = f"df[{name!r}]"
    return {
        "text": f"{c} = {c}.astype('str').where({c}.notna())",
        "float": f"{c} = pd.to_numeric({c}, errors='coerce').astype('float64')",
        "int": f"{c} = pd.to_numeric({c}, errors='coerce').round().astype('Int64')",
        "bool": f"{c} = {c}.astype('boolean')",
        "date": f"{c} = pd.to_datetime({c}, errors='coerce'" + (f", format={fmt!r})" if fmt else ")"),
    }[kind]


# ---- inverse (for undo and single-entry revert) -------------------------------------

def invert(e: dict) -> dict | None:
    """Entry that undoes `e`, or None when only a full replay can undo it."""
    op = e["op"]
    if op == "at":
        return {"op": "at", "row": e["row"], "col": e["col"], "value": e["prev"], "prev": e["value"]}
    if op == "loc":
        out = {k: v for k, v in e.items() if not k.startswith("_")}
        out["values"], out["prev"] = e["prev"], e["values"]
        return out
    if op == "rename_column":
        return {"op": "rename_column", "col": e["col"], "old": e["new"], "new": e["old"]}
    if op == "insert_column":
        return {"op": "delete_columns", "cols": [e["col"]]}
    if op == "insert_rows":
        return {"op": "delete_rows", "labels": e["labels"]}
    if op == "reorder_columns":
        return {"op": "reorder_columns", "order": e["prev"], "prev": e["order"]}
    return None


# ---- pandas code -----------------------------------------------------------------------

def code(e: dict, cols: Columns, block_name: str = "block") -> str:
    """The pandas statement for an entry, with names as they are just before it."""
    op = e["op"]
    if op == "at":
        return f"df.at[{e['row']!r}, {cols.name(e['col'])!r}] = {_lit(e['value'])}"
    if op == "loc":
        names = [cols.name(c) for c in e["cols"]]
        rows = f"{e['rows'][0]}:{e['rows'][1]}" if "rows" in e else repr(e["labels"])
        target = repr(names[0]) if len(names) == 1 else repr(names)
        lit = _block_lit(e["values"], len(names))
        if lit is None:
            lit = block_name
        return f"df.loc[{rows}, {target}] = {lit}"
    if op == "insert_rows":
        n = len(e["labels"])
        return (f"df = pd.concat([df.iloc[:{e['pos']}], pd.DataFrame(index=pd.Index({e['labels']!r}, name='_row'), "
                f"columns=df.columns), df.iloc[{e['pos']}:]])  # insert {n} row{'s' if n != 1 else ''}")
    if op == "delete_rows":
        return f"df = df.drop(index={e['labels']!r})"
    if op == "insert_column":
        dtype = {"text": "str", "float": "float64", "int": "Int64", "bool": "boolean", "date": "datetime64[ns]"}[e.get("kind", "text")]
        return f"df.insert({e['pos']}, {e['name']!r}, pd.Series(index=df.index, dtype={dtype!r}))"
    if op == "delete_columns":
        return f"df = df.drop(columns={[cols.name(c) for c in e['cols']]!r})"
    if op == "rename_column":
        return f"df = df.rename(columns={{{cols.name(e['col'])!r}: {e['new']!r}}})"
    if op == "retype":
        return convert_code(cols.name(e["col"]), e["kind"], e.get("format"))
    if op == "reorder_columns":
        return f"df = df[{[cols.name(c) for c in e['order']]!r}]"
    return f"# unknown edit {op}"


def describe(e: dict, cols: Columns) -> str:
    """Short human description for the Changes panel."""
    op = e["op"]
    if op == "at":
        return f"Edited {cols.name(e['col'])} in row {e['row']}"
    if op == "loc":
        n = len(e["values"]) * len(e["cols"])
        return f"Changed {n} cell{'s' if n != 1 else ''}"
    if op == "insert_rows":
        return f"Inserted {len(e['labels'])} row{'s' if len(e['labels']) != 1 else ''}"
    if op == "delete_rows":
        return f"Deleted {len(e['labels'])} row{'s' if len(e['labels']) != 1 else ''}"
    if op == "insert_column":
        return f"Inserted column {e['name']}"
    if op == "delete_columns":
        return "Deleted column" + ("s " if len(e["cols"]) > 1 else " ") + ", ".join(cols.name(c) for c in e["cols"])
    if op == "rename_column":
        return f"Renamed {e['old']} to {e['new']}"
    if op == "retype":
        return f"Changed {cols.name(e['col'])} to {e['kind']}"
    if op == "reorder_columns":
        return "Reordered columns"
    return op


def public(e: dict) -> dict:
    return {k: v for k, v in e.items() if not k.startswith("_")}
