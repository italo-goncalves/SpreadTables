"""Table navigation: "all except" value filters, the row filter and Find."""

import numpy as np
import pandas as pd
import pytest

from conftest import col
from spreadtables_kernel import analysis, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.formula import FormulaError


def shown(board, card, name):
    c = board.cards[card]
    pos = board.view_positions(c)
    df = c.df if pos is None else c.df.iloc[pos]
    return df[name]


def test_exclude_values_filter(board, mpg):
    o = col(board, mpg, "origin")
    board.command("filter", {"card": mpg, "col": o, "spec": {"kind": "values", "values": ["usa"], "exclude": True}})
    s = shown(board, mpg, "origin")
    assert "usa" not in set(s) and len(s) == 398 - 249
    # nulls are kept unless excluded: horsepower has 6 missing values
    h = col(board, mpg, "horsepower")
    board.command("clear_filter", {"card": mpg})
    board.command("filter", {"card": mpg, "col": h, "spec": {"kind": "values", "values": [150.0], "exclude": True}})
    assert shown(board, mpg, "horsepower").isna().sum() == 6
    board.command("filter", {"card": mpg, "col": h, "spec": {"kind": "values", "values": [150.0, None], "exclude": True}})
    assert shown(board, mpg, "horsepower").isna().sum() == 0


def test_row_filter_combines_with_column_filters(board, mpg):
    board.command("row_filter", {"card": mpg, "text": '[mpg] > 30 or [origin] = "europe"'})
    c = board.cards[mpg]
    expect = c.df[(c.df.mpg > 30) | (c.df.origin == "europe")]
    assert board.view_count(c) == len(expect)
    board.command("filter", {"card": mpg, "col": col(board, mpg, "origin"), "spec": {"kind": "values", "values": ["japan"]}})
    assert board.view_count(c) == len(expect[expect.origin == "japan"])
    # an aggregate over the whole column is allowed
    board.command("row_filter", {"card": mpg, "text": "[mpg] > MEAN([mpg])"})
    board.command("clear_filter", {"card": mpg})
    assert board.view_count(c) == int((c.df.mpg > c.df.mpg.mean()).sum())
    # clear_filter keeps the row filter unless asked
    assert board.meta()["cards"][0]["view"]["rows"]["text"] == "=[mpg] > MEAN([mpg])"
    board.command("clear_filter", {"card": mpg, "rows": True})
    assert board.view_positions(c) is None


def test_row_filter_errors(board, mpg):
    with pytest.raises(FormulaError):
        board.command("row_filter", {"card": mpg, "text": "[nope] > 1"})
    # not true/false: kept, marked broken, hides nothing
    board.command("row_filter", {"card": mpg, "text": "[mpg] * 2"})
    c = board.cards[mpg]
    assert board.view_count(c) == len(c.df)
    rows = board.meta()["cards"][0]["view"]["rows"]
    assert rows["error"] and "true or false" in rows["error"]
    with pytest.raises(CommandError):
        board.command("apply_view_as_table", {"card": mpg})
    # a missing result counts as false
    board.command("row_filter", {"card": mpg, "text": "[horsepower] > 0"})
    assert board.view_count(c) == len(c.df) - 6
    assert board.meta()["cards"][0]["view"]["rows"]["error"] is None


def test_row_filter_undo_rename_and_follow_edits(board, mpg):
    board.command("row_filter", {"card": mpg, "text": "[cylinders] = 3"})
    c = board.cards[mpg]
    assert board.view_count(c) == 4
    board.command("rename_column", {"card": mpg, "col": col(board, mpg, "cylinders"), "name": "cyl"})
    board.recompute()
    assert board.meta()["cards"][0]["view"]["rows"]["text"] == "=[cyl] = 3"
    # an edit to a row outside the filtered set brings it in
    first = int(c.df.index[c.df.cyl != 3][0])
    board.command("edit_cell", {"card": mpg, "row": first, "col": col(board, mpg, "cyl"), "text": "3"})
    board.recompute()
    assert board.view_count(c) == 5
    board.undo()
    board.undo()
    board.undo()
    board.recompute()
    assert "rows" not in c.view


