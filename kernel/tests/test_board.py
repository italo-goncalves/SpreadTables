import io
import os
import runpy

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from spreadtables_kernel import analysis, persist, plots, script
from spreadtables_kernel.board import Board, CommandError
from spreadtables_kernel.server import Kernel, decode, encode

from conftest import col, import_file


def test_import_mpg(board, mpg):
    c = board.cards[mpg]
    assert c.name == "mpg"
    assert len(c.df) == 398
    assert c.cols.names()[:3] == ["mpg", "cylinders", "displacement"]
    assert c.df.index.name == "_row"
    assert board.cards[mpg].kind_of(col(board, mpg, "horsepower")) == "float"
    assert board.cards[mpg].kind_of(col(board, mpg, "name")) == "text"


# ---- edits and undo --------------------------------------------------------------------------

def test_edit_cell_undo_redo(board, mpg):
    k = col(board, mpg, "mpg")
    board.command("edit_cell", {"card": mpg, "row": 0, "col": k, "text": "99.5"})
    board.recompute()
    assert board.cards[mpg].df.at[0, "mpg"] == 99.5
    e = board.cards[mpg].edits[-1]
    assert e["op"] == "at" and e["prev"] == 18.0
    assert board.changes(mpg)[0]["code"] == "df.at[0, 'mpg'] = 99.5"
    board.undo()
    board.recompute()
    assert board.cards[mpg].df.at[0, "mpg"] == 18.0
    board.redo()
    board.recompute()
    assert board.cards[mpg].df.at[0, "mpg"] == 99.5


def test_edit_type_errors(board, mpg):
    with pytest.raises(Exception, match="not a number"):
        board.command("edit_cell", {"card": mpg, "row": 0, "col": col(board, mpg, "mpg"), "text": "abc"})
    assert board.cards[mpg].edits == []


def test_paste_block_uses_loc(board, mpg):
    k1, k2 = col(board, mpg, "mpg"), col(board, mpg, "cylinders")
    board.command("paste_block", {"card": mpg, "rows": [2, 3, 4], "cols": [k1, k2],
                                  "values": [["1", "2"], ["3", "4"], ["5", "6"]]})
    board.recompute()
    e = board.cards[mpg].edits[-1]
    assert e["op"] == "loc" and e["rows"] == [2, 4]
    assert board.changes(mpg)[0]["code"] == "df.loc[2:4, ['mpg', 'cylinders']] = [[1.0, 2], [3.0, 4], [5.0, 6]]"
    assert board.cards[mpg].df.loc[2:4, "cylinders"].tolist() == [2, 4, 6]


def test_paste_scattered_rows_after_sort(board, mpg):
    k = col(board, mpg, "mpg")
    board.command("paste_block", {"card": mpg, "rows": [10, 3], "cols": [k], "values": [["1"], ["2"]]})
    e = board.cards[mpg].edits[-1]
    assert e["labels"] == [10, 3]


def test_rows_columns_structure(board, iris):
    board.command("insert_rows", {"card": iris, "pos": 0, "count": 2})
    board.command("insert_column", {"card": iris, "name": "notes", "pos": 1})
    k = col(board, iris, "species")
    board.command("rename_column", {"card": iris, "col": k, "name": "Species name"})
    board.recompute()
    c = board.cards[iris]
    assert len(c.df) == 152
    assert list(c.df.index[:2]) == [150, 151]
    assert c.cols.names()[1] == "notes"
    assert "Species name" in c.df.columns
    board.command("delete_rows", {"card": iris, "rows": [150, 151, 0]})
    board.recompute()
    assert len(board.cards[iris].df) == 149
    for _ in range(4):
        board.undo()
    board.recompute()
    assert len(board.cards[iris].df) == 150
    assert board.cards[iris].cols.names() == ["sepal_length", "sepal_width", "petal_length", "petal_width", "species"]


def test_names_with_special_chars(board, iris):
    k = col(board, iris, "sepal_length")
    board.command("rename_column", {"card": iris, "col": k, "name": "Sépal [cm] {x} \"q\""})
    board.command("add_formula_column", {"card": iris, "name": "double it", "text": '=[Sépal [cm]] {x} "q"] * 2'})
    board.recompute()
    c = board.cards[iris]
    assert c.df["double it"].iloc[0] == pytest.approx(10.2)
    with pytest.raises(Exception, match="only by case"):
        board.command("rename_column", {"card": iris, "col": col(board, iris, "species"), "name": "DOUBLE IT"})


