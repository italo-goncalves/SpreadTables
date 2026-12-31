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
MARKS = ("point", "line", "bar", "area", "histogram", "box", "heatmap", "pairs")
AGGS = ("none", "sum", "mean", "median", "min", "max", "count")
PAIRS_POINTS = 4_000
MAX_PAIRS = 8
MAX_PANELS = 40
FACETS = {"facet_col": "fcol", "facet_row": "frow", "facet_wrap": "fwrap"}   # spec key -> field in the rows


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
    if mark not in (*MARKS, "pca"):
        raise CommandError(f"Unknown mark {mark}.")
    ids = t.cols.ids()

    def col(cid):
        if cid is None:
            return None
        if cid not in ids:
            raise CommandError("A column used by this plot no longer exists.")
        return t.cols.name(cid)

    if mark == "pairs":
        return pairs_data(t, spec, col)
    if mark == "pca":
        return pca_plot_data(t, spec)
    x = col(spec.get("x"))
    ys = [col(c) for c in spec.get("y", []) if c]
    color = col(spec.get("color"))
    size = col(spec.get("size"))
    agg = spec.get("agg", "none")
    df = t.df
    total = len(df)
    if x is None:
        raise CommandError("Choose a column for x.")
    facets = {k: col(spec.get(s)) for s, k in FACETS.items() if spec.get(s)}   # field -> column name
    kinds = {c: E.kind_of(df[c]) for c in [x, *ys, color, size] if c}
    fields = {"x": {"title": x, "col": spec.get("x"), "kind": kinds[x]}}
    panels = 1
    for s, k in FACETS.items():
        if k in facets:
            u = df[facets[k]].drop_duplicates()
            panels *= len(u)
            if panels > MAX_PANELS:
                raise CommandError(f"“{facets[k]}” would make {panels:,} panels; a plot shows at most {MAX_PANELS}. "
                                   "Choose a column with fewer different values.")
            values = sorted((_val(v) for v in u.dropna()), key=lambda v: (type(v).__name__, v)) + ([None] if u.isna().any() else [])
            fields[k] = {"title": facets[k], "col": spec[s], "values": values}
    series = []
    sampled = None
    numeric = ("int", "float")
    # one column may fill several roles (x and also y or colour), so each role is a column of its own

    def frame(**roles):
        return pd.DataFrame({k: df[c] for k, c in {**roles, **facets}.items() if c})

    # log axes: zero and negative values have no place on them
    dropped = 0

    def drop_log(data, axis):
        nonlocal dropped
        bad = pd.to_numeric(data[axis], errors="coerce") <= 0
        bad = bad.fillna(False).astype(bool)
        dropped += int(bad.sum())
        fields[axis]["log"] = True
        return data[~bad]

    # x is a category, not a number axis, for bars and for boxes with a y
    xlog = bool(spec.get("xlog")) and kinds[x] in numeric and mark != "bar" and not (mark == "box" and ys)
    ylog = bool(spec.get("ylog"))

    # long form: one row per (x, series)
    if mark == "histogram":
        base = frame(x=x, series=color).dropna(subset=["x"])
        if xlog:
            base = drop_log(base, "x")
            if dropped:
                fields["log_dropped"] = dropped
        keys = [k for k in ("series", *facets) if k in base.columns]
        if kinds[x] in numeric and len(base):
            base["x"] = pd.to_numeric(base["x"]).astype("float64")
            edges = _edges(base["x"].to_numpy(), int(spec.get("bins") or 20), xlog)
            rows = []
            for g, sub in (base.groupby(keys, dropna=False, observed=True) if keys else [((), base)]):
                cnt, _ = np.histogram(sub["x"], bins=edges)
                same = {"series": None, **{k: _val(v) for k, v in zip(keys, g)}}
                rows += [{"x0": float(edges[i]), "x1": float(edges[i + 1]), "count": int(n), **same}
                         for i, n in enumerate(cnt)]
            fields["series"] = {"title": color, "col": spec.get("color")} if color else None
            fields["y"] = {"title": "count", "kind": "int", "col": None, "log": ylog}
            return {"mark": mark, "rows": rows, "fields": fields, "binned": True, "total": total,
                    "sampled": None, "series": []}
        # categorical histogram == count bar
        mark, agg, ys = "bar", "count", []

    if ys:
        long = []
        for yc in ys:
            part = frame(x=x, y=yc, size=size, color=color if len(ys) == 1 else None)
            part["series"] = yc
            long.append(part)
            series.append({"name": yc, "col": next(i for i, n in t.cols.pairs if n == yc)})
        data = pd.concat(long, ignore_index=True)
        fields["y"] = {"title": ys[0] if len(ys) == 1 else "value", "kind": kinds[ys[0]],
                       "col": spec["y"][0] if len(ys) == 1 else None}
    else:
        data = frame(x=x, color=color, size=size)
        data["series"] = None
        if agg == "none" and mark not in ("box", "point"):
            agg = "count"
    if color and len(ys) <= 1:
        fields["color"] = {"title": color, "col": spec.get("color"), "kind": kinds[color]}
    if size:
        fields["size"] = {"title": size, "col": spec.get("size")}
    if len(ys) > 1:
        fields["series"] = {"title": "series"}
    if xlog:
        data = drop_log(data, "x")

    if mark == "heatmap":
        if not ys:
            raise CommandError("A heatmap needs x and y.")
        ylog = ylog and fields["y"]["kind"] in numeric
        if ylog:
            data = drop_log(data, "y")
        if dropped:
            fields["log_dropped"] = dropped
        d = data.dropna(subset=["x", "y"])
        g = pd.DataFrame({"x": _binned(d["x"], log=xlog), "y": _binned(d["y"], log=ylog), **{k: d[k] for k in facets}})
        out = g.groupby(["x", "y", *facets], observed=True, dropna=False).size().reset_index(name="count")
        rows = [{k: _val(v) for k, v in r.items()} for r in out.to_dict(orient="records")]
        return {"mark": mark, "rows": rows, "fields": fields, "total": total, "sampled": None, "series": series}

    if agg != "none":
        keys = ["x", "series", *facets] + (["color"] if "color" in data.columns else [])
        if agg == "count":
            out = data.groupby(keys, dropna=False, observed=True).size().reset_index(name="y")
        else:
            out = data.groupby(keys, dropna=False, observed=True)["y"].agg(agg).reset_index()
        data = out
        fields.setdefault("y", {"title": "count", "kind": "int"})
        if agg != "count":
            fields["y"]["title"] = f"{agg} of {fields['y']['title']}"
        else:
            fields["y"].update(title="count" if not ys else f"count of {fields['y']['title']}", kind="int")
        fields["agg"] = agg
        fields["y"]["col"] = None   # an aggregate, not a column's own values
    # after aggregating: a sum or mean on a log axis still uses every value
    if ylog and fields.get("y", {}).get("kind") in numeric:
        data = drop_log(data, "y")
    if dropped:
        fields["log_dropped"] = dropped
    if agg == "none" and len(data) > MAX_POINTS:
        sampled = {"shown": MAX_POINTS, "of": len(data)}
        data = data.sample(MAX_POINTS, random_state=0)
    if mark in ("line", "area"):
        data = data.sort_values("x", kind="stable")
    return {"mark": mark, "rows": _rows(data), "fields": fields, "total": total, "sampled": sampled, "series": series}