def test_row_filter_uses_another_table(board, mpg, iris):
    board.command("row_filter", {"card": mpg, "text": "[mpg] > MAX(iris[sepal_length]) * 5"})
    c = board.cards[mpg]
    assert board.view_count(c) == int((c.df.mpg > 7.9 * 5).sum())
    # a change in the other table reaches the view
    board.command("edit_cell", {"card": iris, "row": 0, "col": col(board, iris, "sepal_length"), "text": "9"})
    board.recompute()
    assert board.view_count(c) == int((c.df.mpg > 45).sum())


def test_current_view_as_new_table_with_row_filter(board, mpg, tmp_path):
    board.command("row_filter", {"card": mpg, "text": "[mpg] > 35"})
    board.command("filter", {"card": mpg, "col": col(board, mpg, "origin"), "spec": {"kind": "values", "values": ["usa"], "exclude": True}})
    board.command("sort", {"card": mpg, "keys": [[col(board, mpg, "mpg"), False]]})
    v = board.command("apply_view_as_table", {"card": mpg})["card"]
    src = board.cards[mpg].df
    out = board.cards[v].df
    expect = src[(src.mpg > 35) & (src.origin != "usa")].sort_values("mpg", ascending=False, kind="stable")
    assert list(out.mpg) == list(expect.mpg)
    # it follows source edits like any derived table
    board.command("edit_cell", {"card": mpg, "row": int(expect.index[0]), "col": col(board, mpg, "mpg"), "text": "10"})
    board.recompute()
    assert len(board.cards[v].df) == len(expect) - 1
    # the exported script reproduces it
    text, _ = script.export(board, str(tmp_path / "b.py"))
    ns: dict = {"__file__": str(tmp_path / "b.py")}
    exec(compile(text, "b.py", "exec"), ns)  # noqa: S102
    pyname = board.pynames()[v]
    assert list(ns[pyname].mpg) == list(board.cards[v].df.mpg)


def _find_all(board, card, q, **kw):
    r = analysis.find(board, card, q, **kw)
    assert r["done"]
    return r


def test_find_steps_through_matches_in_view_order():
    df = pd.DataFrame({"a": ["apple", "Banana", "cherry", "date"], "b": [1.5, 2.0, 3.14159, None],
                       "c": ["x", "APPLE pie", "y", "z"]})
    b = Board()
    b.begin("x")
    c = b.add_table(df, "t", origin={"type": "source", "file": None})
    b.commit()
    b.recompute()
    a, bb, cc = (c.cols.id(n) for n in "abc")
    r = _find_all(b, c.id, "apple")
    assert r["found"] == 2
    s = analysis.find_step(b, c.id, "apple", row=-1, col=None)
    assert (s["row"], s["col"], s["index"], s["total"]) == (0, a, 1, 2)
    s = analysis.find_step(b, c.id, "apple", row=0, col=a)
    assert (s["row"], s["col"], s["index"]) == (1, cc, 2)
    s = analysis.find_step(b, c.id, "apple", row=1, col=cc)      # wraps around
    assert (s["row"], s["index"]) == (0, 1)
    s = analysis.find_step(b, c.id, "apple", row=0, col=a, backward=True)
    assert (s["row"], s["col"]) == (1, cc)
    # displayed text: 3.14159 shows as 3.14159 at 6 digits, 3.14 at 3
    assert _find_all(b, c.id, "3.14", digits=3)["found"] == 1
    assert _find_all(b, c.id, "3.1415", digits=3)["found"] == 0
    # empty cells never match; regex; only some columns
    assert _find_all(b, c.id, "^$", regex=True)["found"] == 0
    assert _find_all(b, c.id, "^[ab]", regex=True)["found"] == 3
    assert _find_all(b, c.id, "apple", cols=[cc])["found"] == 1
    with pytest.raises(CommandError):
        analysis.find(b, c.id, "(", regex=True)