def test_revert_single_edit(board, mpg):
    k = col(board, mpg, "mpg")
    board.command("edit_cell", {"card": mpg, "row": 0, "col": k, "text": "1"})
    board.command("edit_cell", {"card": mpg, "row": 1, "col": k, "text": "2"})
    first = board.cards[mpg].edits[0]["n"]
    board.command("revert_edit", {"card": mpg, "n": first})
    board.recompute()
    df = board.cards[mpg].df
    assert df.at[0, "mpg"] == 18.0 and df.at[1, "mpg"] == 2.0
    assert len(board.cards[mpg].edits) == 3


def test_derived_tables_are_read_only(board, mpg):
    r = board.command("group_by", {"card": mpg, "keys": [col(board, mpg, "origin")],
                                   "aggs": [{"col": col(board, mpg, "mpg"), "fn": "mean"}]})
    with pytest.raises(CommandError, match="read-only"):
        board.command("edit_cell", {"card": r["card"], "row": 0, "col": board.cards[r["card"]].cols.ids()[1], "text": "1"})


# ---- recipes and live recompute -------------------------------------------------------------

def test_group_by_live_recompute(board, mpg):
    r = board.command("group_by", {"card": mpg, "keys": [col(board, mpg, "origin")],
                                   "aggs": [{"col": col(board, mpg, "mpg"), "fn": "mean"},
                                            {"col": col(board, mpg, "mpg"), "fn": "size"}]})
    g = board.cards[r["card"]]
    assert g.cols.names() == ["origin", "mpg mean", "rows"]
    usa_before = g.df.set_index("origin").at["usa", "mpg mean"]
    board.command("edit_cell", {"card": mpg, "row": 0, "col": col(board, mpg, "mpg"), "text": "1000"})
    board.recompute()
    usa_after = board.cards[r["card"]].df.set_index("origin").at["usa", "mpg mean"]
    assert usa_after > usa_before
    assert {e["from"] for e in board.edges()} == {mpg}


def test_pivot_melt_join_dedupe(board, mpg, iris):
    p = board.command("pivot", {"card": mpg, "index": [col(board, mpg, "model_year")],
                                "columns": [col(board, mpg, "origin")], "values": [col(board, mpg, "mpg")],
                                "agg": "mean"})
    pc = board.cards[p["card"]]
    assert pc.cols.names() == ["model_year", "europe", "japan", "usa"]
    m = board.command("melt", {"card": p["card"], "id_vars": [pc.cols.id("model_year")]})
    assert len(board.cards[m["card"]].df) == 13 * 3
    d = board.command("dedupe", {"card": iris, "subset": [col(board, iris, "species")]})
    assert len(board.cards[d["card"]].df) == 3
    j = board.command("join", {"left": iris, "right": d["card"],
                               "on": [[col(board, iris, "species"), board.cards[d["card"]].cols.id("species")]],
                               "how": "left"})
    assert len(board.cards[j["card"]].df) == 150
    assert "sepal_length_left" in board.cards[j["card"]].cols.names()
    s = board.command("summary_stats", {"card": iris})
    assert board.cards[s["card"]].df["column"].tolist()[0] == "sepal_length"


def test_pivot_multiple_values_flattens(board, mpg):
    p = board.command("pivot", {"card": mpg, "index": [col(board, mpg, "cylinders")],
                                "columns": [col(board, mpg, "origin")],
                                "values": [col(board, mpg, "mpg"), col(board, mpg, "weight")], "agg": "max"})
    names = board.cards[p["card"]].cols.names()
    assert "mpg · usa" in names and "weight · japan" in names


