"""Viewports, column summaries, conditional formats and unique values."""

from __future__ import annotations

import io
import math
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from . import edits as E
from . import formula as F
from .board import Board, CommandError, TableCard

# =============================================================================
# Display formatting
# =============================================================================


def _fmt_float(v: float, digits: int = 6) -> str:
    if math.isinf(v):
        return "∞" if v > 0 else "−∞"
    if v == 0:
        return "0"
    a = abs(v)
    if a >= 1e15 or a < 1e-6:
        return f"{v:.{digits}g}"
    if v.is_integer():
        return str(int(v))
    d = min(12, max(0, digits - 1 - math.floor(math.log10(a))))
    s = f"{v:.{d}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def format_series(s: pd.Series, digits: int = 6) -> list[str | None]:
    kind = E.kind_of(s)
    na = s.isna().to_numpy()
    out: list[str | None]
    if kind == "float":
        out = [None if m else _fmt_float(float(v), digits) for v, m in zip(s.to_numpy(dtype="float64", na_value=np.nan), na)]
    elif kind == "int":
        out = [None if m else str(int(v)) for v, m in zip(s.to_numpy(dtype="object"), na)]
    elif kind == "bool":
        out = [None if m else ("true" if v else "false") for v, m in zip(s.to_numpy(dtype="object"), na)]
    elif kind == "date":
        vals = pd.to_datetime(s)
        all_midnight = bool(((vals.dt.hour == 0) & (vals.dt.minute == 0) & (vals.dt.second == 0)).fillna(True).all())
        fmt = "%Y-%m-%d" if all_midnight else "%Y-%m-%d %H:%M:%S"
        out = [None if m else v.strftime(fmt) for v, m in zip(vals, na)]
    else:
        out = [None if m else str(v) for v, m in zip(s.to_numpy(dtype="object"), na)]
    return out


# =============================================================================
# Conditional formats
# =============================================================================

def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(c1: str, c2: str, t: float) -> str:
    a, b = _hex_to_rgb(c1), _hex_to_rgb(c2)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def _rule_data(board: Board, c: TableCard, rule: dict) -> Any:
    """Per-version precomputation for a rule (global stats or a full-length mask)."""
    key = (c.version, rule["id"])
    if key in c.fmt_cache:
        return c.fmt_cache[key]
    kind = rule["kind"]
    data: Any = None
    col = rule.get("col")
    s = c.df[c.cols.name(col)] if col and col in c.cols.ids() else None
    if kind in ("scale", "bars") and s is not None:
        num = pd.to_numeric(s, errors="coerce")
        lo, hi = num.min(), num.max()
        mid = num.median()
        data = (None if pd.isna(lo) else float(lo), None if pd.isna(hi) else float(hi),
                None if pd.isna(mid) else float(mid))
    elif kind == "topn" and s is not None:
        num = pd.to_numeric(s, errors="coerce").dropna()
        n = int(rule.get("n", 10))
        if len(num):
            data = float(num.nsmallest(n).max() if rule.get("bottom") else num.nlargest(n).min())
    elif kind == "duplicates":
        target = s if s is not None else c.df
        dup = target.duplicated(keep=False).to_numpy()
        data = ~dup if rule.get("unique") else dup
    elif kind == "formula":
        try:
            ast = rule.get("ast")
            code, k = F.compile_(ast, board.namer(c))
            val = F.evaluate(code, {**board.namespace(), "df": c.df})
            if hasattr(val, "to_numpy"):
                data = val.fillna(False).astype(bool).to_numpy()
            else:
                data = np.full(len(c.df), bool(val))
        except Exception:  # noqa: BLE001
            data = np.zeros(len(c.df), dtype=bool)
    c.fmt_cache[key] = data
    return data


def _threshold(v: pd.Series, rule: dict) -> np.ndarray:
    op = rule.get("op", ">")
    a = rule.get("value")
    if op == "contains":
        return v.astype("str").str.contains(str(a), case=False, regex=False, na=False).to_numpy()
    num = pd.to_numeric(v, errors="coerce") if isinstance(a, (int, float)) else v
    try:
        if op == "between":
            m = (num >= a) & (num <= rule.get("value2"))
        else:
            m = {">": num > a, "<": num < a, ">=": num >= a, "<=": num <= a, "=": num == a, "<>": num != a}[op]
        return m.fillna(False).astype(bool).to_numpy()
    except TypeError:
        return np.zeros(len(v), dtype=bool)


