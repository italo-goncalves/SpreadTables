"""Data for plot cards (SPEC section 9).

The kernel returns rows with safe field names (x, y, series, color, size, …) so that
column names with spaces, dots or brackets never reach Vega-Lite field strings. The UI
builds the Vega-Lite spec (it owns the theme).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import edits as E
from .board import Board, CommandError, PlotCard

MAX_POINTS = 20_000
MARKS = ("point", "line", "bar", "area", "histogram", "box", "heatmap")
AGGS = ("none", "sum", "mean", "median", "min", "max", "count")
LOG_MARKS = ("point", "line", "area")   # marks that may use log axes (spec "xlog", "ylog")


def _val(v):
    return E.jsonable(v)


def fit_plot_data(board: Board, t, spec: dict, mark: str) -> dict:
    """A fit table's plots (SPEC 17.8): the histogram with the best fitted densities, or a
    Q–Q plot of the best family. With groups, the first group (or spec["group"])."""
    from scipy import stats  # noqa: F401 - the distributions below
    from .helpers import frozen
    r = t.origin["recipe"]
    src = board.table(r["inputs"][0])
    fits = t.df
    cols = list(dict.fromkeys(fits["column"].tolist()))
    colname = spec.get("fitcol") if spec.get("fitcol") in cols else cols[0]
    by = src.cols.name(r["by"]) if r.get("by") else None
    sel = fits["column"] == colname
    data = src.df
    title = colname
    if by is not None:
        groups = list(dict.fromkeys(fits.loc[sel, by].tolist()))
        g = spec.get("group") if spec.get("group") in groups else groups[0]
        sel &= fits[by] == g
        data = data[data[by] == g]
        title = f"{colname} ({by} = {g})"
    x = pd.to_numeric(data[colname], errors="coerce").dropna().to_numpy(dtype="float64")
    ok = fits[sel & fits["draw"].notna()]
    names = {"normal": ("mean", "sd"), "lognormal": ("meanlog", "sdlog"), "gamma": ("shape", "scale"),
             "weibull": ("shape", "scale"), "exponential": ("rate",), "uniform": ("low", "high"),
             "triangular": ("low", "mode", "high"), "beta": ("a", "b"), "poisson": ("rate",),
             "negbinomial": ("successes", "p"), "geometric": ("p",), "bernoulli": ("p",)}
    discrete = {"poisson", "negbinomial", "geometric", "bernoulli"}
    if not len(x) or not len(ok):
        raise CommandError("Nothing was fitted to plot for this column.")
    best = ok.head(3)
    dists = [(row["family"], frozen(row["family"], *[row[n] for n in names[row["family"]]])) for _, row in best.iterrows()]
    if mark == "qq":
        fam, d = dists[0]
        xs = np.sort(x)
        q = d.ppf((np.arange(1, len(xs) + 1) - 0.5) / len(xs))
        rows = [{"x": float(a), "y": float(b)} for a, b in zip(q, xs) if np.isfinite(a)]
        return {"mark": "qq", "rows": rows, "fields": {"x": {"title": f"{fam} quantiles", "kind": "float"},
                                                       "y": {"title": title, "kind": "float"}},
                "family": fam, "total": len(xs), "sampled": None, "series": []}
    edges = np.histogram_bin_edges(x, bins=int(spec.get("bins") or 30))
    dens, _ = np.histogram(x, bins=edges, density=True)
    bars = [{"x0": float(edges[i]), "x1": float(edges[i + 1]), "density": float(dens[i])} for i in range(len(dens))]
    grid = np.linspace(edges[0], edges[-1], 200)
    curves = []
    for fam, d in dists:
        if fam in discrete:
            ks = np.arange(np.floor(edges[0]), np.ceil(edges[-1]) + 1)
            curves += [{"x": float(k), "y": float(d.pmf(k)), "family": fam} for k in ks]
        else:
            curves += [{"x": float(a), "y": float(b), "family": fam} for a, b in zip(grid, d.pdf(grid))
                       if np.isfinite(b)]
    return {"mark": "fit", "rows": bars, "curves": curves, "families": [f for f, _ in dists],
            "fields": {"x": {"title": title, "kind": "float"}}, "total": len(x), "sampled": None, "series": []}


def plot_data(board: Board, card: str) -> dict:
    p = board.card(card)
    if not isinstance(p, PlotCard):
        raise CommandError("That is not a plot.")
    if not p.input:
        raise CommandError("Choose a table to plot.")
    t = board.table(p.input)
    spec = p.spec
    mark = spec.get("mark", "point")
    if mark in ("fit", "qq"):
        if not (t.derived and t.origin["recipe"].get("op") == "fit"):
            raise CommandError("Fitted-density and Q–Q plots show a fit table (Fit distributions…).")
        return fit_plot_data(board, t, spec, mark)
    if mark not in MARKS:
        raise CommandError(f"Unknown mark {mark}.")
    ids = t.cols.ids()

    def col(cid):
        if cid is None:
            return None
        if cid not in ids:
            raise CommandError("A column used by this plot no longer exists.")
        return t.cols.name(cid)

    x = col(spec.get("x"))
    ys = [col(c) for c in spec.get("y", []) if c]
    color = col(spec.get("color"))
    size = col(spec.get("size"))
    agg = spec.get("agg", "none")
    df = t.df
    total = len(df)
    if x is None:
        raise CommandError("Choose a column for x.")
    kinds = {c: E.kind_of(df[c]) for c in [x, *ys, color, size] if c}
    fields = {"x": {"title": x, "col": spec.get("x"), "kind": kinds[x]}}
    series = []
    sampled = None

    # long form: one row per (x, series)
    if mark == "histogram":
        base = df[[x] + ([color] if color else [])].dropna(subset=[x])
        groups = base.groupby(color, dropna=False, observed=True) if color else [(None, base)]
        vals = pd.to_numeric(base[x], errors="coerce").dropna()
        if kinds[x] in ("int", "float") and len(vals):
            bins = int(spec.get("bins") or 20)
            edges = np.histogram_bin_edges(vals.astype("float64"), bins=bins)
            rows = []
            for g, sub in groups:
                cnt, _ = np.histogram(pd.to_numeric(sub[x], errors="coerce").dropna().astype("float64"), bins=edges)
                for i, n in enumerate(cnt):
                    rows.append({"x0": float(edges[i]), "x1": float(edges[i + 1]), "count": int(n),
                                 "series": _val(g) if color else None})
            fields["series"] = {"title": color, "col": spec.get("color")} if color else None
            return {"mark": mark, "rows": rows, "fields": fields, "binned": True, "total": total,
                    "sampled": None, "series": []}
        # categorical histogram == count bar
        mark, agg, ys = "bar", "count", []

    if ys:
        long = []
        for yc in ys:
            keep = [x, yc] + ([size] if size else []) + ([color] if color and len(ys) == 1 else [])
            part = df[keep].rename(columns={x: "x", yc: "y", **({size: "size"} if size else {}),
                                            **({color: "color"} if color and len(ys) == 1 else {})})
            part["series"] = yc
            long.append(part)
            series.append({"name": yc, "col": next(i for i, n in t.cols.pairs if n == yc)})
        data = pd.concat(long, ignore_index=True)
        fields["y"] = {"title": ys[0] if len(ys) == 1 else "value", "kind": kinds[ys[0]],
                       "col": spec["y"][0] if len(ys) == 1 else None}
    else:
        keep = [x] + ([color] if color else []) + ([size] if size else [])
        data = df[keep].rename(columns={x: "x", **({color: "color"} if color else {}), **({size: "size"} if size else {})})
        data["series"] = None
        if agg == "none" and mark not in ("box", "point"):
            agg = "count"
    if color and len(ys) <= 1:
        fields["color"] = {"title": color, "col": spec.get("color"), "kind": kinds[color]}
    if size:
        fields["size"] = {"title": size, "col": spec.get("size")}
    if len(ys) > 1:
        fields["series"] = {"title": "series"}

    # log axes (point, line and area): zero and negative values have no place on them
    dropped = 0
    if mark in LOG_MARKS:
        for axis, key in (("x", "xlog"), ("y", "ylog")):
            if spec.get(key) and axis in data.columns and fields.get(axis, {}).get("kind") in ("int", "float"):
                v = pd.to_numeric(data[axis], errors="coerce")
                bad = v.notna() & (v <= 0)
                dropped += int(bad.sum())
                data = data[~bad]
                fields[axis]["log"] = True
    if dropped:
        fields["log_dropped"] = dropped

    if mark == "heatmap":
        ycol = "y" if ys else None
        if ycol is None:
            raise CommandError("A heatmap needs x and y.")
        d = data.dropna(subset=["x", "y"])
        bx = _binned(d["x"])
        by = _binned(d["y"])
        g = pd.DataFrame({"x": bx, "y": by})
        out = g.groupby(["x", "y"], observed=True).size().reset_index(name="count")
        rows = [{"x": _val(a), "y": _val(b), "count": int(c)} for a, b, c in out.itertuples(index=False)]
        return {"mark": mark, "rows": rows, "fields": fields, "total": total, "sampled": None, "series": series}

    if agg != "none":
        keys = ["x", "series"] + (["color"] if "color" in data.columns else [])
        if agg == "count":
            out = data.groupby(keys, dropna=False, observed=True).size().reset_index(name="y")
        else:
            out = data.groupby(keys, dropna=False, observed=True)["y"].agg(agg).reset_index()
        data = out
        fields.setdefault("y", {"title": "count", "kind": "int"})
        if agg != "count":
            fields["y"]["title"] = f"{agg} of {fields['y']['title']}"
        else:
            fields["y"]["title"] = "count" if not ys else f"count of {fields['y']['title']}"
        fields["agg"] = agg
        fields["y"]["col"] = None   # an aggregate, not a column's own values
    elif len(data) > MAX_POINTS:
        sampled = {"shown": MAX_POINTS, "of": len(data)}
        data = data.sample(MAX_POINTS, random_state=0)
    if mark in ("line", "area"):
        data = data.sort_values("x", kind="stable")
    rows = data.replace({np.nan: None}).to_dict(orient="records")
    rows = [{k: _val(v) for k, v in r.items()} for r in rows]
    return {"mark": mark, "rows": rows, "fields": fields, "total": total, "sampled": sampled, "series": series}


def _binned(s: pd.Series, bins: int = 24):
    if E.kind_of(s) in ("int", "float") and s.nunique() > bins:
        cut = pd.cut(pd.to_numeric(s), bins=bins)
        return cut.map(lambda iv: float(iv.mid)).astype("float64")
    return s.astype("str")