def test_view_sort_filter_and_apply(board, mpg):
    k = col(board, mpg, "mpg")
    board.command("sort", {"card": mpg, "keys": [[k, False]]})
    board.command("filter", {"card": mpg, "col": col(board, mpg, "origin"), "spec": {"kind": "values", "values": ["japan"]}})
    c = board.cards[mpg]
    pos = board.view_positions(c)
    assert len(pos) == 79
    first = c.df.iloc[pos[0]]
    assert first["origin"] == "japan" and first["mpg"] == c.df[c.df.origin == "japan"].mpg.max()
    meta, buf = analysis.viewport(board, mpg, 0, 50)
    t = pa.ipc.open_stream(io.BytesIO(buf)).read_all()
    assert t.num_rows == 50 and meta["nview"] == 79
    assert t.column(k).to_pylist()[0] == "46.6"
    v = board.command("apply_view_as_table", {"card": mpg})
    assert len(board.cards[v["card"]].df) == 79
    board.undo()
    board.undo()
    board.undo()
    assert board.view_positions(board.cards[mpg]) is None


def test_freeze_and_detach(board, mpg):
    r = board.command("dedupe", {"card": mpg, "subset": [col(board, mpg, "origin")]})
    board.command("freeze", {"card": r["card"]})
    board.command("delete_rows", {"card": mpg, "rows": [0]})
    board.recompute()
    assert len(board.cards[r["card"]].df) == 3
    board.command("detach", {"card": r["card"]})
    board.recompute()
    assert not board.cards[r["card"]].derived
    board.command("edit_cell", {"card": r["card"], "row": 0, "col": board.cards[r["card"]].cols.ids()[0], "text": "5"})


# ---- formulas and calc ------------------------------------------------------------------------

def test_formula_column_and_rename_propagation(board, mpg):
    board.command("add_formula_column", {"card": mpg, "name": "kpl", "text": "=ROUND([mpg] * 0.425144, 2)"})
    board.recompute()
    c = board.cards[mpg]
    assert c.df["kpl"].iloc[0] == 7.65
    board.command("rename_column", {"card": mpg, "col": col(board, mpg, "mpg"), "name": "miles per gallon"})
    board.recompute()
    f = c.formulas[0]
    assert f["text"] == "=ROUND([miles per gallon] * 0.425144, 2)"
    assert c.df["kpl"].iloc[0] == 7.65


def test_calc_values_and_cross_refs(board, mpg):
    r = board.command("new_calc_card", {"name": "kpis"})
    board.command("add_calc_value", {"card": r["card"], "name": "mean mpg", "text": "=MEAN(mpg[mpg])"})
    board.command("add_calc_value", {"card": r["card"], "name": "double", "text": "={mean mpg} * 2"})
    board.recompute()
    vals = {v["name"]: v["value"] for v in board.cards[r["card"]].values}
    assert vals["mean mpg"] == pytest.approx(23.514572864)
    assert vals["double"] == pytest.approx(2 * 23.514572864)
    board.command("add_formula_column", {"card": mpg, "name": "above", "text": "=[mpg] > {mean mpg}"})
    board.recompute()
    assert board.cards[mpg].df["above"].sum() == (board.cards[mpg].df["mpg"] > vals["mean mpg"]).sum()
    # a loop is refused
    with pytest.raises(CommandError, match="loop"):
        board.command("edit_calc_value", {"card": r["card"], "value": "v1", "text": "=MEAN(mpg[above])"})


def test_conditional_formats_in_viewport(board, iris):
    k = col(board, iris, "petal_length")
    board.command("add_conditional_format", {"card": iris, "rule": {"kind": "scale", "col": k}})
    board.command("add_conditional_format", {"card": iris, "rule": {"kind": "bars", "col": col(board, iris, "sepal_width")}})
    board.command("add_conditional_format", {"card": iris, "rule": {"kind": "duplicates", "col": None, "color": "#ff9a3d"}})
    board.command("add_conditional_format", {"card": iris, "rule": {"kind": "formula", "text": '=[species] = "virginica"', "color": "#ff0000"}})
    meta, buf = analysis.viewport(board, iris, 140, 150)
    t = pa.ipc.open_stream(io.BytesIO(buf)).read_all()
    assert "__bg_" + k in t.column_names
    assert "__bar_" + col(board, iris, "sepal_width") in t.column_names