def _rows(data: pd.DataFrame) -> list[dict]:
    rows = data.replace({np.nan: None}).to_dict(orient="records")
    return [{k: _val(v) for k, v in r.items()} for r in rows]


def pairs_data(t, spec: dict, col) -> dict:
    """A pairs plot: every pair of the chosen number columns (fields v0, v1, …), and the
    histogram of each. Without a choice, the first four number columns."""
    df = t.df
    num = [i for i in t.cols.ids() if t.kind_of(i) in ("int", "float")]
    ids = [i for i in spec.get("vars") or num[:4] if col(i) and i in num]
    if len(ids) < 2:
        raise CommandError("Choose at least two number columns for a pairs plot.")
    if len(ids) > MAX_PAIRS:
        raise CommandError(f"A pairs plot shows at most {MAX_PAIRS} columns; {len(ids)} are chosen.")
    color = col(spec.get("color"))
    out, dims, dropped = {}, [], 0
    for k, i in enumerate(ids):
        v = pd.to_numeric(df[col(i)], errors="coerce").astype("float64").replace([np.inf, -np.inf], np.nan)
        log = i in (spec.get("logs") or [])
        if log:
            dropped += int((v <= 0).sum())
            v = v.where(v > 0)
        ok = v.dropna().to_numpy()
        hist = []
        if len(ok):
            edges = _edges(ok, 20, log)
            hist = [{"x0": float(edges[j]), "x1": float(edges[j + 1]), "count": int(n)}
                    for j, n in enumerate(np.histogram(ok, bins=edges)[0])]
        out[f"v{k}"] = v
        dims.append({"title": col(i), "col": i, "log": log, "hist": hist})
    data = pd.DataFrame(out)
    fields: dict = {"log_dropped": dropped} if dropped else {}
    if color:
        data["color"] = df[color]
        fields["color"] = {"title": color, "col": spec["color"], "kind": E.kind_of(df[color])}
    return _pairs("pairs", data, dims, fields)


