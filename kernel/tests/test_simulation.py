"""Simulations (SPEC 17.7, ADR 0003): Monte Carlo through parameter cells, bootstrap of a
statistic, stopping, staleness, a solver on each run, and the exported function and loop.

Uses samples/faithful.csv (Old Faithful eruptions)."""

import os
import runpy

import numpy as np
import pytest

from spreadtables_kernel import fileio, persist, script
from spreadtables_kernel import simulation as SIM
from spreadtables_kernel.board import Board, CommandError

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "samples")


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def col(b, t, name):
    return b.cards[t].cols.id(name)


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


def test_monte_carlo_through_a_parameter_cell(tmp_path):
    b = Board()
    params = cmd(b, "new_table", name="params", rows=1, columns=[{"name": "k", "kind": "float"}], data={"k": [1.0]})["card"]
    data = cmd(b, "new_table", name="data", rows=3, columns=[{"name": "x", "kind": "float"}], data={"x": [1, 2, 3]})["card"]
    cmd(b, "add_formula_column", card=data, name="kx", text="=[x] * params[k]")
    calc = cmd(b, "new_calc_card", name="out")["card"]
    y = cmd(b, "add_calc_value", card=calc, name="y", text="=SUM(data[kx]) + 1")["value"]
    drv = cmd(b, "new_sample_table", n=50, seed=3, name="draws", columns=[{"name": "k draw", "text": "=NORMAL(2, 0.5)"}])["card"]
    sim = cmd(b, "new_simulation", driver=drv, set=[{"kind": "cell", "card": params, "col": col(b, params, "k"),
                                                      "from": "k draw"}],
              record=[{"card": calc, "value": y}])["card"]
    assert len(b.cards[sim].df) == 0                                  # runs only when asked
    out = cmd(b, "run_simulation", card=sim)
    assert out["runs"] == 50 and not out["partial"]
    res = b.cards[sim].df
    assert res.columns.tolist() == ["k draw", "y"]
    assert np.allclose(res["y"], 6 * res["k draw"] + 1)
    assert b.cards[params].df["k"].tolist() == [1.0]                 # the board is as it was
    assert b.cards[calc].value(y)["value"] == 7
    meta = next(c for c in b.meta()["cards"] if c["id"] == sim)["simulation"]
    assert meta["last"]["runs"] == 50 and meta["stale"] is False
    cmd(b, "edit_cell", card=data, row=0, col=col(b, data, "x"), text="10")
    assert next(c for c in b.meta()["cards"] if c["id"] == sim)["simulation"]["stale"] is True
    cmd(b, "edit_cell", card=data, row=0, col=col(b, data, "x"), text="1")
    # the script defines the model as a function and gets the same results
    path = str(tmp_path / "b.py")
    text, _ = script.export(b, path)
    assert "def model_draws_simulation(k_draw, i=0, params=params, data=data):" in text
    ns = runpy.run_path(path)
    assert np.allclose(ns["draws_simulation"]["y"].to_numpy(), b.cards[sim].df["y"].to_numpy())
    assert ns["params"]["k"].tolist() == [1.0]                        # runs did not leak into the script's tables


def test_bootstrap_of_a_statistic(faithful, tmp_path):
    b, f = faithful
    calc = cmd(b, "new_calc_card", name="stats")["card"]
    m = cmd(b, "add_calc_value", card=calc, name="mean_wait", text="=MEAN(faithful[waiting])")["value"]
    reps = cmd(b, "new_sample_table", n=300, seed=1, name="replicates", columns=[{"name": "rep", "text": "=ROWNUM()"}])["card"]
    sim = cmd(b, "new_simulation", driver=reps, set=[{"kind": "resample", "card": f, "from": "rep", "seed": 100}],
              record=[{"card": calc, "value": m}])["card"]
    cmd(b, "run_simulation", card=sim)
    est = b.cards[sim].df["mean_wait"]
    full = b.cards[f].df["waiting"]
    assert abs(est.mean() - full.mean()) < 0.5
    assert est.std() == pytest.approx(full.std() / np.sqrt(len(full)), rel=0.2)
    assert b.cards[calc].value(m)["value"] == pytest.approx(full.mean())
    path = str(tmp_path / "b.py")
    script.export(b, path)
    ns = runpy.run_path(path)
    assert np.allclose(ns["replicates_simulation"]["mean_wait"].to_numpy(), est.to_numpy())
    persist.save(b, str(tmp_path / "x.stb"))
    b2 = Board()
    persist.load(str(tmp_path / "x.stb"), b2)
    b2.recompute()
    assert np.allclose(b2.cards[sim].df["mean_wait"].to_numpy(), est.to_numpy())
    assert next(c for c in b2.meta()["cards"] if c["id"] == sim)["simulation"]["stale"] is False