def test_column_summary_and_uniques(board, mpg):
    s = analysis.column_summary(board, mpg)
    hp = s[col(board, mpg, "horsepower")]
    assert hp["missing"] == 6 and hp["kind"] == "float" and len(hp["hist"]) == 16
    o = s[col(board, mpg, "origin")]
    assert o["top"][0] == ["usa", 249]
    u = analysis.unique_values(board, mpg, col(board, mpg, "cylinders"))
    assert [v["value"] for v in u["values"]] == [3, 4, 5, 6, 8]
    dup = board.command("count_duplicates", {"card": mpg, "cols": [col(board, mpg, "name")]})
    assert dup["extra_copies"] > 0


def test_plots(board, iris):
    r = board.command("new_plot", {"card": iris, "spec": {"mark": "point", "x": col(board, iris, "sepal_length"),
                                                          "y": [col(board, iris, "sepal_width"), col(board, iris, "petal_width")]}})
    d = plots.plot_data(board, r["card"])
    assert len(d["rows"]) == 300 and {s["name"] for s in d["series"]} == {"sepal_width", "petal_width"}
    board.command("edit_plot", {"card": r["card"], "spec": {"mark": "histogram", "y": [], "color": col(board, iris, "species")}})
    d = plots.plot_data(board, r["card"])
    assert sum(x["count"] for x in d["rows"]) == 150
    board.command("edit_plot", {"card": r["card"], "spec": {"mark": "bar", "x": col(board, iris, "species"),
                                                            "y": [col(board, iris, "petal_length")], "agg": "mean", "color": None}})
    d = plots.plot_data(board, r["card"])
    assert len(d["rows"]) == 3
    board.command("edit_plot", {"card": r["card"], "spec": {"mark": "heatmap", "x": col(board, iris, "sepal_length"),
                                                            "y": [col(board, iris, "sepal_width")], "agg": "none"}})
    d = plots.plot_data(board, r["card"])
    assert sum(x["count"] for x in d["rows"]) == 150


# ---- script export and persistence ------------------------------------------------------------

def _build_complex_board(board, mpg, iris):
    board.command("edit_cell", {"card": mpg, "row": 0, "col": col(board, mpg, "mpg"), "text": "20"})
    board.command("paste_block", {"card": mpg, "rows": list(range(1, 10)), "cols": [col(board, mpg, "cylinders")],
                                  "values": [["4"]] * 9})
    board.command("rename_column", {"card": mpg, "col": col(board, mpg, "model_year"), "name": "model year"})
    board.command("add_formula_column", {"card": mpg, "name": "kpl", "text": "=[mpg] * 0.425"})
    g = board.command("group_by", {"card": mpg, "keys": [col(board, mpg, "origin")],
                                   "aggs": [{"col": col(board, mpg, "kpl"), "fn": "mean"}]})
    calc = board.command("new_calc_card", {"name": "kpis"})
    board.command("add_calc_value", {"card": calc["card"], "name": "best", "text": "=MAX(" + "{mpg grouped}[kpl mean])"})
    board.command("add_formula_column", {"card": g["card"], "name": "share", "text": "=[kpl mean] / best"})
    p = board.command("pivot", {"card": iris, "index": [], "columns": [col(board, iris, "species")],
                                "values": [col(board, iris, "petal_length")], "agg": "mean"})
    board.recompute()
    return g["card"], p["card"]


def test_script_export_reproduces_tables(board, mpg, iris, tmp_path):
    g, p = _build_complex_board(board, mpg, iris)
    path = str(tmp_path / "board.py")
    text, _files = script.export(board, path)
    assert "df.at[0, 'mpg'] = 20.0" in text
    assert "df.loc[1:9, 'cylinders'] = [4, 4, 4, 4, 4, 4, 4, 4, 4]" in text
    ns = runpy.run_path(path)
    pyn = board.pynames()
    for cid in (mpg, iris, g, p):
        got = ns[pyn[cid]].reset_index(drop=True)
        want = board.cards[cid].df.reset_index(drop=True)
        pd.testing.assert_frame_equal(got, want, check_dtype=False, check_index_type=False)
    assert ns["best"] == pytest.approx(board.cards["c4"].values[0]["value"])


