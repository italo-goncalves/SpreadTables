"""Distribution functions, Sample tables and bootstrap resamples (SPEC 17.6, ADR 0002).

Uses samples/faithful.csv (Old Faithful eruptions)."""

import os
import runpy

import numpy as np
import pytest
from scipy import stats

from spreadtables_kernel import fileio, persist, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.formula import FAMILIES

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "samples")


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


@pytest.fixture
def faithful():
    b = Board()
    path = os.path.join(SAMPLES, "faithful.csv")
    df, changes, code = fileio.read(path)
    b.begin("import_file")
    c = b.add_table(df, "faithful", origin={"type": "source", "file": path, "read_code": code}, changes=changes)
    b.commit()
    b.recompute()
    return b, c.id


def test_distribution_functions_match_scipy():
    b = Board()
    t = cmd(b, "new_table", rows=3, columns=[{"name": "x", "kind": "float"}], data={"x": [0.5, 1.0, 2.0]})["card"]
    cmd(b, "add_formula_column", card=t, name="pdf", text="=PDF_NORMAL([x], 1, 2)")
    cmd(b, "add_formula_column", card=t, name="cdf", text="=CDF_GAMMA([x], 2, 1.5)")
    cmd(b, "add_formula_column", card=t, name="pmf", text="=PDF_POISSON(ROUND([x]), 3)")
    df = b.cards[t].df
    assert np.allclose(df["pdf"], stats.norm(1, 2).pdf([0.5, 1, 2]))
    assert np.allclose(df["cdf"], stats.gamma(2, scale=1.5).cdf([0.5, 1, 2]))
    assert np.allclose(df["pmf"], stats.poisson(3).pmf([0, 1, 2]))
    calc = cmd(b, "new_calc_card")["card"]
    v = cmd(b, "add_calc_value", card=calc, name="q", text="=QUANTILE_PERT(0.5, 2, 5, 9)")["value"]
    a, bb = 1 + 4 * 3 / 7, 1 + 4 * 4 / 7
    assert b.cards[calc].value(v)["value"] == pytest.approx(stats.beta(a, bb, loc=2, scale=7).ppf(0.5))


def test_draws_only_in_sample_tables():
    b = Board()
    t = cmd(b, "new_table", rows=2, columns=[{"name": "x", "kind": "float"}])["card"]
    with pytest.raises(CommandError, match="only in a Sample table"):
        cmd(b, "add_formula_column", card=t, name="r", text="=NORMAL(0, 1)")
    calc = cmd(b, "new_calc_card")["card"]
    out = cmd(b, "add_calc_value", card=calc, name="u", text="=UNIFORM(0, 1)")
    assert "only in a Sample table" in out["error"]


def test_every_family_draws_with_its_mean():
    b = Board()
    args = {"normal": "10, 2", "lognormal": "0, 0.5", "uniform": "2, 5", "triangular": "0, 2, 10", "pert": "0, 2, 10",
            "truncnormal": "0, 1, -1, 2", "beta": "2, 3", "gamma": "2, 1.5", "exponential": "2", "weibull": "1.5, 3",
            "student_t": "5", "chisq": "3", "poisson": "4", "binomial": "10, 0.3", "negbinomial": "3, 0.4",
            "geometric": "0.3", "bernoulli": "0.2"}
    cols = [{"name": fam, "text": f"={FAMILIES[fam][0]}({args[fam]})"} for fam in FAMILIES]
    s = cmd(b, "new_sample_table", n=40000, seed=11, columns=cols)["card"]
    df = b.cards[s].df
    from spreadtables_kernel.helpers import frozen
    for fam in FAMILIES:
        want = frozen(fam, *[float(x) for x in args[fam].split(",")]).mean()
        sd = frozen(fam, *[float(x) for x in args[fam].split(",")]).std()
        assert abs(df[fam].mean() - want) < 4 * sd / np.sqrt(len(df)) + 1e-9, fam


