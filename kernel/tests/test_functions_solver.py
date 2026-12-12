"""Blank tables, board functions, one-row parameter tables and the solver."""

import math
import runpy

import numpy as np
import pytest

from spreadtables_kernel import persist, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.formula import FormulaError
from spreadtables_kernel.names import NameError_

T = [0, 1, 2, 4, 7, 10, 15]
R = [0, 0.33084883136140975, 0.5160327057769984, 0.682260659078991, 0.7584366323336214,
     0.7875368550466872, 0.8189829389579982]


def cmd(b: Board, _command: str, **params):
    out = b.command(_command, params)
    b.recompute()
    return out


@pytest.fixture
def fit():
    """Flotation data, a one-row parameter table, a model function and its RMSE."""
    b = Board()
    data = cmd(b, "new_table", name="dados", rows=7,
               columns=[{"name": "t (min)", "kind": "float"}, {"name": "R", "kind": "float"}],
               data={"t (min)": T, "R": R})["card"]
    params = cmd(b, "new_table", name="clássico", rows=1,
                 columns=[{"name": "Rinf", "kind": "float"}, {"name": "k", "kind": "float"}],
                 data={"Rinf": [0.5], "k": [0.5]})["card"]
    fn = cmd(b, "define_function", name="clássico",
             params=[{"name": "t", "kind": "number"}, {"name": "Rinf", "kind": "number"},
                     {"name": "k", "kind": "number"}],
             text="=[Rinf] * (1 - EXP(-[k] * [t]))", doc="first order")["function"]
    cmd(b, "add_formula_column", card=data, name="modelo",
        text="=clássico([t (min)], clássico[Rinf], clássico[k])")
    calc = cmd(b, "new_calc_card", name="custo")["card"]
    v = cmd(b, "add_calc_value", card=calc, name="rmse", text="=SQRT(MEAN((dados[R] - dados[modelo]) ^ 2))")["value"]
    return b, data, params, fn, calc, v


def test_blank_table_types():
    b = Board()
    c = cmd(b, "new_table", name="p", rows=2, columns=[{"name": "x", "kind": "float"}, {"name": "n", "kind": "int"},
                                                       {"name": "s", "kind": "text"}, {"name": "ok", "kind": "bool"},
                                                       {"name": "d", "kind": "date"}])["card"]
    t = b.cards[c]
    assert [t.kind_of(i) for i in t.cols.ids()] == ["float", "int", "text", "bool", "date"]
    assert len(t.df) == 2 and t.df.isna().all().all()
    assert t.origin["blank"] is True
    with pytest.raises(NameError_, match="only by case"):
        cmd(b, "new_table", columns=[{"name": "a", "kind": "float"}, {"name": "A", "kind": "float"}])
    # the old call still makes text columns A, B, C
    c2 = cmd(b, "new_table")["card"]
    assert b.cards[c2].cols.names() == ["A", "B", "C"]


def test_function_notes_edit_undo_and_save(fit, tmp_path):
    """A function's long description (Markdown) is kept apart from its one-line description,
    is undone like any edit and is saved with the board."""
    b, _data, _params, fn, _calc, _v = fit
    meta = {f["id"]: f for f in b.functions_meta()}[fn]
    assert meta["doc"] == "first order" and meta["notes"] == ""
    cmd(b, "edit_function", function=fn, notes="# First order\n\nRecovery **R(t)** of a batch test.")
    meta = {f["id"]: f for f in b.functions_meta()}[fn]
    assert meta["notes"].startswith("# First order") and meta["doc"] == "first order"
    b.undo()
    assert {f["id"]: f for f in b.functions_meta()}[fn]["notes"] == ""
    b.redo()
    path = str(tmp_path / "f.stb")
    persist.save(b, path)
    b2 = Board()
    persist.load(path, b2)
    assert {f["id"]: f for f in b2.functions_meta()}[fn]["notes"].endswith("batch test.")
    fn2 = cmd(b, "define_function", name="half", params=[{"name": "x", "kind": "number"}], text="=[x] / 2",
              notes="Halves *x*.")["function"]
    assert {f["id"]: f for f in b.functions_meta()}[fn2]["notes"] == "Halves *x*."