def test_save_load_roundtrip(board, mpg, iris, tmp_path):
    g, p = _build_complex_board(board, mpg, iris)
    board.command("sort", {"card": mpg, "keys": [[col(board, mpg, "weight"), True]]})
    path = str(tmp_path / "x.stb")
    persist.save(board, path)
    b2 = Board()
    persist.load(path, b2)
    b2.recompute()
    for cid in board.cards:
        a, b = board.cards[cid], b2.cards[cid]
        assert a.name == b.name and a.kind == b.kind
        if hasattr(a, "df"):
            pd.testing.assert_frame_equal(a.df, b.df, check_dtype=False)
    assert b2.cards[mpg].view["sort"] == [[col(board, mpg, "weight"), True]]
    # edits survive as a log
    assert [e["op"] for e in b2.cards[mpg].edits] == ["at", "loc", "rename_column"]


# ---- protocol ---------------------------------------------------------------------------------

def test_protocol_roundtrip(tmp_path):
    sent = []
    k = Kernel(sent.append)
    from conftest import SAMPLES

    def call(method, **params):
        k.handle(encode({"type": "request", "id": len(sent), "method": method, "params": params}))
        return decode(sent[-1])

    h, _ = call("import_file", path=os.path.join(SAMPLES, "iris.csv"))
    assert h["ok"], h
    card = h["result"]["card"]
    h, bufs = call("fetch_viewport", card=card, r0=0, r1=20)
    assert h["ok"] and len(bufs) == 1
    h, _ = call("command", name="edit_cell", params={"card": card, "row": 0, "col": "k1", "text": "oops"})
    assert not h["ok"] and "not a number" in h["error"]["message"]
    h, _ = call("check_formula", text="=[sepal_length] * 2", card=card)
    assert h["result"]["ok"] and h["result"]["code"] == "(df['sepal_length'] * 2)"
    h, _ = call("check_formula", text="=[nope]", card=card)
    assert not h["result"]["ok"]
    h, _ = call("run_code", code="iris.shape")
    assert "(150, 5)" in (h["result"]["stdout"] + (h["result"]["value"] or ""))
    assert h["result"]["stdout"].count("(150, 5)") + (h["result"]["value"] or "").count("(150, 5)") == 1
    h, _ = call("export_script")
    assert "iris = df" in h["result"]["text"]


def test_big_table_viewport_speed():
    import time
    n = 2_000_000
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"a": rng.normal(size=n), "b": rng.integers(0, 1000, n), "c": rng.choice(["x", "y", "z"], n)})
    b = Board()
    b.begin("x")
    c = b.add_table(df, "big", origin={"type": "source", "file": None})
    b.commit()
    b.recompute()
    b.command("sort", {"card": c.id, "keys": [[c.cols.id("a"), True]]})
    t0 = time.perf_counter()
    analysis.viewport(b, c.id, 0, 100)   # includes the sort
    t1 = time.perf_counter()
    analysis.viewport(b, c.id, 1_000_000, 1_000_100)
    t2 = time.perf_counter()
    assert t2 - t1 < 0.05, f"cached viewport took {t2 - t1:.3f}s"
    assert t1 - t0 < 3.0
    b.command("edit_cell", {"card": c.id, "row": 5, "col": c.cols.id("a"), "text": "1"})
    t3 = time.perf_counter()
    b.recompute()
    assert time.perf_counter() - t3 < 1.0


def test_view_order_survives_unrelated_edits(board, mpg):
    k_mpg, k_w = col(board, mpg, "mpg"), col(board, mpg, "weight")
    board.command("sort", {"card": mpg, "keys": [[k_w, True]]})
    c = board.cards[mpg]
    pos = board.view_positions(c)
    board.command("edit_cell", {"card": mpg, "row": int(c.df.index[pos[0]]), "col": k_mpg, "text": "1"})
    board.recompute()
    assert board.view_positions(c) is pos          # reused, not re-sorted
    # an edit to the sort column re-sorts
    board.command("edit_cell", {"card": mpg, "row": int(c.df.index[pos[0]]), "col": k_w, "text": "99999"})
    board.recompute()
    pos2 = board.view_positions(c)
    assert pos2 is not pos and c.df["weight"].iloc[pos2[-1]] == 99999