def test_find_respects_view_and_goes_stale(board, mpg):
    c = board.cards[mpg]
    nm = col(board, mpg, "name")
    board.command("filter", {"card": mpg, "col": col(board, mpg, "origin"), "spec": {"kind": "values", "values": ["japan"]}})
    assert _find_all(board, mpg, "ford", cols=[nm])["found"] == 0
    assert analysis.find_hidden(board, mpg, "ford", cols=[nm])["hidden"] == int(c.df.name.str.contains("ford").sum())
    board.command("sort", {"card": mpg, "keys": [[col(board, mpg, "mpg"), False]]})
    assert analysis.find_step(board, mpg, "ford", cols=[nm])["stale"]
    r = _find_all(board, mpg, "toyota", cols=[nm])
    s = analysis.find_step(board, mpg, "toyota", cols=[nm])
    pos = board.view_positions(c)
    assert "toyota" in c.df.name.iloc[pos[s["row"]]]
    assert s["total"] == r["found"]


def test_find_in_chunks_matches_one_pass():
    rng = np.random.default_rng(0)
    n = 10_000
    df = pd.DataFrame({"a": rng.integers(0, 100, n), "b": rng.choice(["red", "green", "blue"], n)})
    b = Board()
    b.begin("x")
    c = b.add_table(df, "t", origin={"type": "source", "file": None})
    b.commit()
    b.recompute()
    one = _find_all(b, c.id, "e")["found"]
    for r0 in range(0, n, 3000):
        r = analysis.find(b, c.id, "e", r0=r0, r1=r0 + 3000)
    assert r["done"] and r["found"] == one
    flat = c._find["parts"]
    assert np.all(np.diff(np.concatenate(flat)) > 0)
    with pytest.raises(CommandError):
        analysis.find(b, c.id, "e", r0=5000, r1=6000)


def test_filter_from_cells(board, mpg):
    c = board.cards[mpg]
    o, h = col(board, mpg, "origin"), col(board, mpg, "horsepower")
    usa = [int(x) for x in c.df.index[c.df.origin == "usa"][:3]]
    jp = int(c.df.index[c.df.origin == "japan"][0])
    board.command("filter_from_cells", {"card": mpg, "col": o, "rows": usa + [jp], "mode": "only"})
    assert c.view["filters"][o] == {"kind": "values", "values": ["usa", "japan"]}
    # exclude narrows an existing value filter
    board.command("filter_from_cells", {"card": mpg, "col": o, "rows": [jp], "mode": "exclude"})
    assert c.view["filters"][o] == {"kind": "values", "values": ["usa"]}
    # with no value filter it becomes "all except", and grows
    board.command("clear_filter", {"card": mpg})
    board.command("filter_from_cells", {"card": mpg, "col": o, "rows": [jp], "mode": "exclude"})
    board.command("filter_from_cells", {"card": mpg, "col": o, "rows": usa[:1], "mode": "exclude"})
    assert c.view["filters"][o] == {"kind": "values", "exclude": True, "values": ["japan", "usa"]}
    assert set(shown(board, mpg, "origin")) == {"europe"}
    # bounds keep the other bound; raw values, not display text
    hp = c.df.horsepower
    r_lo, r_hi = int(hp.idxmin()), int(hp.idxmax())
    board.command("filter_from_cells", {"card": mpg, "col": h, "rows": [r_lo], "mode": "min"})
    board.command("filter_from_cells", {"card": mpg, "col": h, "rows": [r_hi], "mode": "max"})
    assert c.view["filters"][h] == {"kind": "range", "min": hp.min(), "max": hp.max()}
    with pytest.raises(CommandError):
        board.command("filter_from_cells", {"card": mpg, "col": o, "rows": [jp], "mode": "min"})
    # missing values are a value too
    na = int(hp.index[hp.isna()][0])
    board.command("filter_from_cells", {"card": mpg, "col": h, "rows": [na], "mode": "only"})
    assert c.view["filters"][h] == {"kind": "values", "values": [None]}


def test_date_range_filter_and_code():
    df = pd.DataFrame({"d": pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01"]), "x": [1, 2, 3]})
    b = Board()
    b.begin("x")
    c = b.add_table(df, "t", origin={"type": "source", "file": None})
    b.commit()
    b.recompute()
    d = c.cols.id("d")
    b.command("filter_from_cells", {"card": c.id, "col": d, "rows": [1], "mode": "min"})
    assert b.view_count(c) == 2
    v = b.command("apply_view_as_table", {"card": c.id})["card"]
    assert "pd.Timestamp('2024-02-01 00:00:00')" in "\n".join(b.cards[v].recipe_code)