def test_function_in_column_formula(fit):
    b, data, params, fn, calc, v = fit
    df = b.cards[data].df
    want = 0.5 * (1 - np.exp(-0.5 * np.array(T, dtype=float)))
    assert np.allclose(df["modelo"].to_numpy(dtype=float), want)
    meta = b.meta()["functions"][0]
    assert meta["name"] == "CLÁSSICO" and meta["users"] == ["dados"]
    assert [p["kind"] for p in meta["params"]] == ["number"] * 3
    # the formula text shows the canonical (upper case) name
    f = b.cards[data].formulas[0]
    assert f["text"] == "=CLÁSSICO([t (min)], clássico[Rinf], clássico[k])"


def test_function_type_check_and_arity(fit):
    b, data, *_ = fit
    with pytest.raises((FormulaError, CommandError), match="takes a number"):
        cmd(b, "add_formula_column", card=data, name="bad", text='=CLÁSSICO("a", 1, 2)')
    with pytest.raises((FormulaError, CommandError), match="takes 3 arguments"):
        cmd(b, "add_formula_column", card=data, name="bad", text="=CLÁSSICO([R], 1)")
    # scalars give a scalar, broadcast down the column
    cmd(b, "add_formula_column", card=data, name="const", text="=CLÁSSICO(1, 1, 1)")
    assert b.cards[data].df["const"].iloc[3] == pytest.approx(1 - math.exp(-1))


def test_function_body_rules():
    b = Board()
    with pytest.raises(FormulaError, match="own variables"):
        cmd(b, "define_function", name="f", params=[{"name": "x", "kind": "number"}], text="=[x] + tbl[y]")
    with pytest.raises(FormulaError, match="not a variable"):
        cmd(b, "define_function", name="f", params=[{"name": "x", "kind": "number"}], text="=[y]")
    with pytest.raises(CommandError, match="built-in"):
        cmd(b, "define_function", name="sum", params=[{"name": "x"}], text="=[x]")
    cmd(b, "define_function", name="sq", params=[{"name": "x", "kind": "number"}], text="=[x] * [x]")
    g = cmd(b, "define_function", name="quad", params=[{"name": "x", "kind": "number"}], text="=SQ(SQ([x]))")["function"]
    with pytest.raises(FormulaError, match="call itself"):
        cmd(b, "edit_function", function=g, text="=QUAD([x])")
    t = cmd(b, "new_table", name="t", rows=3, columns=[{"name": "a", "kind": "float"}], data={"a": [1, 2, 3]})["card"]
    cmd(b, "add_formula_column", card=t, name="q", text="=QUAD([a])")
    assert b.cards[t].df["q"].tolist() == [1, 16, 81]
    # a function that is used cannot be deleted; editing it recomputes its users
    sq = next(fid for fid, f in b.functions.items() if f["name"] == "SQ")
    with pytest.raises(CommandError, match="used by"):
        cmd(b, "delete_function", function=sq)
    cmd(b, "edit_function", function=sq, text="=[x] * 2")
    assert b.cards[t].df["q"].tolist() == [4, 8, 12]
    cmd(b, "edit_function", function=sq, name="double")
    assert b.cards[t].formulas[0]["text"] == "=QUAD([a])"
    assert b.functions[g]["name"] == "QUAD"
    b.undo()
    b.undo()
    b.recompute()
    assert b.cards[t].df["q"].tolist() == [1, 16, 81]


def test_one_row_rule(fit):
    b, data, params, *_ = fit
    # more than one row: a clear error when the formula runs
    cmd(b, "insert_rows", card=params, count=1)
    f = b.cards[data].formulas[0]
    assert "single value" in f["error"] and "2 rows" in f["error"]
    b.undo()
    b.recompute()
    assert b.cards[data].formulas[0]["error"] is None
    # FIRST and LAST
    calc = cmd(b, "new_calc_card", name="c")["card"]
    cmd(b, "add_calc_value", card=calc, name="first t", text="=FIRST(dados[t (min)]) + LAST(dados[t (min)])")
    assert b.cards[calc].values[0]["value"] == 15
    cmd(b, "add_calc_value", card=calc, name="k alone", text="=clássico[k]")
    assert b.cards[calc].values[1]["value"] == 0.5