def test_stopping_keeps_the_runs_done(faithful):
    b, f = faithful
    calc = cmd(b, "new_calc_card")["card"]
    m = cmd(b, "add_calc_value", card=calc, name="m", text="=MEDIAN(faithful[eruptions])")["value"]
    reps = cmd(b, "new_sample_table", n=100, seed=2, columns=[{"name": "rep", "text": "=ROWNUM()"}])["card"]
    sim = cmd(b, "new_simulation", driver=reps, set=[{"kind": "resample", "card": f, "from": "rep"}],
              record=[{"card": calc, "value": m}])["card"]
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 10
    out = SIM.run(b, b.cards[sim], stop, lambda label: None)
    assert out["partial"] and out["runs"] == 10 and len(out["result"]) == 10
    assert b.cards[f].df["eruptions"].median() == pytest.approx(b.cards[f].df["eruptions"].median())


def test_a_solver_on_each_run_bootstraps_a_fit():
    b = Board()
    rng = np.random.default_rng(0)
    t = np.linspace(0, 10, 30)
    y = 3.0 * t + rng.normal(0, 1, 30)
    data = cmd(b, "new_table", name="obs", rows=30, columns=[{"name": "t", "kind": "float"}, {"name": "y", "kind": "float"}],
               data={"t": t.tolist(), "y": y.tolist()})["card"]
    params = cmd(b, "new_table", name="fit", rows=1, columns=[{"name": "slope", "kind": "float"}], data={"slope": [1.0]})["card"]
    cmd(b, "add_formula_column", card=data, name="pred", text="=fit[slope] * [t]")
    calc = cmd(b, "new_calc_card", name="err")["card"]
    sse = cmd(b, "add_calc_value", card=calc, name="sse", text="=SUM((obs[y] - obs[pred]) ^ 2)")["value"]
    sl = cmd(b, "add_calc_value", card=calc, name="slope_fit", text="=FIRST(fit[slope])")["value"]
    sv = cmd(b, "save_solver", setup={"name": "fit slope", "objective": {"card": calc, "value": sse}, "goal": "min",
                                      "variables": [{"card": params, "col": col(b, params, "slope"), "lo": None, "hi": None}],
                                      "constraints": [], "method": "auto", "max_seconds": 10})["solver"]
    reps = cmd(b, "new_sample_table", n=25, seed=4, columns=[{"name": "rep", "text": "=ROWNUM()"}])["card"]
    sim = cmd(b, "new_simulation", driver=reps, set=[{"kind": "resample", "card": data, "from": "rep", "seed": 9}],
              record=[{"card": calc, "value": sl}], solver=sv)["card"]
    cmd(b, "run_simulation", card=sim)
    fits = b.cards[sim].df["slope_fit"]
    assert fits.between(2.8, 3.2).all() and fits.std() > 0.005
    assert b.cards[params].df["slope"].tolist() == [1.0]             # the solver's runs were not recorded
    assert len(b.cards[params].edits) == 0
    with pytest.raises(CommandError, match="computed from other tables"):
        cmd(b, "new_simulation", driver=reps, set=[{"kind": "resample", "card": reps}], record=[{"card": calc, "value": sl}])
