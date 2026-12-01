"""Cleaning (SPEC 17.3): Cleaned tables, the column profile and Similar values.

Cleaning never edits data in place (docs/adr/0004): a cleaned column is a formula column
of the table, or a step of a Cleaned table, a derived table that copies its source and
applies its steps in order. A step's formula is written against the Cleaned table's own
columns as they are at that step, by name, so a step that names a column the source no
longer has shows a warning instead of breaking the table.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import numpy as np
import pandas as pd

from . import edits as E
from . import formula as F
from . import helpers as H

MAX_SIMILAR = 3000   # distinct values compared pairwise for spelling mistakes


class StepError(Exception):
    pass


# =============================================================================
# Cleaned tables
# =============================================================================

def step_scope(board, names: list[str], own: str | None) -> F.Scope:
    """Columns of the table at this step, by name (a step's column ids are its names)."""
    return F.Scope(cols={n: n for n in names}, board=board.lookup_board, table_cols=board.table_col_names,
                   own=(own, own) if own else None, rows=board.calc_rows)


def parse_step(board, text: str, names: list[str], own: str | None) -> dict:
    return F.resolve(F.parse(text, board.custom_specs()), step_scope(board, names, own))


def step_namer(board) -> F.Namer:
    nm = board.namer(None)
    nm.col = lambda cid: cid
    return nm


def _changed(before: pd.Series | None, after: pd.Series) -> int:
    if before is None:
        return int(after.notna().sum())
    a = before.astype("object")
    b = after.astype("object")
    if E.kind_of(before) == "text" and E.kind_of(after) in ("int", "float"):
        # text read as numbers: unchanged where the text already was that number
        bn = pd.to_numeric(before.astype("object").where(before.notna()), errors="coerce").to_numpy(dtype=float)
        an = pd.to_numeric(after, errors="coerce").to_numpy(dtype=float)
        return int((~((bn == an) | (np.isnan(bn) & np.isnan(an) & before.isna().to_numpy()))).sum())
    if E.kind_of(before) != E.kind_of(after):
        # a new type (text read as numbers): the same value written the same way is unchanged
        def text(s):
            return s.map(lambda v: None if v is None or v is pd.NA or (isinstance(v, float) and v != v) else
                         (repr(float(v)).removesuffix(".0") if isinstance(v, (int, float, np.integer, np.floating))
                          and not isinstance(v, bool) else str(v).strip()))
        a, b = text(a), text(b)
    same = (a == b).fillna(False).to_numpy(dtype=bool) | (a.isna().to_numpy() & b.isna().to_numpy())
    return int((~same).sum())


def run(board, src_card, steps: list[dict], src_df: pd.DataFrame) -> tuple[pd.DataFrame, list[str], set[str], list]:
    """(result, code lines with {in0} for the source, helpers used, one report per step)."""
    df = src_df.copy()
    code = ["out = {in0}.copy()"]
    used: set[str] = set()
    reports: list[dict] = []
    namer = step_namer(board)
    for st in steps:
        rep: dict[str, Any] = {"changed": None, "removed": None, "error": None}
        reports.append(rep)
        if not st.get("enabled", True):
            continue
        try:
            if st["kind"] == "column":
                name = st["name"]
                ast = parse_step(board, st["text"], list(df.columns), name if st.get("replace") else None)
                own = F.reference_details(ast)[0]
                missing = sorted(own - set(df.columns) - ({name} if st.get("replace") else set()))
                if missing:
                    raise StepError(f"There is no column {', '.join(F.N.quote_column(m) for m in missing)} here.")
                expr, kind = F.compile_(ast, namer, df="out")
                val = F.evaluate(expr, {**board.namespace(), "out": df})
                if not hasattr(val, "index"):
                    val = pd.Series([val] * len(df), index=df.index)
                elif len(val) != len(df) or not val.index.equals(df.index):
                    raise StepError("The result does not line up with the rows.")
                if st.get("replace") and name in df.columns:
                    rep["changed"] = _changed(df[name], val)
                    df[name] = val
                    code.append(f"out[{name!r}] = {expr}")
                else:
                    if name in df.columns:
                        raise StepError(f"There is already a column {F.N.quote_column(name)}.")
                    after = st.get("after")
                    pos = list(df.columns).index(after) + 1 if after in df.columns else len(df.columns)
                    df.insert(pos, name, val)
                    rep["changed"] = int(val.notna().sum())
                    code.append(f"out.insert({pos}, {name!r}, {expr})")
            elif st["kind"] == "rows":
                what = st["what"]
                if what == "near_duplicates":
                    cols = [c for c in st.get("cols") or list(df.columns)]
                    gone = [c for c in cols if c not in df.columns]
                    if gone:
                        raise StepError(f"There is no column {', '.join(F.N.quote_column(m) for m in gone)} here.")
                    keep = ~H.near_duplicates(df, cols)
                    code.append(f"out = out[~near_duplicates(out, {cols!r})]")
                    used.add("near_duplicates")
                elif what == "invalid":
                    rules = rules_by_name(src_card, df)
                    if not rules:
                        raise StepError(f"No column of “{src_card.name}” has a validation rule.")
                    bad = H.breaks_rules(df, rules)
                    keep = bad if st.get("keep") == "bad" else ~bad
                    code.append(f"out = out[{'' if st.get('keep') == 'bad' else '~'}breaks_rules(out, {rules!r})]")
                    used.add("breaks_rules")
                else:
                    raise StepError(f"Unknown step {what}.")
                rep["removed"] = int((~keep).sum())
                df = df[keep.to_numpy(dtype=bool)]
            else:
                raise StepError("Unknown step.")
        except (StepError, F.FormulaError) as e:
            rep["error"] = getattr(e, "message", None) or str(e)
        except Exception as e:  # noqa: BLE001 - a failing step is reported, the others still run
            rep["error"] = F.friendly(e)
    return df, code, used, reports


def rules_by_name(src_card, df: pd.DataFrame) -> dict[str, dict]:
    out = {}
    for cid, rule in (getattr(src_card, "rules", None) or {}).items():
        if cid in src_card.cols.ids():
            name = src_card.cols.name(cid)
            if name in df.columns:
                out[name] = {k: E.jsonable(v) if k != "values" else [E.jsonable(x) for x in v]
                             for k, v in rule.items()}
    return out


# =============================================================================
# Column profile
# =============================================================================

def _pattern(v: str) -> str:
    """A value's shape: letters as A, digits as 9, runs shortened (“AB-12” -> “A-9”)."""
    s = re.sub(r"[^\W\d_]+", "A", v)
    s = re.sub(r"\d+", "9", s)
    return re.sub(r"\s+", " ", s)


def fold(v: str) -> str:
    """The key that Similar values groups by: no accents, case, punctuation or extra spaces."""
    v = "".join(ch for ch in unicodedata.normalize("NFKD", v) if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", " ", v.lower()).strip()


def mapping_of(board, c, col: str) -> tuple[Any, pd.Series] | None:
    """(Mapping table card, the values it is applied to) when `col` is a cleaned column made
    by Similar values, =LOOKUP([x], map[from], map[to]) ?? [x]: a formula column, or a step
    of a Cleaned table (then the values are the source table's column of that name)."""
    f = next((f for f in c.formulas if f["col"] == col), None)
    ast = f.get("ast") if f else None
    src_values = None
    if ast is None and c.derived and c.origin["recipe"].get("op") == "clean":
        name = c.cols.name(col)
        st = next((st for st in reversed(c.clean_steps()) if st["kind"] == "column" and st["name"] == name
                   and st.get("enabled", True)), None)
        ast = st.get("ast") if st else None
        src = board.cards.get(c.origin["recipe"]["inputs"][0])
        if ast is not None and src is not None and src.df is not None:
            arg = ast["a"]["args"][0]["id"] if ast["t"] == "bin" and ast["a"]["t"] == "call" and \
                ast["a"]["args"] else None
            src_values = src.df[arg] if arg in src.df.columns else None
    if not ast or ast["t"] != "bin" or ast["op"] != "??":
        return None
    call = ast["a"]
    if call["t"] != "call" or call["f"] != "LOOKUP" or call["args"][0]["t"] != "col":
        return None
    m = board.cards.get(call["args"][1].get("card"))
    if m is None:
        return None
    if src_values is None:
        arg = call["args"][0]["id"]
        if arg not in c.cols.ids():
            return None
        src_values = c.df[c.cols.name(arg)]
    return m, src_values


def profile(board, card: str, col: str) -> dict:
    c = board.table(card)
    if col not in c.cols.ids():
        raise ValueError("That column no longer exists.")
    name = c.cols.name(col)
    s = c.df[name]
    kind = E.kind_of(s)
    out: dict[str, Any] = {"rows": len(s), "kind": kind, "empty": int(s.isna().sum())}
    if kind == "text":
        vals = s.dropna().astype(str)
        blank = vals.str.strip() == ""
        out["empty"] += int(blank.sum())
        vals = vals[~blank]
        out["spaces"] = int((vals != vals.str.strip()).sum() + vals.str.contains(r"\S\s{2,}\S", regex=True).sum())
        counts = vals.value_counts()
        out["unique"] = int(len(counts))
        out["top"] = [[str(k), int(v)] for k, v in counts.head(12).items()]
        once = counts[counts == 1]
        out["rare"] = {"once": int(len(once)), "rows_in_small": int(counts[counts < 5].sum()),
                       "small": int((counts < 5).sum())}
        # numbers stored as text, and the values that are not numbers in a mostly-number column
        nums = pd.to_numeric(vals.str.strip().str.replace(",", ".", regex=False), errors="coerce")
        share = float(nums.notna().mean()) if len(vals) else 0.0
        if share >= 0.8:
            out["numbers"] = {"share": round(share, 4), "comma": int(vals.str.contains(r"^\s*-?\d+,\d+\s*$",
                                                                                       regex=True).sum()),
                              "not": sorted({str(v) for v in vals[nums.isna()]})[:10],
                              "not_count": int(nums.isna().sum())}
        folded = counts.groupby([fold(v) for v in counts.index]).size()
        out["similar_groups"] = int((folded > 1).sum())
        pats = vals.map(_pattern).value_counts()
        if len(pats) > 1:
            rare = pats[pats / max(1, len(vals)) < 0.02]
            out["patterns"] = {"top": [[k, int(v)] for k, v in pats.head(5).items()],
                               "rare": [[k, int(v)] for k, v in rare.head(8).items()]}
        lens = vals.str.len()
        if len(lens) >= 8:
            q1, q3 = lens.quantile(0.25), lens.quantile(0.75)
            lo, hi = q1 - 3 * (q3 - q1), q3 + 3 * (q3 - q1)
            odd = vals[(lens < lo) | (lens > hi)]
            if len(odd):
                out["lengths"] = {"usual": [int(q1), int(q3)], "odd": sorted(set(odd))[:10], "odd_count": int(len(odd))}
        m = mapping_of(board, c, col)
        if m is not None:
            mt, src_values = m
            covered = set(map(str, mt.df[mt.cols.names()[0]].dropna())) if mt.df is not None else set()
            raw = src_values.dropna().astype(str).unique()
            out["uncovered"] = {"map": mt.id, "map_name": mt.name, "values": sorted(v for v in raw if v not in covered)[:200]}
    elif kind in ("int", "float"):
        x = pd.to_numeric(s, errors="coerce").dropna()
        out["unique"] = int(x.nunique())
        if len(x) >= 4:
            q1, q3 = float(x.quantile(0.25)), float(x.quantile(0.75))
            iqr = q3 - q1
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            low, high = x[x < lo], x[x > hi]
            out["outliers"] = {"low": int(len(low)), "high": int(len(high)), "fences": [lo, hi],
                               "examples": [E.jsonable(v) for v in pd.concat([low, high]).sort_values().head(10)]}
    else:
        out["unique"] = int(s.nunique())
    return out


# =============================================================================
# Similar values
# =============================================================================

def _lev(a: str, b: str, limit: int) -> int:
    """Edit distance, stopping early once it is over `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = i
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def similar_groups(board, card: str, col: str, method: str = "spelling") -> dict:
    """Groups of values probably meaning the same thing. method "fold": same letters ignoring
    case, accents, punctuation and spaces; "spelling": also a small edit distance between
    those (1 for words up to 5 letters, 2 up to 10, 3 beyond)."""
    c = board.table(card)
    name = c.cols.name(col)
    counts = c.df[name].dropna().astype(str).value_counts()
    keys: dict[str, list[str]] = {}
    for v in counts.index:
        keys.setdefault(fold(v), []).append(v)
    parent = {k: k for k in keys}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    note = None
    if method == "spelling":
        ks = sorted(keys, key=len)
        if len(ks) > MAX_SIMILAR:
            note = f"Only spelling differences among the {MAX_SIMILAR:,} most common values were looked for."
            ks = [fold(v) for v in counts.index[:MAX_SIMILAR]]
            ks = list(dict.fromkeys(ks))
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if len(b) - len(a) > 3:
                    break
                limit = 1 if max(len(a), len(b)) <= 5 else 2 if max(len(a), len(b)) <= 10 else 3
                if a and b and a[0] == b[0] and _lev(a, b, limit) <= limit:
                    parent[find(a)] = find(b)
    groups: dict[str, list[str]] = {}
    for k, vs in keys.items():
        groups.setdefault(find(k), []).extend(vs)
    out = []
    for vs in groups.values():
        if len(vs) < 2:
            continue
        items = sorted(({"value": v, "count": int(counts[v])} for v in vs), key=lambda d: (-d["count"], d["value"]))
        out.append({"to": items[0]["value"], "values": items})
    out.sort(key=lambda g: -sum(i["count"] for i in g["values"]))
    return {"groups": out, "distinct": int(len(counts)), "note": note}


def apply_rules_mask(df: pd.DataFrame, rules: dict) -> np.ndarray:
    return H.breaks_rules(df, rules).to_numpy(dtype=bool)
