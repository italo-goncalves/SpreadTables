"""Plot roles, facets, log axes, pairs plots, PCA, and files dropped on an empty table."""

import os
import runpy

import numpy as np
import pandas as pd
import pytest

from conftest import SAMPLES, col
from spreadtables_kernel import persist, plots, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.helpers import low_rank_sparse, mcd, pca_table
from spreadtables_kernel.server import Kernel


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def add(b, df, name="t"):
    b.begin("x")
    c = b.add_table(df, name, origin={"type": "source"})
    b.commit()
    b.recompute()
    return c.id


def plot(b, card, **spec):
    return cmd(b, "new_plot", card=card, spec=spec)["card"]


def data(b, p, **spec):
    if spec:
        cmd(b, "edit_plot", card=p, spec=spec)
    return plots.plot_data(b, p)


# ---- one column in several roles ----------------------------------------------------------------

@pytest.mark.parametrize("mark", ["point", "line", "bar", "area", "box", "heatmap", "histogram"])
def test_one_column_can_fill_every_role(board, iris, mark):
    x, other = col(board, iris, "sepal_length"), col(board, iris, "sepal_width")
    p = plot(board, iris, mark=mark, x=x, y=[x], color=x, size=x)
    d = data(board, p)
    assert d["rows"] and (d.get("binned") or all(r["x"] is not None and "y" in r or "count" in r for r in d["rows"]))
    assert data(board, p, y=[other, x])["rows"]          # x next to another y column: used to fail
    assert data(board, p, y=[other], agg="mean")["rows"]
    if mark == "point":
        r = data(board, p, y=[x], agg="none")["rows"][0]
        assert r["x"] == r["y"] == r["color"] == r["size"] == 5.1


# ---- facets -------------------------------------------------------------------------------------

@pytest.mark.parametrize("mark", ["point", "bar", "histogram", "box", "heatmap", "line"])
def test_facets_keep_every_row(board, iris, mark):
    p = plot(board, iris, mark=mark, x=col(board, iris, "sepal_length"), y=[col(board, iris, "sepal_width")],
             facet_col=col(board, iris, "species"), agg="count" if mark == "bar" else "none")
    d = data(board, p)
    assert d["fields"]["fcol"]["values"] == ["setosa", "versicolor", "virginica"]
    per = pd.DataFrame(d["rows"]).groupby("fcol")
    n = per["count"].sum() if mark in ("histogram", "heatmap") else per["y"].sum() if mark == "bar" else per.size()
    assert n.tolist() == [50, 50, 50]


def test_facets_missing_values_and_too_many_panels(board):
    t = add(board, pd.DataFrame({"x": range(100), "g": [None, "a"] * 50}))
    p = plot(board, t, mark="point", x=col(board, t, "x"), y=[], facet_wrap=col(board, t, "g"))
    assert data(board, p)["fields"]["fwrap"]["values"] == ["a", None]
    with pytest.raises(CommandError, match="100 panels"):
        data(board, p, facet_wrap=col(board, t, "x"))


# ---- log axes -----------------------------------------------------------------------------------

def test_log_axes_of_boxes_histograms_and_sums(board):
    t = add(board, pd.DataFrame({"g": ["a", "a", "b", "b"], "v": [-1.0, 3.0, 10.0, 1000.0]}))
    g, v = col(board, t, "g"), col(board, t, "v")
    p = plot(board, t, mark="box", x=g, y=[v], ylog=True)
    d = data(board, p)
    assert d["fields"]["y"]["log"] and d["fields"]["log_dropped"] == 1 and len(d["rows"]) == 3
    # a sum on a log axis is still the sum of every value
    d = data(board, p, mark="bar", agg="sum")
    assert {r["x"]: r["y"] for r in d["rows"]} == {"a": 2.0, "b": 1010.0} and "log_dropped" not in d["fields"]
    d = data(board, p, mark="histogram", x=v, y=[], xlog=True, bins=5)
    ratio = [r["x1"] / r["x0"] for r in d["rows"]]
    assert sum(r["count"] for r in d["rows"]) == 3 and np.allclose(ratio, ratio[0])


# ---- pairs --------------------------------------------------------------------------------------

def test_pairs(board, iris):
    p = plot(board, iris, mark="pairs", color=col(board, iris, "species"))
    d = data(board, p)
    assert [v["title"] for v in d["vars"]] == ["sepal_length", "sepal_width", "petal_length", "petal_width"]
    assert all(sum(h["count"] for h in v["hist"]) == 150 for v in d["vars"]) and set(d["rows"][0]) == {"v0", "v1", "v2", "v3", "color"}
    assert data(board, p, logs=[col(board, iris, "petal_width")])["vars"][3]["log"]
    with pytest.raises(CommandError, match="at least two"):
        data(board, p, vars=[col(board, iris, "species"), col(board, iris, "petal_width")])