def test_sample_table_seed_redraw_choice_resample_and_correlation(faithful, tmp_path):
    b, f = faithful
    s = cmd(b, "new_sample_table", n=4000, seed=5, columns=[
        {"name": "x", "text": "=NORMAL(10, 2)"},
        {"name": "y", "text": "=GAMMA(2, 1.5)"},
        {"name": "wait", "text": "=RESAMPLE(faithful[waiting])"},
        {"name": "kind", "text": '=CHOICE("short", 1, "long", 3)'},
        {"name": "x2", "text": "=[x] * 2"}])["card"]
    df = b.cards[s].df.copy()
    assert set(df["wait"]) <= set(b.cards[f].df["waiting"])
    assert 0.72 < (df["kind"] == "long").mean() < 0.78
    assert np.allclose(df["x2"], 2 * df["x"])
    b.cards[s].edited = None
    b.mark_dirty(s)
    b.recompute()
    assert b.cards[s].df["x"].equals(df["x"])                      # the same seed draws the same numbers
    seed = cmd(b, "redraw", card=s)["seed"]
    assert b.cards[s].origin["recipe"]["seed"] == seed and not b.cards[s].df["x"].equals(df["x"])
    cmd(b, "edit_sample", card=s, corr={"cols": ["x", "y"], "matrix": [[1, -0.6], [-0.6, 1]]})
    d2 = b.cards[s].df
    assert np.allclose(d2["x2"], 2 * d2["x"])                     # computed after the reordering
    assert stats.spearmanr(d2["x"], d2["y"])[0] == pytest.approx(-0.6, abs=0.05)
    assert sorted(d2["y"]) == sorted(b.cards[s].df["y"])          # each column keeps its own values
    with pytest.raises(CommandError, match="positive definite"):
        cmd(b, "edit_sample", card=s, corr={"cols": ["x", "y", "x2"],
                                            "matrix": [[1, 0.9, -0.9], [0.9, 1, 0.9], [-0.9, 0.9, 1]]})
    # the exported script draws the same numbers
    path = str(tmp_path / "b.py")
    script.export(b, path)
    ns = runpy.run_path(path)
    assert np.array_equal(ns["sample"]["x"].to_numpy(), b.cards[s].df["x"].to_numpy())
    assert next(c for c in b.meta()["cards"] if c["id"] == s)["sample"]["seed"] == seed
    persist.save(b, str(tmp_path / "x.stb"))
    b2 = Board()
    persist.load(str(tmp_path / "x.stb"), b2)
    b2.recompute()
    assert np.array_equal(b2.cards[s].df["y"].to_numpy(), b.cards[s].df["y"].to_numpy())


def test_bootstrap_resamples(faithful):
    b, f = faithful
    plain = cmd(b, "new_sample_table", source=f, n=0, seed=1)["card"]
    df = b.cards[plain].df
    assert len(df) == 272 and df["waiting"].nunique() < 272 and set(df["waiting"]) <= set(b.cards[f].df["waiting"])
    cmd(b, "add_formula_column", card=f, name="long", text="=[eruptions] > 3")
    strata = cmd(b, "new_sample_table", source=f, seed=2, n=0,
                 resample={"mode": "strata", "by": b.cards[f].cols.id("long")})["card"]
    src = b.cards[f].df
    assert (b.cards[strata].df["long"].value_counts() == src["long"].value_counts()).all()
    blocks = cmd(b, "new_sample_table", source=f, seed=3, n=100, resample={"mode": "block", "block": 10})["card"]
    rows = b.cards[blocks].df["rownames"].to_numpy()
    assert len(rows) == 100 and all((np.diff(rows[i:i + 10]) == 1).all() for i in range(0, 100, 10))
    # a resample can draw new columns from each resampled row
    cmd(b, "edit_sample", card=blocks, columns=[{"name": "noisy", "text": "=[waiting] + NORMAL(0, 1)"}])
    assert (b.cards[blocks].df["noisy"] - b.cards[blocks].df["waiting"]).abs().max() < 6
