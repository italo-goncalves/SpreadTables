"""PREV (SPEC 7.8) and calc tables (SPEC 8.3)."""

import runpy

import pandas as pd
import pytest

from spreadtables_kernel import persist, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.formula import FormulaError


def cmd(b: Board, _command: str, **params):
    out = b.command(_command, params)
    b.recompute()
    return out


def col(b: Board, card: str, name: str) -> str:
    return b.cards[card].cols.id(name)


def values(b: Board, card: str, name: str) -> list:
    return [None if pd.isna(v) else v for v in b.cards[card].df[name].tolist()]


def exported(b: Board, tmp_path) -> dict:
    path = str(tmp_path / "board.py")
    script.export(b, path)
    return runpy.run_path(path)


# ---- PREV ------------------------------------------------------------------------------------

@pytest.fixture
def flows():
    b = Board()
    t = cmd(b, "new_table", name="flows", rows=5,
            columns=[{"name": "g", "kind": "text"}, {"name": "in", "kind": "float"}, {"name": "out", "kind": "float"}],
            data={"g": ["a", "a", "b", "a", "b"], "in": [10, 5, 7, 0, 1], "out": [1, 2, 3, 4, 5]})["card"]
    return b, t


def test_prev_running_balance(flows):
    b, t = flows
    cmd(b, "add_formula_column", card=t, name="balance", text="=PREV([balance], 0) + [in] - [out]")
    assert values(b, t, "balance") == [9, 12, 16, 12, 8]
    cmd(b, "add_formula_column", card=t, name="by group", text="=PREV([by group], 100, by=[g]) + [in] - [out]")
    assert values(b, t, "by group") == [109, 112, 104, 108, 100]


def test_prev_with_if_and_start_from_a_column(flows):
    b, t = flows
    cmd(b, "add_formula_column", card=t, name="level",
        text="=IF(PREV([level], [in] * 2) > 15, 0, PREV([level], [in] * 2) + [in])")
    # first row starts from 20 (> 15) -> 0; then 0+5, 5+7=12, 12+0, 12+1
    assert values(b, t, "level") == [0, 5, 12, 12, 13]
    cmd(b, "add_formula_column", card=t, name="share", text="=PREV([share], 0) + [in] / SUM([in])")
    assert values(b, t, "share")[-1] == pytest.approx(1.0)


def test_prev_only_names_its_own_column(flows):
    b, t = flows
    with pytest.raises(FormulaError, match="only name the column its formula is in"):
        cmd(b, "add_formula_column", card=t, name="x", text="=PREV([in], 0)")
    calc = cmd(b, "new_calc_card")["card"]
    with pytest.raises(FormulaError, match="only works in a formula column"):
        cmd(b, "add_calc_value", card=calc, name="v", text="=PREV([in], 0)")
    with pytest.raises(CommandError, match="inside an aggregate"):
        cmd(b, "add_formula_column", card=t, name="y", text="=SUM(PREV([y], 0))")


def test_prev_exports_as_a_loop(flows, tmp_path):
    b, t = flows
    cmd(b, "add_formula_column", card=t, name="balance", text="=PREV([balance], 0) + [in] - [out]")
    cmd(b, "add_formula_column", card=t, name="by group", text="=PREV([by group], 100, by=[g]) + [in] - [out]")
    ns = exported(b, tmp_path)
    assert "def scan(" in open(tmp_path / "board.py").read()
    got = ns[b.pynames()[t]]
    assert got["balance"].tolist() == values(b, t, "balance")
    assert got["by group"].tolist() == values(b, t, "by group")


# ---- calc tables -----------------------------------------------------------------------------

@pytest.fixture
def pnl():
    b = Board()
    t = cmd(b, "new_calc_table", name="pnl", rows=4,
            columns=[{"name": "item", "kind": "text"}, {"name": "amount", "kind": "float"}],
            data={"item": ["Revenue", "Cost", "Gross margin", "Tax"], "amount": [100, 60, None, None]})["card"]
    a = col(b, t, "amount")
    cmd(b, "edit_cell", card=t, row=2, col=a, text="=[amount]@Revenue - [amount]@Cost")
    cmd(b, "edit_cell", card=t, row=3, col=a, text="=[amount]@{Gross margin} * 0.3")
    return b, t


def test_cell_formulas_by_row_name(pnl):
    b, t = pnl
    assert values(b, t, "amount") == [100, 60, 40, pytest.approx(12)]
    calc = cmd(b, "new_calc_card")["card"]
    v = cmd(b, "add_calc_value", card=calc, name="net", text="=pnl[amount]@{Gross margin} - pnl[amount]@Tax")
    assert b.cards[calc].value(v["value"])["value"] == pytest.approx(28)
    # an ordinary table reads a calc table cell as one value
    other = cmd(b, "new_table", name="o", rows=2, columns=[{"name": "x", "kind": "float"}], data={"x": [1, 2]})["card"]
    cmd(b, "add_formula_column", card=other, name="y", text="=[x] * pnl[amount]@Revenue")
    assert values(b, other, "y") == [100, 200]


