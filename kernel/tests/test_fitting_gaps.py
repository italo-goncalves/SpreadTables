"""Text cards, log plot axes, calc tables that hold both parameters and their fit error, and
the solver splitting a sum into independent parts row by row (with their own constraints)."""

import runpy

import numpy as np
import pytest

from spreadtables_kernel import persist, plots, script
from spreadtables_kernel.board import Board, CommandError

T = [0.0, 1.0, 2.0, 4.0, 7.0, 10.0, 15.0]
TRUE = {"A": (0.8, 0.5), "B": (0.6, 0.2)}      # (Rinf, k) per sample


def cmd(b: Board, _command: str, **params):
    out = b.command(_command, params)
    b.recompute()
    return out


def exported(b: Board, tmp_path) -> dict:
    path = str(tmp_path / "board.py")
    script.export(b, path)
    return runpy.run_path(path)


# ---- text cards ------------------------------------------------------------------------------

def test_text_card_edit_undo_save_and_export(tmp_path):
    b = Board()
    n = cmd(b, "new_text_card", name="readme", text="# Fit\n\nSome *notes*.")["card"]
    cmd(b, "edit_text", card=n, text="# Fit\n\nChanged.")
    meta = next(c for c in b.meta()["cards"] if c["id"] == n)
    assert meta["kind"] == "text" and meta["text"] == "# Fit\n\nChanged."
    b.undo()
    assert b.cards[n].text == "# Fit\n\nSome *notes*."
    path = str(tmp_path / "b.stb")
    persist.save(b, path)
    b2 = Board()
    persist.load(path, b2)
    assert b2.cards[n].text == "# Fit\n\nSome *notes*."
    text, _ = script.export(b)
    assert "# ---- readme (notes on the board) ----" in text and "# Some *notes*." in text
    with pytest.raises(CommandError):
        cmd(b, "edit_text", card=n, text="x" * 200_001)


# ---- log axes --------------------------------------------------------------------------------

def test_log_axes_leave_off_values_that_are_not_positive():
    b = Board()
    t = cmd(b, "new_table", name="t", rows=4, columns=[{"name": "x", "kind": "float"}, {"name": "y", "kind": "float"}],
            data={"x": [0.0, 0.1, 1.0, 10.0], "y": [1.0, -2.0, 3.0, 4.0]})["card"]
    cols = b.cards[t].cols
    p = cmd(b, "new_plot", card=t, spec={"mark": "line", "x": cols.id("x"), "y": [cols.id("y")], "xlog": True})["card"]
    d = plots.plot_data(b, p)
    assert [r["x"] for r in d["rows"]] == [0.1, 1.0, 10.0]
    assert d["fields"]["x"]["log"] and d["fields"]["log_dropped"] == 1
    cmd(b, "edit_plot", card=p, spec={"ylog": True})
    d = plots.plot_data(b, p)
    assert [r["x"] for r in d["rows"]] == [1.0, 10.0] and d["fields"]["log_dropped"] == 2
    cmd(b, "edit_plot", card=p, spec={"mark": "bar"})       # x is a category for bars: only y is logarithmic
    f = plots.plot_data(b, p)["fields"]
    assert "log" not in f["x"] and f["y"]["log"]


# ---- parameters and fit error in one calc table ----------------------------------------------