def apply_formats(board: Board, c: TableCard, pos: np.ndarray, cols: list[str]) -> dict[str, tuple]:
    """col id -> (background colours or None, bar fractions or None) for the rows at `pos`."""
    out: dict[str, list] = {}
    for rule in c.view.get("formats", []):
        kind = rule["kind"]
        color = rule.get("color", "#3ccf8a")
        targets = [rule["col"]] if rule.get("col") else list(cols)
        targets = [t for t in targets if t in cols]
        if not targets:
            continue
        data = _rule_data(board, c, rule)
        for t in targets:
            bg = out.setdefault(t, [[None] * len(pos), None, None])[0]
            s = c.df[c.cols.name(t)].iloc[pos]
            if kind == "scale" and data and data[0] is not None:
                lo, hi, mid = data
                colors = rule.get("colors") or ["#f8696b", "#ffeb84", "#63be7b"]
                num = pd.to_numeric(s, errors="coerce").to_numpy(dtype="float64", na_value=np.nan)
                for i, v in enumerate(num):
                    if np.isnan(v) or hi == lo:
                        continue
                    if len(colors) == 3 and mid is not None:
                        if v <= mid:
                            t_ = 0 if mid == lo else (v - lo) / (mid - lo)
                            bg[i] = _mix(colors[0], colors[1], t_)
                        else:
                            t_ = 0 if hi == mid else (v - mid) / (hi - mid)
                            bg[i] = _mix(colors[1], colors[2], t_)
                    else:
                        bg[i] = _mix(colors[0], colors[-1], (v - lo) / (hi - lo))
            elif kind == "bars" and data and data[0] is not None:
                lo, hi, _ = data
                num = pd.to_numeric(s, errors="coerce").to_numpy(dtype="float64", na_value=np.nan)
                base = min(lo, 0.0)
                span = (hi - base) or 1.0
                fr = [None if np.isnan(v) else float((v - base) / span) for v in num]
                out[t][1:] = [fr, color]
            elif kind == "threshold":
                m = _threshold(s, rule)
                for i in np.flatnonzero(m):
                    bg[i] = color
            elif kind == "topn" and data is not None:
                num = pd.to_numeric(s, errors="coerce")
                m = (num <= data) if rule.get("bottom") else (num >= data)
                for i in np.flatnonzero(m.fillna(False).to_numpy()):
                    bg[i] = color
            elif kind in ("duplicates", "formula") and data is not None:
                for i in np.flatnonzero(data[pos]):
                    bg[i] = color
    return {k: tuple(v) for k, v in out.items()}


# =============================================================================
# Viewport
# =============================================================================

def viewport(board: Board, card: str, r0: int, r1: int, cols: list[str] | None = None,
             digits: int = 6) -> tuple[dict, bytes]:
    c = board.table(card)
    pos_all = board.view_positions(c)
    n = len(c.df) if pos_all is None else len(pos_all)
    r0 = max(0, int(r0))
    r1 = max(r0, min(int(r1), n))
    pos = np.arange(r0, r1) if pos_all is None else pos_all[r0:r1]
    ids = [i for i in (cols or c.cols.ids()) if i in c.cols.ids()]
    sub = c.df.iloc[pos]
    arrays = {"_row": pa.array(sub.index.to_numpy(dtype="int64"), type=pa.int64())}
    for i in ids:
        arrays[i] = pa.array(format_series(sub[c.cols.name(i)], max(1, min(15, int(digits)))), type=pa.string())
    if c.view.get("formats"):
        fm = apply_formats(board, c, pos, ids)
        for i, v in fm.items():
            bg, bar = v[0], v[1]
            if any(x is not None for x in bg):
                arrays["__bg_" + i] = pa.array(bg, type=pa.string())
            if bar is not None:
                arrays["__bar_" + i] = pa.array(bar, type=pa.float32())
                arrays["__barc_" + i] = pa.array([v[2] or "#3ccf8a"] * len(pos), type=pa.string())
    table = pa.table(arrays)
    sink = io.BytesIO()
    with pa.ipc.new_stream(sink, table.schema) as w:
        w.write_table(table)
    return {"card": card, "version": c.version, "r0": r0, "r1": r1, "nview": n}, sink.getvalue()