def test_renaming_a_row_rewrites_formulas_and_deleting_it_is_refused(pnl):
    b, t = pnl
    item = col(b, t, "item")
    cmd(b, "edit_cell", card=t, row=0, col=item, text="Sales")
    cells = b.meta()["cards"][0]["calc"]["cells"]
    assert {c["text"] for c in cells} == {"=[amount]@Sales - [amount]@Cost", "=[amount]@{Gross margin} * 0.3"}
    assert values(b, t, "amount")[2] == 40
    with pytest.raises(CommandError, match="“Sales” of pnl is used by pnl\\[amount\\]@{Gross margin}"):
        cmd(b, "delete_rows", card=t, rows=[0])
    # a row nobody names can go, and its own formula goes with it
    cmd(b, "delete_rows", card=t, rows=[3])
    assert len(b.cards[t].overrides()) == 1


def test_row_names_are_unique_and_must_exist(pnl):
    b, t = pnl
    with pytest.raises(CommandError, match="unique"):
        cmd(b, "edit_cell", card=t, row=1, col=col(b, t, "item"), text="revenue")
    with pytest.raises(FormulaError, match="No row called “Profit”"):
        cmd(b, "edit_cell", card=t, row=3, col=col(b, t, "amount"), text="=[amount]@Profit")
    with pytest.raises(CommandError, match="Row names are typed in"):
        cmd(b, "edit_cell", card=t, row=3, col=col(b, t, "item"), text="=1")
    plain = cmd(b, "new_table", name="plain", rows=1, columns=[{"name": "x", "kind": "float"}])["card"]
    with pytest.raises(FormulaError, match="not a calc table"):
        cmd(b, "add_formula_column", card=plain, name="y", text="=[x]@1")


def test_column_formula_with_overrides(pnl):
    b, t = pnl
    cmd(b, "add_formula_column", card=t, name="share", text="=[amount] / [amount]@Revenue")
    s = col(b, t, "share")
    assert values(b, t, "share") == [1, 0.6, 0.4, pytest.approx(0.12)]
    cmd(b, "edit_cell", card=t, row=0, col=s, text="5")           # a value over the formula
    cmd(b, "edit_cell", card=t, row=1, col=s, text="=[share]@Revenue * 2")
    assert values(b, t, "share")[:2] == [5, 10]
    cmd(b, "clear_cells", card=t, rows=[0, 1], cols=[s])          # back to the column's formula
    assert values(b, t, "share")[:2] == [1, 0.6]


def test_lookup_by_value_allows_cells_to_chain_across_columns(tmp_path):
    b = Board()
    t = cmd(b, "new_calc_table", name="years", rows=3,
            columns=[{"name": "year", "kind": "int"}, {"name": "flow", "kind": "float"}],
            data={"year": [2024, 2025, 2026], "flow": [10, -3, 5]})["card"]
    cmd(b, "add_formula_column", card=t, name="closing", text="=[flow]")
    cmd(b, "add_formula_column", card=t, name="opening", text="=[closing]@([year] - 1) ?? 0")
    cmd(b, "edit_formula_column", card=t, col=col(b, t, "closing"), text="=[opening] + [flow]")
    assert values(b, t, "opening") == [0, 10, 7]
    assert values(b, t, "closing") == [10, 7, 12]
    calc = cmd(b, "new_calc_card")["card"]
    v = cmd(b, "add_calc_value", card=calc, name="last", text="=years[closing]@2026")
    assert b.cards[calc].value(v["value"])["value"] == 12
    ns = exported(b, tmp_path)
    got = ns[b.pynames()[t]]
    assert got["closing"].tolist() == [10, 7, 12]
    assert ns["last"] == 12


def test_prev_in_a_calc_table(tmp_path):
    b = Board()
    t = cmd(b, "new_calc_table", name="steps", rows=3,
            columns=[{"name": "step", "kind": "int"}, {"name": "x", "kind": "float"}],
            data={"step": [0, 1, 2], "x": [1, 2, 3]})["card"]
    cmd(b, "add_formula_column", card=t, name="total", text="=PREV([total], 0) + [x]")
    assert values(b, t, "total") == [1, 3, 6]
    cmd(b, "edit_cell", card=t, row=1, col=col(b, t, "total"), text="100")
    assert values(b, t, "total") == [1, 100, 103]
    ns = exported(b, tmp_path)
    assert ns[b.pynames()[t]]["total"].tolist() == [1, 100, 103]


