"""Renaming a source column keeps what refers to the matching columns of derived tables."""

import os

import pandas as pd
import pytest

from conftest import SAMPLES, col
from spreadtables_kernel import helpers, persist, plots
from spreadtables_kernel.board import Board, CommandError


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def names(b, card):
    return b.cards[card].cols.names()


def ids(b, card):
    return dict((n, i) for i, n in b.cards[card].cols.pairs)


def test_a_plot_of_a_pivot_survives_renaming_the_key_and_its_undo():
    b = Board()
    persist.load(os.path.join(SAMPLES, "demo.stb"), b)
    b.recompute()
    mpg = next(c.id for c in b.cards.values() if c.name == "mpg")
    plot = next(c.id for c in b.cards.values() if c.name == "mpg trend")
    before = plots.plot_data(b, plot)
    cmd(b, "rename_column", card=mpg, col=col(b, mpg, "model_year"), name="model year")
    after = plots.plot_data(b, plot)
    assert after["fields"]["x"]["title"] == "model year"
    assert after["rows"] == before["rows"]
    b.undo()
    b.recompute()
    assert plots.plot_data(b, plot)["fields"]["x"]["title"] == "model_year"


def test_names_built_from_the_renamed_column_keep_their_ids(board, mpg):
    b, c = board, lambda n: col(board, mpg, n)
    group = cmd(b, "group_by", card=mpg, keys=[c("weight")], aggs=[{"col": c("mpg"), "fn": "mean"}],
                bins={c("weight"): {"width": 1000}})["card"]
    pivot = cmd(b, "pivot", card=mpg, index=[c("cylinders")], columns=[c("origin")], values=[c("mpg"), c("weight")],
                agg="mean")["card"]
    old_g, old_p = ids(b, group), ids(b, pivot)
    cmd(b, "rename_column", card=mpg, col=c("weight"), name="a mass")   # sorts before mpg: the order changes
    cmd(b, "rename_column", card=mpg, col=c("mpg"), name="fuel")
    ren = lambda n: n.replace("weight", "a mass").replace("mpg", "fuel")
    assert ids(b, group) == {ren(n): i for n, i in old_g.items()}
    assert ids(b, pivot) == {ren(n): i for n, i in old_p.items()}


def test_filters_sorts_and_further_tables_follow_a_rename(board, iris):
    b = board
    view = cmd(b, "dedupe", card=iris, subset=[])["card"]
    second = cmd(b, "group_by", card=view, keys=[col(b, view, "species")], aggs=[])["card"]
    sp = col(b, view, "species")
    cmd(b, "filter", card=view, col=sp, spec={"kind": "values", "values": ["setosa"]})
    shown, key = b.view_count(b.cards[view]), col(b, second, "species")
    cmd(b, "rename_column", card=iris, col=col(b, iris, "species"), name="kind")
    assert col(b, view, "kind") == sp and b.view_count(b.cards[view]) == shown
    assert col(b, second, "kind") == key and b.cards[second].error is None


def test_two_columns_that_swap_names_while_a_table_is_frozen_keep_their_ids(board, iris):
    b = board
    view = cmd(b, "dedupe", card=iris, subset=[])["card"]
    was = ids(b, view)
    a, c = col(b, iris, "sepal_length"), col(b, iris, "sepal_width")
    cmd(b, "freeze", card=view)
    for x, n in ((a, "tmp"), (c, "sepal_length"), (a, "sepal_width")):
        cmd(b, "rename_column", card=iris, col=x, name=n)
    cmd(b, "unfreeze", card=view)
    now = ids(b, view)
    assert now["sepal_width"] == was["sepal_length"] and now["sepal_length"] == was["sepal_width"]


def test_a_pivot_with_one_column_in_rows_and_columns_says_so(board, iris):
    sp = col(board, iris, "species")
    with pytest.raises(CommandError, match="both the rows and the columns"):
        board.command("pivot", {"card": iris, "index": [sp], "columns": [sp],
                                "values": [col(board, iris, "sepal_length")]})


@pytest.mark.parametrize("extra", [[], ["v", "z"]])       # pandas alone fails with more columns than the pivot uses
@pytest.mark.parametrize("values, bins, want", [
    (["g"], None, {"g": ["a", "b"], "1": [2, 1], "2": [1, 0]}),
    (["w"], None, {"g": ["a", "b"], "1": [2, 1], "2": [1, 0]}),
    (["g", "w"], None, {"g": ["a", "b"], "g · 1": [2, 1], "g · 2": [1, 0], "w · 1": [2, 1], "w · 2": [1, 0]}),
    (["w"], {"width": 10}, {"g": ["a", "b"], "0": [3, 1]}),
])
def test_a_pivot_can_count_its_own_keys(tmp_path, extra, values, bins, want):
    df = pd.DataFrame({"g": list("aaab"), "w": [1, 1, 2, 1], "v": 1.0, "z": 1.0})[["g", "w", *extra]]
    b = Board()
    b.begin("x")
    t = b.add_table(df, "t", origin={"type": "source"}).id
    b.commit()
    b.recompute()
    ids_ = {n: i for i, n in b.cards[t].cols.pairs}
    p = cmd(b, "pivot", card=t, index=[ids_["g"]], columns=[ids_["w"]], values=[ids_[v] for v in values],
            agg="count", fill=0, bins={ids_["w"]: bins} if bins else None)["card"]
    assert b.cards[p].df.to_dict("list") == want
    # the exported lines give the same table
    ns = {"src0": df, **{h: helpers.HELPERS[h] for h in b.cards[p].helpers_used}}
    exec("\n".join(b.cards[p].recipe_code).replace("{in0}", "src0"), ns)
    assert ns["out"].to_dict("list") == want


def test_a_join_keeps_ids_when_a_rename_ends_or_starts_a_name_clash(board, iris):
    b, sp = board, col(board, iris, "species")
    right = cmd(b, "group_by", card=iris, keys=[sp], aggs=[{"col": col(b, iris, "sepal_width"), "name": "sepal_length"}])["card"]
    join = cmd(b, "join", left=iris, right=right, on=[[sp, col(b, right, "species")]])["card"]
    was = ids(b, join)
    cmd(b, "rename_column", card=iris, col=col(b, iris, "sepal_length"), name="length")
    now = ids(b, join)
    assert now["length"] == was["sepal_length_left"] and now["sepal_length"] == was["sepal_length_right"]
    b.undo()
    b.recompute()
    assert ids(b, join) == was