# ---- PCA ----------------------------------------------------------------------------------------

def correlated(n=300, seed=1):
    rng = np.random.default_rng(seed)
    f = rng.normal(size=(n, 2)) * [3, 1]
    return pd.DataFrame(f @ rng.normal(size=(2, 5)) + rng.normal(size=(n, 5)) * 0.1, columns=list("abcde"))


def test_classical_pca_matches_the_correlation_matrix():
    df = correlated()
    out = pca_table(df, list("abcde"), components=5)
    val = np.linalg.eigvalsh(df.corr())[::-1]
    pcs = out[[f"PC{i}" for i in range(1, 6)]]
    assert np.allclose(pcs.var(), val) and np.allclose(out.attrs["pca"]["explained"], val / 5)
    # scaled loadings are the correlations of the columns with the components
    want = [[np.corrcoef(df[c], pcs[p])[0, 1] for p in pcs] for c in df]
    assert np.allclose(out.attrs["pca"]["loadings"], want)
    raw = pca_table(df, list("abcde"), components=2, standardize=False)
    assert np.allclose(raw["PC1"].var(), np.linalg.eigvalsh(df.cov())[-1])


def angle(a, b):
    """Largest angle between the planes of the first two components."""
    q = [np.linalg.qr(np.array(o.attrs["pca"]["loadings"])[:, :2])[0] for o in (a, b)]
    return np.degrees(np.arccos(np.clip(np.linalg.svd(q[0].T @ q[1])[1].min(), -1, 1)))


def test_outlying_rows_do_not_steer_robust_pca():
    clean = correlated()
    bad = clean.copy()
    bad.iloc[:45] = np.random.default_rng(0).normal(size=(45, 5)) + [20, -20, 20, -20, 20]
    true = pca_table(clean, list("abcde"), standardize=False)
    robust = pca_table(bad, list("abcde"), standardize=False, method="rows", outlier_pct=25)
    assert angle(true, robust) < 3 < 20 < angle(true, pca_table(bad, list("abcde"), standardize=False))
    assert robust["outlier"][:45].all() and robust["outlier"][45:].mean() < 0.08


def test_mcd_estimates_a_normal_covariance():
    true = np.array([[2.0, 0.8], [0.8, 1.0]])
    x = np.random.default_rng(5).multivariate_normal([1, 2], true, 5000)
    centre, cov, _ = mcd(x, 0.5, 0.975)
    assert np.allclose(centre, [1, 2], atol=0.1) and np.allclose(cov, true, atol=0.15)


def with_bad_cells(n, p, rank):
    rng = np.random.default_rng(2)
    low = rng.normal(size=(n, rank)) @ rng.normal(size=(rank, p))
    bad = np.zeros_like(low)
    bad[rng.random(low.shape) < 0.05] = 15
    return low, bad


def test_bad_cells_are_split_from_a_low_rank_table():
    low, bad = with_bad_cells(120, 100, 3)
    a, s, done = low_rank_sparse(low + bad, 1.0, 500)
    assert done and np.allclose(a, low, atol=1e-3) and np.allclose(s, bad, atol=1e-3)
    # with few columns, a row with several bad cells cannot always be told apart
    low, bad = with_bad_cells(200, 20, 2)
    df = pd.DataFrame(low + bad, columns=[f"c{i}" for i in range(20)])
    out = pca_table(df, list(df), components=2, method="cells")
    assert (out["bad cells"] == (bad != 0).sum(axis=1)).mean() > 0.9 and sum(out.attrs["pca"]["explained"]) > 0.999
    assert "not converged" in pca_table(df, list(df), method="cells", iterations=2).attrs["pca"]["note"]


def test_pca_edge_cases():
    df = correlated()
    df["total"] = 100 - df.sum(axis=1)                       # columns that add up to a constant
    df.loc[3, "a"] = np.nan
    df["PC1"] = 1
    for method in ("classical", "rows", "cells"):
        out = pca_table(df, [*"abcde", "total"], method=method)
        assert out.attrs["pca"]["pcs"][0] == "PC1_" and out.attrs["pca"]["missing"] == 1
        assert np.isnan(out.loc[3, "PC1_"]) and out["PC1_"].notna().sum() == 299
    with pytest.raises(ValueError, match="same value"):
        pca_table(df, ["a", "PC1"])
    with pytest.raises(ValueError, match="without missing"):
        pca_table(df.head(3), ["a", "b", "c"])
    same = pd.DataFrame({"a": [1.0] * 90 + list(range(10)), "b": [2.0] * 90 + list(range(10, 0, -1))})
    with pytest.raises(ValueError, match="identical"):
        pca_table(same, ["a", "b"], method="rows")