def pca_plot_data(t, spec: dict) -> dict:
    """The pairs of a PCA table's components, with each source column's loadings."""
    info = t.df.attrs.get("pca")
    ids = [t.colids.get(p) for p in info["pcs"]] if info else [None]
    if any(i not in t.cols.ids() for i in ids):
        raise CommandError("This plot shows a PCA table (PCA… in a table's menu).")
    df = t.df
    data = pd.DataFrame({f"v{k}": df[t.cols.name(i)] for k, i in enumerate(ids)})
    fields: dict = {}
    # another method may not make the column the colour came from ("outlier"): no colour then
    if spec.get("color") in t.cols.ids():
        color = t.cols.name(spec["color"])
        data["color"] = df[color]
        fields["color"] = {"title": color, "col": spec["color"], "kind": E.kind_of(df[color])}
    data = data[data["v0"].notna()]
    dims = [{"title": f"{t.cols.name(i)} ({100 * e:.1f}%)", "col": i, "log": False}
            for i, e in zip(ids, info["explained"])]
    out = _pairs("pca", data, dims, fields)
    out["loadings"] = [{"name": n, "v": v} for n, v in zip(info["columns"], info["loadings"])]
    out["pca"] = {"explained": sum(info["explained"]), "missing": info["missing"], "note": info["note"]}
    return out


def _pairs(mark: str, data: pd.DataFrame, dims: list[dict], fields: dict) -> dict:
    total, sampled = len(data), None
    # every point is drawn once per panel
    if total > PAIRS_POINTS:
        sampled = {"shown": PAIRS_POINTS, "of": total}
        data = data.sample(PAIRS_POINTS, random_state=0)
    return {"mark": mark, "rows": _rows(data), "vars": dims, "fields": fields, "total": total, "sampled": sampled,
            "series": []}


def _edges(v: np.ndarray, bins: int, log: bool = False) -> np.ndarray:
    """Histogram bin edges, equally wide on the axis they are drawn on."""
    if not log:
        return np.histogram_bin_edges(v, bins=bins)
    edges = 10 ** np.histogram_bin_edges(np.log10(v), bins=bins)
    # rounding must not push the extreme values out
    edges[0], edges[-1] = min(edges[0], v.min()), max(edges[-1], v.max())
    return edges


def _binned(s: pd.Series, bins: int = 24, log: bool = False):
    if E.kind_of(s) in ("int", "float") and s.nunique() > bins:
        v = pd.to_numeric(s).astype("float64")
        mid = pd.cut(np.log10(v) if log else v, bins=bins).map(lambda iv: float(iv.mid)).astype("float64")
        return (10 ** mid).map(lambda m: float(f"{m:.4g}")) if log else mid
    return s.astype("str")