def test_loops_and_type_errors_show_on_the_cells(pnl):
    b, t = pnl
    a = col(b, t, "amount")
    out = cmd(b, "edit_cell", card=t, row=0, col=a, text="=[amount]@Tax")
    errs = b.cards[t].cell_errors
    assert "loop" in errs[(0, a)]
    assert "[amount]@Revenue" in errs[(0, a)]
    assert out["error"]
    cmd(b, "set_cell_formula", card=t, row=0, col=a, text=None)
    assert values(b, t, "amount")[0] == 100
    cmd(b, "edit_cell", card=t, row=1, col=a, text='="sixty"')
    assert "holds numbers" in b.cards[t].cell_errors[(1, a)]
    assert "Uses [amount]@Cost" not in b.cards[t].cell_errors.get((2, a), "")


def test_size_cap_and_copy_as_calc_table():
    b = Board()
    with pytest.raises(CommandError, match="at most 10,000 cells"):
        cmd(b, "new_calc_table", rows=6000)
    src = cmd(b, "new_table", name="params", rows=2,
              columns=[{"name": "model", "kind": "text"}, {"name": "k", "kind": "float"}],
              data={"model": ["a", "b"], "k": [0.5, 0.7]})["card"]
    cmd(b, "add_formula_column", card=src, name="k2", text="=[k] * 2")
    c = cmd(b, "copy_as_calc_table", card=src)["card"]
    t = b.cards[c]
    assert t.calc and t.cols.names() == ["model", "k", "k2"] and not t.formulas
    assert values(b, c, "k2") == [1.0, 1.4]
    cmd(b, "edit_cell", card=src, row=1, col=col(b, src, "model"), text="a")
    with pytest.raises(CommandError, match="unique"):
        cmd(b, "copy_as_calc_table", card=src)


def test_suggest_and_promote_a_column_formula(tmp_path):
    b = Board()
    t = cmd(b, "new_calc_table", name="lines", rows=3,
            columns=[{"name": "item", "kind": "text"}, {"name": "price", "kind": "float"},
                     {"name": "qty", "kind": "float"}, {"name": "total", "kind": "float"}],
            data={"item": ["a", "b", "c"], "price": [2, 3, 4], "qty": [1, 2, 3], "total": [None, None, 99]})["card"]
    tot = col(b, t, "total")
    cmd(b, "edit_cell", card=t, row=0, col=tot, text="=[price] * [qty]")
    cmd(b, "edit_cell", card=t, row=1, col=tot, text="=[price]*[qty]")
    meta = b.meta()["cards"][0]["calc"]
    assert meta["suggest"] == [{"col": tot, "text": "=[price] * [qty]", "count": 2}]
    cmd(b, "promote_cell_formulas", card=t, col=tot, text="=[price] * [qty]")
    c = b.cards[t]
    assert c.is_formula(tot) and values(b, t, "total") == [2, 6, 99]
    assert c.overrides() == [{"row": 2, "col": tot, "value": 99.0}]
    b.undo()
    b.recompute()
    assert not b.cards[t].is_formula(tot) and values(b, t, "total") == [2, 6, 99]


def test_solver_changes_only_plain_cells_of_a_calc_table():
    b = Board()
    t = cmd(b, "new_calc_table", name="p", rows=2,
            columns=[{"name": "item", "kind": "text"}, {"name": "v", "kind": "float"}],
            data={"item": ["a", "b"], "v": [0.0, 0.0]})["card"]
    v = col(b, t, "v")
    cmd(b, "edit_cell", card=t, row=1, col=v, text="=[v]@a * 2")
    calc = cmd(b, "new_calc_card", name="fit")["card"]
    obj = cmd(b, "add_calc_value", card=calc, name="err", text="=(p[v]@a - 3) ^ 2 + (p[v]@b - 6) ^ 2")["value"]
    res = cmd(b, "run_solver", setup={"name": "s", "objective": {"card": calc, "value": obj}, "goal": "min",
                                      "variables": [{"card": t, "col": v, "lo": None, "hi": None}],
                                      "constraints": [], "method": "auto", "max_seconds": 10})
    assert res["after"] == pytest.approx(0, abs=1e-6)
    assert values(b, t, "v") == [pytest.approx(3, abs=1e-3), pytest.approx(6, abs=1e-3)]
    assert b.cards[t].override(1, v)["text"] == "=[v]@a * 2"


def test_calc_table_save_load_undo_and_export(pnl, tmp_path):
    b, t = pnl
    cmd(b, "add_formula_column", card=t, name="share", text="=[amount] / [amount]@Revenue")
    path = str(tmp_path / "x.stb")
    persist.save(b, path)
    b2 = Board()
    persist.load(path, b2)
    b2.recompute()
    pd.testing.assert_frame_equal(b.cards[t].df, b2.cards[t].df)
    assert b2.cards[t].calc["rownames"] == col(b, t, "item")
    ns = exported(b, tmp_path)
    got = ns[b.pynames()[t]].reset_index(drop=True)
    pd.testing.assert_frame_equal(got, b.cards[t].df.reset_index(drop=True), check_dtype=False,
                                  check_index_type=False)
    b.undo()          # the share column
    b.undo()          # the Tax formula
    b.recompute()
    assert values(b, t, "amount") == [100, 60, 40, None]
