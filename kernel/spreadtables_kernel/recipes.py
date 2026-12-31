"""Derived-table recipes and view filters.

A recipe is a dict {"op": ..., "inputs": [card ids], ...params}; parameters refer to
columns by id. `run()` computes the result and returns (DataFrame, list of code lines).
The code uses `{in0}`, `{in1}` placeholders for the input variables and `out` for the result.
"""

from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from . import formula as F
from . import helpers
from . import names as N

AGGS = ("sum", "mean", "median", "min", "max", "count", "size", "nunique", "std", "var", "first", "last")

OPS = ("pivot", "melt", "group_by", "join", "concat", "transpose", "dedupe", "view", "summary")

PCA_PARAMS = ("components", "method", "standardize", "outlier_pct", "flag_pct", "strength", "iterations")


class RecipeError(ValueError):
    pass


ColName = Callable[[str, str], str]  # (card id, col id) -> name


def _names(colname: ColName, card: str, ids) -> list[str]:
    return [colname(card, c) for c in ids]


def _bin(src: pd.DataFrame, name: str, spec: dict, var: str, code: list[str], used: set[str], wvar: str = "w"):
    """Replace a key column by its bin starts (SPEC 17.4). Returns (frame, key name, width or
    period) and adds the matching code. Numbers: {"width": w} or {"count": n}; dates:
    {"period": "day" | "week" | "month" | "quarter" | "year"}."""
    s = src[name]
    used.add("bin_start")
    if spec.get("period"):
        if not pd.api.types.is_datetime64_any_dtype(s.dtype):
            raise RecipeError(f"“{name}” is not a date column, so it cannot be grouped by {spec['period']}.")
        period = spec["period"]
        if period not in helpers.PERIODS:
            raise RecipeError(f"Unknown period {period}.")
        key = f"{name} ({period})"
        out = src.assign(**{key: helpers.bin_start(s, period=period)}).drop(columns=[name])
        code.append(f"{var} = {var}.assign(**{{{key!r}: bin_start({var}[{name!r}], period={period!r})}})"
                    f".drop(columns=[{name!r}])")
        return out, key, period
    if not pd.api.types.is_numeric_dtype(s.dtype) or pd.api.types.is_bool_dtype(s.dtype):
        raise RecipeError(f"“{name}” is not a number column, so it cannot be put in ranges.")
    if spec.get("width"):
        w = float(spec["width"])
        if w <= 0:
            raise RecipeError("The bin width must be above zero.")
        wcode = repr(w)
    else:
        used.add("nice_width")
        w = helpers.nice_width(s.dropna(), int(spec.get("count") or 10))
        wcode = f"nice_width({var}[{name!r}].dropna(), {int(spec.get('count') or 10)})"
    key = f"{name} from"
    out = src.assign(**{key: helpers.bin_start(s, width=w)}).drop(columns=[name])
    code.append(f"{wvar} = {wcode}")
    code.append(f"{var} = {var}.assign(**{{{key!r}: bin_start({var}[{name!r}], width={wvar})}})"
                f".drop(columns=[{name!r}])")
    return out, key, w


def _with_bins(r: dict, src: pd.DataFrame, names: list[str], ids: list[str], code: list[str], used: set[str]):
    """Bin the key columns that have a bin setting; returns (frame, new key names, {key: width})."""
    bins = r.get("bins") or {}
    if not any(i in bins for i in ids):
        return src, names, {}
    code.append("src = {in0}")
    out, keys, widths = src, [], {}
    for name, cid in zip(names, ids):
        if cid in bins and bins[cid]:
            wvar = f"w{len(widths) + 1}"
            out, key, w = _bin(out, name, bins[cid], "src", code, used, wvar)
            keys.append(key)
            if not isinstance(w, str):
                widths[key] = (w, wvar)
        else:
            keys.append(name)
    return out, keys, widths


