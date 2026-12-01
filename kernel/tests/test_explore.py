"""Exploration (SPEC 17.4): bins in group-by and pivot, drill-down, linked filters.

Uses samples/mpg.csv and samples/titanic.csv."""

import os
import runpy

import pandas as pd
import pytest

from spreadtables_kernel import fileio, script
from spreadtables_kernel.board import Board, CommandError

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "samples")


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def imp(b: Board, name: str) -> str:
    path = os.path.join(SAMPLES, name)
    df, changes, code = fileio.read(path)
    b.begin("import_file")
    c = b.add_table(df, os.path.splitext(name)[0], origin={"type": "source", "file": path, "read_code": code},
                    changes=changes)
    b.commit()
    b.recompute()
    return c.id


def col(b, t, name):
    return b.cards[t].cols.id(name)


@pytest.fixture
def titanic():
    b = Board()
    return b, imp(b, "titanic.csv")


def test_bins_in_group_by_with_width_count_and_export(titanic, tmp_path):
    b, t = titanic
    age, fare, surv = col(b, t, "age"), col(b, t, "fare"), col(b, t, "survived")
    g = cmd(b, "group_by", card=t, keys=[age], aggs=[{"col": surv, "fn": "mean"}, {"col": surv, "fn": "size"}],
            bins={age: {"width": 10}})["card"]
    df = b.cards[g].df
    assert df.columns.tolist()[:2] == ["age from", "age to"]
    first = df.iloc[0]
    assert (first["age from"], first["age to"]) == (0.0, 10.0)
    src = b.cards[t].df["age"]
    assert first["rows"] == int(((src >= 0) & (src < 10)).sum())
    assert df["age from"].isna().sum() == 1              # passengers with no age: a group of their own
    h = cmd(b, "group_by", card=t, keys=[fare], aggs=[{"col": surv, "fn": "size"}], bins={fare: {"count": 5}})["card"]
    starts = b.cards[h].df["fare from"].dropna()
    assert (starts % 100 == 0).all() and len(starts) <= 7   # round widths (100 here)
    path = str(tmp_path / "b.py")
    script.export(b, path)
    ns = runpy.run_path(path)
    pyn = b.pynames()
    pd.testing.assert_frame_equal(ns[pyn[g]].reset_index(drop=True), df.reset_index(drop=True), check_dtype=False)


def test_bins_by_period_and_wrong_types():
    b = Board()
    t = cmd(b, "new_table", rows=4, columns=[{"name": "day", "kind": "date"}, {"name": "x", "kind": "float"}],
            data={"day": ["2026-01-05", "2026-01-30", "2026-02-02", "2026-04-01"], "x": [1, 2, 3, 4]})["card"]
    g = cmd(b, "group_by", card=t, keys=[col(b, t, "day")], aggs=[{"col": col(b, t, "x"), "fn": "sum"}],
            bins={col(b, t, "day"): {"period": "month"}})["card"]
    df = b.cards[g].df
    assert df["day (month)"].dt.strftime("%Y-%m").tolist() == ["2026-01", "2026-02", "2026-04"]
    assert df["x sum"].tolist() == [3, 3, 4]
    with pytest.raises(CommandError, match="not a date"):
        cmd(b, "group_by", card=t, keys=[col(b, t, "x")], aggs=[], bins={col(b, t, "x"): {"period": "month"}})
    with pytest.raises(CommandError, match="not a number"):
        cmd(b, "group_by", card=t, keys=[col(b, t, "day")], aggs=[], bins={col(b, t, "day"): {"width": 3}})


def test_drill_down_from_group_by_and_pivot(titanic):
    b, t = titanic
    cls, sex, age, surv = (col(b, t, n) for n in ("class", "sex", "age", "survived"))
    g = cmd(b, "group_by", card=t, keys=[cls, sex], aggs=[{"col": surv, "fn": "size"}])["card"]
    gdf = b.cards[g].df
    row = gdf.index[(gdf["class"] == "First") & (gdf["sex"] == "female")][0]
    out = cmd(b, "drill", card=g, row=int(row))
    assert out["card"] == t and out["rows"] == int(gdf.loc[row, "rows"]) == 94
    # a binned key: the bin's range, its upper end left out
    a = cmd(b, "group_by", card=t, keys=[age], aggs=[{"col": surv, "fn": "size"}], bins={age: {"width": 10}})["card"]
    adf = b.cards[a].df
    row = adf.index[adf["age from"] == 20][0]
    assert cmd(b, "drill", card=a, row=int(row))["rows"] == int(adf.loc[row, "rows"])
    assert b.cards[t].view["filters"][age] == {"kind": "range", "min": 20.0, "max": 30.0, "below": True}
    # a pivot cell: its row key and its column
    cmd(b, "clear_filter", card=t)
    p = cmd(b, "pivot", card=t, index=[cls], columns=[sex], values=[surv], agg="count")["card"]
    pdf = b.cards[p].df
    row = pdf.index[pdf["class"] == "Third"][0]
    out = cmd(b, "drill", card=p, row=int(row), col=b.cards[p].cols.id("male"))
    assert out["rows"] == int(pdf.loc[row, "male"]) == 347
    with pytest.raises(CommandError, match="Only rows"):
        cmd(b, "drill", card=t, row=0)


def test_linked_filter_from_a_plot(titanic):
    b, t = titanic
    age, fare = col(b, t, "age"), col(b, t, "fare")
    v = cmd(b, "dedupe", card=t, subset=[])["card"]                 # a derived table with the same columns
    p = cmd(b, "new_plot", card=t, spec={"mark": "point", "x": age, "y": [fare]})["card"]
    cmd(b, "linked_filter", plot=p, select={age: {"range": [40, 20]}, fare: {"range": [0, 50]}})
    src, der = b.cards[t], b.cards[v]
    assert src.view["linked"] == {"plot": p, "name": b.cards[p].name, "cols": [age, fare]}
    n = b.view_count(src)
    df = src.df
    assert n == int(((df["age"] >= 20) & (df["age"] <= 40) & (df["fare"] >= 0) & (df["fare"] <= 50)).sum())
    assert der.view["linked"]["plot"] == p and b.view_count(der) < len(der.df)
    assert len(b.cards[p].spec) and src.df.shape[0] == 891       # data and plot unchanged
    cmd(b, "linked_filter", plot=p, select=None)
    assert "linked" not in src.view and src.view["filters"] == {} and der.view["filters"] == {}