def test_arrange_is_one_undo_step(board, mpg, iris):
    board.command("arrange", {"positions": {mpg: [500, 600], iris: [10, 20]}})
    assert (board.cards[mpg].x, board.cards[iris].y) == (500, 20)
    board.undo()
    assert (board.cards[mpg].x, board.cards[mpg].y) != (500, 600)


def test_viewport_digits(board, mpg):
    import io as _io
    board.command("add_formula_column", {"card": mpg, "name": "r", "text": "=[mpg] / 3"})
    k = col(board, mpg, "r")
    for digits, want in ((3, "6"), (6, "6"), (8, "6")):
        _m, buf = analysis.viewport(board, mpg, 0, 2, [k], digits)
        t = pa.ipc.open_stream(_io.BytesIO(buf)).read_all()
        assert t.column(k).to_pylist()[0] == want   # 18 / 3 is whole
    _m, buf = analysis.viewport(board, mpg, 1, 2, [k], 3)
    assert pa.ipc.open_stream(_io.BytesIO(buf)).read_all().column(k).to_pylist()[0] == "5"
    _m, buf = analysis.viewport(board, mpg, 2, 3, [k], 3)
    assert pa.ipc.open_stream(_io.BytesIO(buf)).read_all().column(k).to_pylist()[0] == "6"
    _m, buf = analysis.viewport(board, mpg, 4, 5, [k], 8)
    assert pa.ipc.open_stream(_io.BytesIO(buf)).read_all().column(k).to_pylist()[0] == "5.6666667"


def test_plot_follows_a_new_input_table(board, mpg, iris):
    r = board.command("new_plot", {"card": mpg, "spec": {"mark": "point", "x": col(board, mpg, "weight"),
                                                         "y": [col(board, mpg, "mpg")]}})
    board.command("set_plot_input", {"card": r["card"], "input": iris})
    spec = board.cards[r["card"]].spec
    assert spec["x"] in board.cards[iris].cols.ids() and all(y in board.cards[iris].cols.ids() for y in spec["y"])
    assert len(plots.plot_data(board, r["card"])["rows"]) == 150
    # a table with the same column names keeps the choice
    d = board.command("dedupe", {"card": mpg, "subset": [col(board, mpg, "origin")]})
    board.command("set_plot_input", {"card": r["card"], "input": mpg})
    board.command("edit_plot", {"card": r["card"], "spec": {"x": col(board, mpg, "weight"), "y": [col(board, mpg, "mpg")]}})
    board.command("set_plot_input", {"card": r["card"], "input": d["card"]})
    spec = board.cards[r["card"]].spec
    assert board.cards[d["card"]].cols.name(spec["x"]) == "weight"


def test_bool_conversion_and_friendly_errors(board, mpg, tmp_path):
    k = col(board, mpg, "cylinders")
    board.command("retype_column", {"card": mpg, "col": k, "kind": "bool"})
    board.recompute()
    assert board.cards[mpg].df["cylinders"].all()
    board.command("delete_rows", {"card": mpg, "rows": [0, 1]})
    with pytest.raises(CommandError, match="no longer exist"):
        board.command("clear_cells", {"card": mpg, "rows": [0, 1], "cols": [k]})
    with pytest.raises(CommandError, match="text function"):
        board.command("add_formula_column", {"card": mpg, "name": "u", "text": "=UPPER([mpg])"})
    path = str(tmp_path / "s.py")
    script.export(board, path)
    ns = runpy.run_path(path)
    assert ns["mpg"]["cylinders"].all()


def test_formula_format_survives_meta(board, iris):
    # meta() strips the parsed formula from what it sends; the card must keep it
    board.command("add_conditional_format", {"card": iris, "rule": {"kind": "formula", "text": '=[species] = "virginica"', "color": "#ff0000"}})

    def highlighted():
        board.cards[iris].fmt_cache = {}
        _, buf = analysis.viewport(board, iris, 100, 150)
        t = pa.ipc.open_stream(io.BytesIO(buf)).read_all()
        return [n for n in t.column_names if n.startswith("__bg_")]

    assert highlighted()
    m = next(c for c in board.meta()["cards"] if c["id"] == iris)
    assert "ast" not in m["view"]["formats"][0]
    assert highlighted()