def run(r: dict, inputs: list[pd.DataFrame], colname: ColName) -> tuple[pd.DataFrame, list[str], set[str]]:
    """Returns (result, code lines, helper names used)."""
    op = r["op"]
    ins = r["inputs"]
    helpers_used: set[str] = set()
    if op == "pivot":
        src = inputs[0]
        idx = _names(colname, ins[0], r.get("index", []))
        cols = _names(colname, ins[0], r.get("columns", []))
        vals = _names(colname, ins[0], r.get("values", []))
        twice = next((n for n in idx if n in cols), None)
        if twice:
            raise RecipeError(f"“{twice}” is in both the rows and the columns of this pivot; "
                              "use it in only one of them.")
        pre: list[str] = []
        src, keys, _w = _with_bins(r, src, idx + cols, list(r.get("index", [])) + list(r.get("columns", [])), pre,
                                   helpers_used)
        idx, cols = keys[:len(idx)], keys[len(idx):]
        for v in vals:
            if v not in src.columns:   # a binned key, which its bins replaced
                src = src.assign(**{v: inputs[0][v]})
                pre.append(f"src = src.assign(**{{{v!r}: {{in0}}[{v!r}]}})")
        agg = r.get("agg", "sum")
        if agg not in AGGS:
            raise RecipeError(f"Unknown aggregation {agg}.")
        if not cols:
            raise RecipeError("Choose at least one column whose values become the new columns.")
        if not vals:
            raise RecipeError("Choose at least one value column.")
        values_arg = vals[0] if len(vals) == 1 else vals
        # a key that is also a value goes in as data: pandas fails on a name used twice
        var = "src" if pre else "{in0}"
        by = {k: src[k] if k in vals else k for k in idx + cols}
        text = {k: f"{var}[{k!r}]" if k in vals else repr(k) for k in by}
        out = src.pivot_table(index=[by[k] for k in idx] or None, columns=[by[k] for k in cols], values=values_arg,
                              aggfunc=agg, observed=True)
        if idx:
            out = out.reset_index()
        out = helpers.flat_columns(out)
        helpers_used.add("flat_columns")
        code = pre + [f"out = {var}.pivot_table(index=[{', '.join(text[k] for k in idx)}], "
                      f"columns=[{', '.join(text[k] for k in cols)}], "
                      f"values={values_arg!r}, aggfunc={agg!r}, observed=True)" + (".reset_index()" if idx else ""),
                      "out = flat_columns(out)"]
        if r.get("fill") is not None:
            out = out.fillna(r["fill"])
            code.append(f"out = out.fillna({r['fill']!r})")
    elif op == "melt":
        src = inputs[0]
        ids = _names(colname, ins[0], r.get("id_vars", []))
        vv = _names(colname, ins[0], r.get("value_vars", [])) or None
        var_name = r.get("var_name") or "variable"
        value_name = r.get("value_name") or "value"
        out = src.melt(id_vars=ids, value_vars=vv, var_name=var_name, value_name=value_name)
        code = [f"out = {{in0}}.melt(id_vars={ids!r}, value_vars={vv!r}, var_name={var_name!r}, "
                f"value_name={value_name!r})"]
    elif op == "group_by":
        src = inputs[0]
        keys = _names(colname, ins[0], r.get("keys", []))
        pre = []
        src, keys, widths = _with_bins(r, src, keys, list(r.get("keys", [])), pre, helpers_used)
        spec: dict[str, tuple[str, str]] = {}
        taken = list(keys)
        for a in r.get("aggs", []):
            col = colname(ins[0], a["col"])
            fn = a.get("fn", "mean")
            if fn not in AGGS:
                raise RecipeError(f"Unknown aggregation {fn}.")
            nm = N.unique(N.normalize(a.get("name") or (f"{col} {fn}" if fn != "size" else "rows")), taken)
            taken.append(nm)
            spec[nm] = (col, fn)
        if not keys:
            raise RecipeError("Choose at least one column to group by.")
        if not spec:
            spec = {"rows": (keys[0], "size")}
        out = src.groupby(keys, as_index=False, dropna=False, observed=True).agg(**spec)
        code = pre + [f"out = {'src' if pre else '{in0}'}.groupby({keys!r}, as_index=False, dropna=False, "
                      f"observed=True).agg(**{spec!r})"]
        for key, (w, wvar) in widths.items():
            # the end of each number range, next to its start
            to = key[: -len(" from")] + " to"
            pos = list(out.columns).index(key) + 1
            out.insert(pos, to, out[key] + w)
            code.append(f"out.insert({pos}, {to!r}, out[{key!r}] + {wvar})")
    elif op == "join":
        left, right = inputs[0], inputs[1]
        lon = _names(colname, ins[0], [p[0] for p in r.get("on", [])])
        ron = _names(colname, ins[1], [p[1] for p in r.get("on", [])])
        if not lon:
            raise RecipeError("Choose at least one pair of key columns.")
        how = r.get("how", "inner")
        suffixes = tuple(r.get("suffixes") or ("_left", "_right"))
        out = left.merge(right, how=how, left_on=lon, right_on=ron, suffixes=suffixes)
        if lon == ron:
            code = [f"out = {{in0}}.merge({{in1}}, how={how!r}, on={lon!r}, suffixes={suffixes!r})"]
        else:
            code = [f"out = {{in0}}.merge({{in1}}, how={how!r}, left_on={lon!r}, right_on={ron!r}, "
                    f"suffixes={suffixes!r})"]
    elif op == "concat":
        out = pd.concat(inputs, ignore_index=True)
        code = ["out = pd.concat([" + ", ".join("{in%d}" % i for i in range(len(inputs))) + "], ignore_index=True)"]
    elif op == "transpose":
        src = inputs[0]
        hdr = r.get("header")
        if hdr:
            h = colname(ins[0], hdr)
            out = src.set_index(h).T.rename_axis("column").reset_index()
            code = [f"out = {{in0}}.set_index({h!r}).T.rename_axis('column').reset_index()"]
        else:
            out = src.T.rename_axis("column").reset_index()
            code = ["out = {in0}.T.rename_axis('column').reset_index()"]
        out = helpers.flat_columns(out)
        helpers_used.add("flat_columns")
        code.append("out = flat_columns(out)")
    elif op == "dedupe":
        src = inputs[0]
        subset = _names(colname, ins[0], r.get("subset", [])) or None
        keep = r.get("keep", "first")
        keep_arg = False if keep in ("none", False) else keep
        out = src.drop_duplicates(subset=subset, keep=keep_arg)
        code = [f"out = {{in0}}.drop_duplicates(subset={subset!r}, keep={keep_arg!r})"]
    elif op == "view":
        src = inputs[0]
        mask, mcode = filter_mask(src, r.get("filters", {}), lambda c: colname(ins[0], c), "{in0}")
        if r.get("_rows"):
            # the row filter, already evaluated by the board (it needs the formula namespace)
            rmask, rcode = r["_rows"]
            mask = rmask if mask is None else (mask & rmask)
            mcode = rcode if not mcode else f"({mcode}) & {rcode}"
        out = src if mask is None else src[mask]
        code = [f"out = {{in0}}[{mcode}]"] if mask is not None else ["out = {in0}.copy()"]
        sort = r.get("sort", [])
        if sort:
            by = [colname(ins[0], c) for c, _ in sort]
            asc = [bool(a) for _, a in sort]
            out = out.sort_values(by, ascending=asc, kind="stable", na_position="last")
            code.append(f"out = out.sort_values({by!r}, ascending={asc!r}, kind='stable', na_position='last')")
    elif op == "fit":
        src = inputs[0]
        cols = _names(colname, ins[0], r.get("cols", []))
        fams = [f for f in r.get("families", []) if f in helpers.FIT_FAMILIES]
        if not cols:
            raise RecipeError("Choose at least one number column to fit.")
        if not fams:
            raise RecipeError("Choose at least one distribution.")
        by = colname(ins[0], r["by"]) if r.get("by") else None
        out = helpers.fit_table(src, cols, fams, by)
        code = [f"out = fit_table({{in0}}, {cols!r}, {fams!r}, by={by!r})"]
        helpers_used.add("fit_table")
    elif op == "pca":
        cols = _names(colname, ins[0], r.get("cols", []))
        params = {k: r[k] for k in PCA_PARAMS if r.get(k) is not None}
        try:
            out = helpers.pca_table(inputs[0], cols, **params)
        except ValueError as e:
            raise RecipeError(str(e)) from None
        code = [f"out = pca_table({{in0}}, {cols!r}, " + ", ".join(f"{k}={v!r}" for k, v in params.items()) + ")"]
        helpers_used.add("pca_table")
    elif op in ("clean", "sample", "simulate"):
        # a Cleaned or Sample table: run by the board (their steps are formulas), see
        # cleaning.py and sampling.py
        out, code, used = r["_clean"]
        helpers_used |= used
    elif op == "summary":
        out = helpers.summary(inputs[0])
        helpers_used.add("summary")
        code = ["out = summary({in0})"]
    else:
        raise RecipeError(f"Unknown operation {op}.")

    # clean the column labels (SPEC 7.2) and keep the code in step
    raw = list(out.columns)
    clean, _changes = N.dedupe(raw)
    if clean != [str(c) for c in raw] or any(not isinstance(c, str) for c in raw):
        out = out.copy() if out is inputs[0] else out
        out.columns = clean
        if clean != [str(c) for c in raw]:
            code.append(f"out.columns = {clean!r}")
    return out, code, helpers_used