@pytest.mark.parametrize("method", ["classical", "rows", "cells"])
def test_pca_card_plot_script_and_file(board, iris, method, tmp_path):
    cols = [col(board, iris, c) for c in ("sepal_length", "sepal_width", "petal_length", "petal_width")]
    out = cmd(board, "pca", card=iris, cols=cols, method=method, components=3)
    d = data(board, out["plot"])
    assert [v["title"][:5] for v in d["vars"]] == ["PC1 (", "PC2 (", "PC3 ("] and d["vars"][0]["title"].endswith("%)")
    assert len(d["loadings"]) == 4 and len(d["loadings"][0]["v"]) == 3 and len(d["rows"]) == 150
    assert ("color" in d["fields"]) == (method == "rows")
    want = board.cards[out["card"]].df
    p = str(tmp_path / "b.py")
    script.export(board, p)
    got = runpy.run_path(p)[board.pynames()[out["card"]]]
    pd.testing.assert_frame_equal(got.reset_index(drop=True), want.reset_index(drop=True), check_dtype=False)
    persist.save(board, str(tmp_path / "b.stb"))
    again = Board()
    persist.load(str(tmp_path / "b.stb"), again)
    again.recompute()
    assert plots.plot_data(again, out["plot"])["vars"] == d["vars"]
    # another method drops the outlier column: the plot goes on without its colour
    cmd(board, "edit_recipe", card=out["card"], params={"method": "classical", "components": 2})
    d = data(board, out["plot"])
    assert len(d["vars"]) == 2 and "color" not in d["fields"]
    cmd(board, "rename_column", card=out["card"], col=board.cards[out["card"]].cols.id("PC1"), name="first")
    assert data(board, out["plot"])["vars"][0]["title"].startswith("first (")
    with pytest.raises(CommandError, match="PCA table"):
        cmd(board, "edit_plot", card=plot(board, iris, mark="pca"), spec={}) or data(board, list(board.cards)[-1])


# ---- a file into an empty table --------------------------------------------------------------------

def test_a_file_fills_an_empty_table():
    k = Kernel(lambda frame: None)
    b = k.board
    path = os.path.join(SAMPLES, "iris.csv")
    t = cmd(b, "new_table", name="mine", columns=[{"name": "species", "kind": "text"}, {"name": "B", "kind": "float"}])["card"]
    sid, pos = b.cards[t].cols.id("species"), (b.cards[t].x, b.cards[t].y)
    assert next(c for c in b.meta()["cards"] if c["id"] == t)["blank"]
    k.m_import_file(path, into=t)
    b.recompute()
    c = b.cards[t]
    assert c.name == "mine" and (c.x, c.y) == pos and len(c.df) == 150 and "B" not in c.df
    assert c.cols.id("species") == sid and b.source_path(c) and not b.is_blank(c)
    assert cmd(b, "reload", card=t)["rows"] == 150
    b.undo()
    b.recompute()
    assert len(b.cards[t].df) == 150
    b.undo()
    b.recompute()
    assert b.is_blank(b.cards[t]) and list(b.cards[t].df) == ["species", "B"]
    cmd(b, "edit_cell", card=t, row=0, col=sid, text="x")
    with pytest.raises(CommandError, match="no longer empty"):
        k.m_import_file(path, into=t)
    assert b.cards[t].df.iloc[0, 0] == "x"


def test_pca_of_few_columns_says_how_much_the_bad_cell_method_adjusted():
    r = np.random.default_rng(0)
    df = pd.DataFrame(r.normal(size=(150, 4)), columns=list("abcd"))
    note = lambda strength: pca_table(df, list("abcd"), method="cells", strength=strength).attrs["pca"]["note"]
    assert "raise the penalty" in note(1.0)
    assert "0% of the values adjusted" in note(10.0) and "raise" not in note(10.0)


def test_the_outlier_colour_is_the_pcas_own_column_and_survives_a_name_clash(board):
    t = add(board, correlated())
    out = cmd(board, "pca", card=t, cols=board.cards[t].cols.ids()[1:], method="rows")
    c, p = board.cards[out["card"]], board.cards[out["plot"]]
    assert c.cols.name(p.spec["color"]) == "outlier"
    before = dict(c.cols.pairs)
    # a source column takes a name the PCA made: the PCA's own column moves aside and keeps its id
    for name, moved in (("outlier", "outlier_"), ("PC1", "PC1_"), ("a", "outlier")):
        cmd(board, "rename_column", card=t, col=col(board, t, "a" if name == "outlier" else "outlier" if name == "PC1" else "PC1"), name=name)
        assert set(dict(c.cols.pairs)) == set(before) and moved in c.cols.names()
        assert data(board, out["plot"])["fields"]["color"]["kind"] == "bool"
    assert dict(c.cols.pairs) == before
    # PCA of a robust PCA: the new flags, not the old ones
    again = cmd(board, "pca", card=c.id, cols=c.cols.ids()[:5], method="rows")
    assert data(board, again["plot"])["fields"]["color"]["title"] == "outlier_"