def test_solver_fits_and_undoes(fit):
    b, data, params, fn, calc, v = fit
    before = b.cards[calc].values[0]["value"]
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v}, "goal": "min",
                                      "variables": [{"card": params, "col": "k1", "lo": 0, "hi": 1},
                                                    {"card": params, "col": "k2", "lo": 0}]})
    assert res["status"] in ("ok", "warning")
    after = b.cards[calc].values[0]["value"]
    assert after < 0.0126 < before
    p = b.cards[params].df.iloc[0]
    assert p["Rinf"] == pytest.approx(0.7961, abs=2e-3) and p["k"] == pytest.approx(0.5147, abs=5e-3)
    # one ordinary edit, undoable
    assert b.cards[params].edits[-1]["op"] == "loc"
    b.undo()
    b.recompute()
    assert b.cards[params].df.iloc[0].tolist() == [0.5, 0.5]
    assert b.cards[calc].values[0]["value"] == pytest.approx(before)


def test_solver_stops_on_request_and_keeps_the_best(fit):
    """A stop request ends the search at the next try; the best values found so far are kept, undoably."""
    b, data, params, fn, calc, v = fit
    before = b.cards[calc].values[0]["value"]
    reads = {"n": 0}

    class StopLater(Board):
        # the flag reads True from the 30th check on: as if Stop were pressed mid-search
        @property
        def stop_flag(self):
            reads["n"] += 1
            return reads["n"] > 30

        @stop_flag.setter
        def stop_flag(self, value):
            pass

    b.__class__ = StopLater
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v}, "goal": "min",
                                      "variables": [{"card": params, "col": "k1", "lo": 0, "hi": 1},
                                                    {"card": params, "col": "k2", "lo": 0}]})
    b.__class__ = Board
    assert res["status"] == "stopped" and "on request" in res["message"]
    assert b.cards[calc].values[0]["value"] <= before
    b.undo()
    b.recompute()
    assert b.cards[params].df.iloc[0].tolist() == [0.5, 0.5]


def test_solver_goals_constraints_and_checks(fit):
    b, data, params, fn, calc, v = fit
    w = cmd(b, "add_calc_value", card=calc, name="Rinf val", text="=clássico[Rinf]")["value"]
    variables = [{"card": params, "col": "k1"}, {"card": params, "col": "k2", "lo": 0}]
    # a constraint: Rinf <= 0.7
    cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v}, "variables": variables,
                                "constraints": [{"card": calc, "value": w, "op": "<=", "rhs": 0.7}]})
    assert b.cards[params].df.iloc[0]["Rinf"] <= 0.7 + 1e-6
    # reach a target
    cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v}, "goal": "target", "target": 0.05,
                                "variables": variables, "method": "neldermead"})
    assert b.cards[calc].values[0]["value"] == pytest.approx(0.05, abs=1e-4)
    # evolutionary needs bounds
    with pytest.raises(CommandError, match="bound"):
        cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v}, "variables": variables,
                                    "method": "evolution"})
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v}, "method": "evolution",
                                      "variables": [{"card": params, "col": "k1", "lo": 0, "hi": 1},
                                                    {"card": params, "col": "k2", "lo": 0, "hi": 5}]})
    assert res["after"] < 0.0126
    # variables must feed the objective, and be plain number columns of typed-in tables
    other = cmd(b, "new_table", name="other", rows=1, columns=[{"name": "z", "kind": "float"}])["card"]
    with pytest.raises(CommandError, match="does not depend"):
        cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v},
                                    "variables": [{"card": other, "col": "k1"}]})
    with pytest.raises(CommandError, match="formula column"):
        cmd(b, "run_solver", setup={"objective": {"card": calc, "value": v},
                                    "variables": [{"card": data, "col": b.cards[data].formulas[0]["col"]}]})
    cands = b.solver_candidates(calc, v)
    assert [c["name"] for c in cands] == ["clássico", "dados"]