def renamed_outputs(r: dict, old: list[dict[str, str]], new: list[dict[str, str]], outputs) -> dict[str, str]:
    """{output column: its new name} after source columns were renamed. `old`, `new`: per input,
    col id -> name; `outputs`: the output names so far."""
    if r["op"] == "join":
        def result(names):
            # a pair of keys with one name is one column; other shared names get a suffix
            keys = {names[0].get(a) for a, b in r.get("on", []) if names[0].get(a) == names[1].get(b)}
            both = (set(names[0].values()) & set(names[1].values())) - keys
            suffixes = r.get("suffixes") or ("_left", "_right")
            return {(side, i): n + suffixes[side] if n in both else n
                    for side in (0, 1) for i, n in names[side].items()}
        was, now = result(old), result(new)
        return {n: now[k] for k, n in was.items() if now.get(k, n) != n}
    renamed = [(n, b[i]) for a, b in zip(old, new) for i, n in a.items() if b.get(i, n) != n]
    if r["op"] == "pca":
        def free(name, names):   # the name pca_table gives a new column
            while name in names:
                name += "_"
            return name
        a, b = set(old[0].values()), set(new[0].values())
        made = [f"PC{j + 1}" for j in range(len(r["cols"]))] + ["distance", "outlier", "bad cells"]
        return dict(renamed) | {free(n, a): free(n, b) for n in made if free(n, a) != free(n, b)}
    renamed.sort(key=lambda x: -len(x[0]))
    moves = {}
    for o in outputs:
        for was, now in renamed:
            # the column itself, or a name built on it: "x mean", "x from", "x · 2024"
            if o == was or o.startswith(was + " "):
                moves[o] = now + o[len(was):]
                break
    return moves