# =============================================================================
# Column summaries (stats strip) and unique values (filter popover)
# =============================================================================

def column_summary(board: Board, card: str) -> dict:
    c = board.table(card)
    if c.summary_cache and c.summary_cache[0] == c.version:
        return c.summary_cache[1]
    out = {}
    for i, name in c.cols.pairs:
        s = c.df[name]
        kind = E.kind_of(s)
        d: dict = {"kind": kind, "count": int(s.count()), "missing": int(s.isna().sum())}
        try:
            d["unique"] = int(s.nunique(dropna=True))
        except TypeError:
            d["unique"] = None
        nn = s.dropna()
        if kind in ("int", "float") and len(nn):
            v = nn.astype("float64")
            d.update(min=float(v.min()), max=float(v.max()), mean=float(v.mean()),
                     std=None if len(v) < 2 else float(v.std()))
            if d["unique"] and d["unique"] <= 12:
                vc = v.value_counts().sort_index()
                d["hist"] = [int(x) for x in vc.to_numpy()]
                d["hist_labels"] = [_fmt_float(x) for x in vc.index]
            else:
                cnt, edges = np.histogram(v[np.isfinite(v)], bins=16)
                d["hist"] = [int(x) for x in cnt]
                d["hist_edges"] = [float(x) for x in edges]
        elif kind == "date" and len(nn):
            v = pd.to_datetime(nn)
            d.update(min=str(v.min().date()), max=str(v.max().date()))
            cnt, _ = np.histogram(v.astype("int64"), bins=16)
            d["hist"] = [int(x) for x in cnt]
        elif len(nn):
            vc = nn.astype("str").value_counts().head(5)
            d["top"] = [[k, int(x)] for k, x in vc.items()]
        out[i] = d
    c.summary_cache = (c.version, out)
    return out


def unique_values(board: Board, card: str, col: str, limit: int = 500) -> dict:
    c = board.table(card)
    s = c.df[c.cols.name(col)]
    vc = s.value_counts(dropna=False)
    total = len(vc)
    vc = vc.head(limit)
    kind = E.kind_of(s)
    vals = []
    for k, n in vc.items():
        disp = format_series(pd.Series([k], dtype=s.dtype if kind != "date" else "datetime64[ns]"))[0]
        vals.append({"value": E.jsonable(k), "label": disp, "count": int(n)})
    try:
        vals.sort(key=lambda x: (x["value"] is None, x["value"]))
    except TypeError:
        pass
    out = {"kind": kind, "values": vals, "total": total}
    if kind in ("int", "float") and s.notna().any():
        out.update(min=float(s.min()), max=float(s.max()))
    return out


def join_preview(board: Board, left: str, right: str, on: list) -> dict:
    lc, rc = board.table(left), board.table(right)
    if not on:
        return {}
    lk = [lc.cols.name(a) for a, _ in on]
    rk = [rc.cols.name(b) for _, b in on]
    lkeys = lc.df[lk].drop_duplicates()
    rkeys = rc.df[rk].drop_duplicates()
    try:
        matched = lkeys.merge(rkeys, left_on=lk, right_on=rk, how="inner")
    except (ValueError, TypeError) as e:
        raise CommandError(f"These key columns cannot be matched: {e}") from None
    lm = lc.df.merge(matched[lk], on=lk, how="inner") if len(matched) else lc.df.iloc[:0]
    rm = rc.df.merge(matched[rk].rename(columns=dict(zip(rk, rk))), on=rk, how="inner") if len(matched) else rc.df.iloc[:0]
    return {"left_rows": len(lc.df), "right_rows": len(rc.df), "left_matched": len(lm),
            "right_matched": len(rm), "distinct_keys_matched": len(matched)}