@pytest.fixture
def two_fits():
    """Two samples, one calc table with a row of parameters per sample, a model column per
    sample, the RMSE of each fit as cells of the same calc table, and its share of the total
    as a column formula there too."""
    b = Board()
    t = np.array(T)
    data = {"t": T, **{s: list(a * (1 - np.exp(-k * t))) for s, (a, k) in TRUE.items()}}
    d = cmd(b, "new_table", name="d", rows=len(T), columns=[{"name": n, "kind": "float"} for n in data],
            data=data)["card"]
    fit = cmd(b, "new_calc_table", name="fit", rows=2,
              columns=[{"name": "sample", "kind": "text"}, {"name": "Rinf", "kind": "float"},
                       {"name": "k", "kind": "float"}, {"name": "RMSE", "kind": "float"}],
              data={"sample": ["A", "B"], "Rinf": [0.5, 0.5], "k": [1.0, 1.0], "RMSE": [None, None]})["card"]
    for s in TRUE:
        cmd(b, "add_formula_column", card=d, name=f"model {s}",
            text=f"=fit[Rinf]@{s} * (1 - EXP(-fit[k]@{s} * [t]))")
    c = b.cards[fit]
    for row, s in zip(c.edited.index, TRUE):
        out = cmd(b, "set_cell_formula", card=fit, row=int(row), col=c.cols.id("RMSE"),
                  text=f"=SQRT(MEAN((d[{s}] - d[model {s}]) ^ 2))")
        assert out["error"] is None
    cmd(b, "add_formula_column", card=fit, name="share", text="=[RMSE] / SUM([RMSE])")
    calc = cmd(b, "new_calc_card", name="c")["card"]
    tot = cmd(b, "add_calc_value", card=calc, name="total", text="=SUM(fit[RMSE])")["value"]
    return b, d, fit, calc, tot


def test_a_calc_table_can_hold_parameters_and_their_fit_error(two_fits, tmp_path):
    b, d, fit, calc, tot = two_fits
    c = b.cards[fit]
    assert c.df["RMSE"].notna().all() and c.df["share"].sum() == pytest.approx(1)
    # the plain parameter columns, the RMSE cells and the share column are separate nodes
    groups = b.calc_groups(c)
    assert [[c.cols.name(x) for x in g] for g in groups] == [["RMSE"], ["share"]]
    # a parameter column that uses the fit error would be a real loop
    with pytest.raises(CommandError, match="loop"):
        cmd(b, "set_cell_formula", card=fit, row=0, col=c.cols.id("k"), text="=[RMSE]@A")
    ns = exported(b, tmp_path)
    assert ns[b.pynames()[fit]]["RMSE"].tolist() == pytest.approx(c.df["RMSE"].tolist())


def test_solver_splits_the_rows_of_one_table(two_fits):
    b, d, fit, calc, tot = two_fits
    c = b.cards[fit]
    variables = [{"card": fit, "col": c.cols.id(n), "lo": 1e-6} for n in ("Rinf", "k")]
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": tot}, "variables": variables})
    assert "2 parts" in res["message"]
    assert res["after"] < 1e-5
    for row, (a, k) in zip(c.edited.index, TRUE.values()):
        assert c.df.at[row, "Rinf"] == pytest.approx(a, rel=1e-3)
        assert c.df.at[row, "k"] == pytest.approx(k, rel=1e-3)


def test_each_part_keeps_its_own_constraints(two_fits):
    b, d, fit, calc, tot = two_fits
    c = b.cards[fit]
    cap = cmd(b, "add_calc_value", card=calc, name="Rinf A", text="=fit[Rinf]@A")["value"]
    variables = [{"card": fit, "col": c.cols.id(n), "lo": 1e-6} for n in ("Rinf", "k")]
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": tot}, "variables": variables,
                                      "constraints": [{"card": calc, "value": cap, "op": "<=", "rhs": 0.7}]})
    assert "2 parts" in res["message"]
    rows = list(c.edited.index)
    assert c.df.at[rows[0], "Rinf"] <= 0.7 + 1e-6                     # A held at its cap
    assert c.df.at[rows[1], "Rinf"] == pytest.approx(0.6, rel=1e-3)   # B fitted freely
    assert c.df.at[rows[1], "k"] == pytest.approx(0.2, rel=1e-3)


def test_terms_that_share_a_row_are_solved_together(two_fits):
    b, d, fit, calc, tot = two_fits
    c = b.cards[fit]
    # both models use sample A's k: the rows are linked, so there is one part
    cmd(b, "edit_formula_column", card=d, col=b.cards[d].cols.id("model B"),
        text="=fit[Rinf]@B * (1 - EXP(-fit[k]@A * [t]))")
    variables = [{"card": fit, "col": c.cols.id(n), "lo": 1e-6} for n in ("Rinf", "k")]
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": tot}, "variables": variables})
    assert "parts" not in res["message"]