def input_columns_used(r: dict) -> dict[str, set[str]]:
    """card id -> column ids the recipe depends on (for lineage highlighting)."""
    ins = r["inputs"]
    used: dict[str, set[str]] = {c: set() for c in ins}
    op = r["op"]
    first = used[ins[0]] if ins else set()
    if op in ("sample", "clean"):
        return used   # their formulas name columns by name; nothing to highlight by id
    for k in ("index", "columns", "values", "id_vars", "value_vars", "keys", "subset", "cols"):
        first.update(x for x in r.get(k, []) if isinstance(x, str))
    for a in r.get("aggs", []):
        first.add(a["col"])
    if r.get("header"):
        first.add(r["header"])
    if op == "join":
        for lc, rc in r.get("on", []):
            used[ins[0]].add(lc)
            used[ins[1]].add(rc)
    if op == "view":
        first.update(r.get("filters", {}).keys())
        if r.get("rows", {}).get("ast"):
            first.update(F.reference_details(r["rows"]["ast"])[0])
        first.update(c for c, _ in r.get("sort", []))
    return used


# ---- filters (also used for the live view) -----------------------------------------------

def filter_mask(df: pd.DataFrame, filters: dict, colname: Callable[[str], str], var: str = "df"):
    """Boolean mask for the filters, plus its pandas code. (None, '') when no filter."""
    mask = None
    parts: list[str] = []
    for cid, f in filters.items():
        name = colname(cid)
        s = df[name]
        ref = f"{var}[{name!r}]"
        kind = f.get("kind")
        if kind == "values":
            vals = f.get("values", [])
            non_null = [v for v in vals if v is not None]
            if pd.api.types.is_datetime64_any_dtype(s.dtype):
                non_null = [pd.Timestamp(v) for v in non_null]
            m = s.isin(non_null)
            c = f"{ref}.isin({non_null!r})"
            if any(v is None for v in vals):
                m = m | s.isna()
                c = f"({c} | {ref}.isna())"
            if f.get("exclude"):
                # "all except": stays short however many distinct values the column has
                m = ~m
                c = f"~{c}"
        elif kind == "range":
            lo, hi = f.get("min"), f.get("max")
            m = pd.Series(True, index=df.index)
            cs = []
            dates = pd.api.types.is_datetime64_any_dtype(s.dtype)

            def lit(v):
                return f"pd.Timestamp({str(pd.Timestamp(v))!r})" if dates else repr(v)
            if lo is not None:
                m &= s >= (pd.Timestamp(lo) if dates else lo)
                cs.append(f"({ref} >= {lit(lo)})")
            if hi is not None:
                # "below": the upper end is left out, as for a bin [from, to)
                if f.get("below"):
                    m &= s < (pd.Timestamp(hi) if dates else hi)
                    cs.append(f"({ref} < {lit(hi)})")
                else:
                    m &= s <= (pd.Timestamp(hi) if dates else hi)
                    cs.append(f"({ref} <= {lit(hi)})")
            m = m.fillna(False)
            c = " & ".join(cs) or "True"
        elif kind == "text":
            q = f.get("q", "")
            rx = bool(f.get("regex"))
            m = s.astype("str").str.contains(q, case=False, regex=rx, na=False)
            c = f"{ref}.astype('str').str.contains({q!r}, case=False, regex={rx}, na=False)"
        elif kind == "null":
            m, c = s.isna(), f"{ref}.isna()"
        elif kind == "notnull":
            m, c = s.notna(), f"{ref}.notna()"
        else:
            continue
        m = m.fillna(False).astype(bool)
        mask = m if mask is None else (mask & m)
        parts.append(c if len(filters) == 1 else f"({c})")
    if mask is None:
        return None, ""
    return mask.to_numpy(), " & ".join(parts)


def view_positions(df: pd.DataFrame, view: dict, colname: Callable[[str], str]) -> np.ndarray | None:
    """Row positions of the table as shown (filtered, then sorted). None = identity."""
    mask, _ = filter_mask(df, view.get("filters", {}), colname)
    sort = view.get("sort", [])
    if mask is None and not sort:
        return None
    pos = np.arange(len(df)) if mask is None else np.flatnonzero(mask)
    if sort:
        by = [colname(c) for c, _ in sort]
        asc = [bool(a) for _, a in sort]
        sub = df.iloc[pos][by]
        sub.index = pos
        pos = sub.sort_values(by, ascending=asc, kind="stable", na_position="last").index.to_numpy()
    return pos
