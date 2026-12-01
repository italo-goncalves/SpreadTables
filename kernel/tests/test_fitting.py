"""Fitting distributions (SPEC 17.8). Uses samples/faithful.csv."""

import os
import runpy

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from spreadtables_kernel import fileio, plots, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.helpers import fit_one, fit_table

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "samples")


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def test_fits_recover_known_parameters():
    rng = np.random.default_rng(3)
    assert fit_one(rng.normal(5, 2, 20000), "normal") == pytest.approx([5, 2], rel=0.03)
    assert fit_one(rng.gamma(3, 2, 20000), "gamma") == pytest.approx([3, 2], rel=0.05)
    assert fit_one(rng.weibull(1.7, 20000) * 4, "weibull") == pytest.approx([1.7, 4], rel=0.05)
    assert fit_one(rng.lognormal(1, 0.3, 20000), "lognormal") == pytest.approx([1, 0.3], rel=0.03)
    assert fit_one(rng.poisson(4, 20000), "poisson") == pytest.approx([4], rel=0.03)
    nb = stats.nbinom(5, 0.4).rvs(20000, random_state=1)
    assert fit_one(nb, "negbinomial") == pytest.approx([5, 0.4], rel=0.1)
    with pytest.raises(ValueError, match="above 0"):
        fit_one(np.array([-1.0, 2, 3]), "lognormal")
    out = fit_table(pd.DataFrame({"x": rng.gamma(3, 2, 5000)}), ["x"], ["normal", "gamma", "exponential"])
    assert out.loc[out["best"], "family"].tolist() == ["gamma"] and out["aic"].is_monotonic_increasing
    assert out.loc[0, "draw"].startswith("GAMMA(")


def test_fit_table_plots_and_use_in_a_sample_table(tmp_path):
    b = Board()
    path = os.path.join(SAMPLES, "faithful.csv")
    df, changes, code = fileio.read(path)
    b.begin("i")
    f = b.add_table(df, "faithful", origin={"type": "source", "file": path, "read_code": code}).id
    b.commit()
    b.recompute()
    cmd(b, "add_formula_column", card=f, name="kind", text='=IF([eruptions] > 3, "long", "short")')
    c = b.cards[f].cols.id
    out = cmd(b, "fit_distributions", card=f, cols=[c("eruptions")], families=["normal", "gamma", "weibull"],
              by=c("kind"))
    ft = b.cards[out["card"]]
    assert ft.df.columns.tolist()[:5] == ["column", "kind", "family", "best", "n"]
    assert ft.df.groupby("kind")["best"].sum().tolist() == [1, 1]
    fit_plot, qq = out["cards"][1:]
    d = plots.plot_data(b, fit_plot)
    assert d["mark"] == "fit" and len(d["families"]) == 3 and abs(sum((r["x1"] - r["x0"]) * r["density"]
                                                                       for r in d["rows"]) - 1) < 1e-9
    q = plots.plot_data(b, qq)
    assert q["mark"] == "qq" and len(q["rows"]) == int((b.cards[f].df["kind"] == "long").sum())
    best = int(ft.df.index[ft.df["best"]][0])
    s = cmd(b, "use_fit", card=ft.id, row=best)["card"]
    sample = b.cards[s]
    assert sample.sample_columns()[0]["text"] == "=" + ft.df.at[best, "draw"] and len(sample.df) == 1000
    second = int(ft.df.index[ft.df["best"]][1])
    cmd(b, "use_fit", card=ft.id, row=second, sample=s)
    assert len(b.cards[s].sample_columns()) == 2
    with pytest.raises(CommandError, match="Cannot fit"):
        cmd(b, "fit_distributions", card=f, cols=[c("eruptions")], families=["pert"])
    p = str(tmp_path / "b.py")
    script.export(b, p)
    ns = runpy.run_path(p)
    pd.testing.assert_frame_equal(ns[b.pynames()[ft.id]].reset_index(drop=True), ft.df.reset_index(drop=True),
                                  check_dtype=False)