def test_saved_solver_and_persistence(fit, tmp_path):
    b, data, params, fn, calc, v = fit
    sid = cmd(b, "save_solver", setup={"name": "ajuste", "objective": {"card": calc, "value": v},
                                       "variables": [{"card": params, "col": "k1", "lo": 0, "hi": 1},
                                                     {"card": params, "col": "k2", "lo": 0}]})["solver"]
    cmd(b, "run_solver", solver=sid)
    assert b.solvers[sid]["last"]["after"] < 0.0126
    path = str(tmp_path / "fit.stb")
    persist.save(b, path)
    b2 = Board()
    persist.load(path, b2)
    b2.recompute()
    assert b2.meta()["functions"][0]["name"] == "CLÁSSICO"
    assert b2.solvers[sid]["name"] == "ajuste"
    assert b2.cards[calc].values[0]["value"] == pytest.approx(b.cards[calc].values[0]["value"])
    # functions are written out in exported scripts, which still run
    text, files = script.export(b2, str(tmp_path / "fit.py"))
    assert "CLÁSSICO(t: number, Rinf: number, k: number)" in text
    assert "single_value(" in text and "def single_value" in text
    ns = runpy.run_path(str(tmp_path / "fit.py"))
    assert ns["rmse"] == pytest.approx(b.cards[calc].values[0]["value"])


def test_server_saves_stb(tmp_path):
    from spreadtables_kernel.server import Kernel
    k = Kernel(lambda frame: None)
    out = k.m_save_board(str(tmp_path / "board"))
    assert out[0]["path"].endswith("board.stb")
    out = k.m_save_board(str(tmp_path / "old.spreadtables"))
    assert out[0]["path"].endswith("old.spreadtables")


def test_check_function_body():
    from spreadtables_kernel.server import Kernel
    k = Kernel(lambda frame: None)
    ok = k.m_check_formula("=[a] * 2", params=[{"name": "a", "kind": "number"}], name="dbl")
    assert ok["ok"] and ok["canonical"] == "=[a] * 2"
    bad = k.m_check_formula("=[b]", params=[{"name": "a", "kind": "number"}], name="dbl")
    assert not bad["ok"] and "not a variable" in bad["error"]["message"]


def test_solver_splits_a_sum_of_independent_parts():
    b = Board()
    data = cmd(b, "new_table", name="d", rows=7, columns=[{"name": "t", "kind": "float"}, {"name": "R", "kind": "float"}],
               data={"t": T, "R": R})["card"]
    ps = []
    for name, start in (("a", 0.5), ("g", 0.5)):
        ps.append(cmd(b, "new_table", name=name, rows=1, columns=[{"name": "Rinf", "kind": "float"},
                                                                   {"name": "k", "kind": "float"}],
                      data={"Rinf": [start], "k": [start]})["card"])
    cmd(b, "add_formula_column", card=data, name="ma", text="=a[Rinf] * (1 - EXP(-a[k] * [t]))")
    cmd(b, "add_formula_column", card=data, name="mg", text="=g[Rinf] * (1 - 1 / (1 + [t] / g[k]))")
    calc = cmd(b, "new_calc_card", name="c")["card"]
    cmd(b, "add_calc_value", card=calc, name="ea", text="=SQRT(MEAN((d[R] - d[ma]) ^ 2))")
    cmd(b, "add_calc_value", card=calc, name="eg", text="=SQRT(MEAN((d[R] - d[mg]) ^ 2))")
    tot = cmd(b, "add_calc_value", card=calc, name="total", text="=ea + eg")["value"]
    variables = [{"card": p, "col": c, "lo": 1e-6} for p in ps for c in ("k1", "k2")]
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": tot}, "variables": variables})
    assert "2 parts" in res["message"]
    assert res["after"] == pytest.approx(0.012483 + 0.014416, abs=2e-5)
    # with a constraint the sum is solved as a whole
    res = cmd(b, "run_solver", setup={"objective": {"card": calc, "value": tot}, "variables": variables,
                                      "constraints": [{"card": calc, "value": tot, "op": ">=", "rhs": 0}]})
    assert "parts" not in res["message"]
