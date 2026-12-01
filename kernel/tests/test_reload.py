"""Reload a source table from its file (SPEC 17.2)."""

import os

import pytest

from spreadtables_kernel import fileio, persist
from spreadtables_kernel.board import Board, CommandError


def write(path, rows):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("site,depth,grade\n")
        for r in rows:
            fh.write(",".join(str(x) for x in r) + "\n")


def imp(b: Board, path: str) -> str:
    df, changes, code = fileio.read(path)
    b.begin("import_file")
    c = b.add_table(df, "holes", origin={"type": "source", "file": path, "options": {}, "read_code": code},
                    changes=changes)
    b.commit()
    b.recompute()
    return c.id


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


@pytest.fixture
def holes(tmp_path):
    path = str(tmp_path / "holes.csv")
    write(path, [("A", 10, 1.5), ("B", 20, 2.5), ("C", 30, 0.5)])
    b = Board()
    t = imp(b, path)
    return b, t, path


def test_reload_keeps_fitting_edits_and_lists_the_rest(holes):
    b, t, path = holes
    c = b.cards[t]
    grade, depth = c.cols.id("grade"), c.cols.id("depth")
    cmd(b, "edit_cell", card=t, row=0, col=grade, text="9.9")      # still fits after reload
    cmd(b, "edit_cell", card=t, row=1, col=depth, text="21")       # the file changes this cell: dropped
    cmd(b, "insert_rows", card=t, pos=3, count=1)                   # a hand-made row, label 3
    cmd(b, "edit_cell", card=t, row=3, col=grade, text="7")
    cmd(b, "rename_column", card=t, col=grade, name="Au g/t")
    g = cmd(b, "group_by", card=t, keys=[c.cols.id("site")], aggs=[{"col": depth, "agg": "sum"}])["card"]
    cmd(b, "add_formula_column", card=t, name="double", text="=[depth] * 2")

    write(path, [("A", 10, 1.5), ("B", 25, 2.5), ("C", 30, 0.5), ("D", 40, 3.0), ("E", 50, 4.0)])
    out = cmd(b, "reload", card=t)
    assert out["rows"] == 5 and out["kept"] == 4
    assert len(out["dropped"]) == 1 and "depth" in out["dropped"][0]
    df = b.cards[t].df
    assert df.columns.tolist() == ["site", "depth", "Au g/t", "double"]
    assert [df.loc[r, "site"] for r in (0, 1, 2, 4, 5)] == ["A", "B", "C", "D", "E"]
    assert df.loc[0, "Au g/t"] == 9.9 and df.loc[1, "depth"] == 25
    assert df.loc[3, "Au g/t"] == 7                         # the hand-made row kept its label and value
    assert sorted(df.index) == [0, 1, 2, 3, 4, 5]
    assert df["double"].tolist() == [v * 2 for v in df["depth"].tolist()]
    assert len(b.cards[g].df) == 6                          # recomputed: A–E and the hand-made row's empty site
    b.undo()
    b.recompute()
    assert len(b.cards[t].df) == 4 and b.cards[t].df.loc[1, "depth"] == 21


def test_reload_finds_a_file_next_to_the_board_and_reports_a_missing_one(tmp_path):
    write(str(tmp_path / "holes.csv"), [("A", 10, 1.5)])
    b = Board()
    t = imp(b, str(tmp_path / "holes.csv"))
    b.cards[t].origin["file"] = "holes.csv"              # as in the sample boards
    persist.save(b, str(tmp_path / "board.stb"))
    write(str(tmp_path / "holes.csv"), [("A", 10, 1.5), ("B", 5, 1.0)])
    assert cmd(b, "reload", card=t)["rows"] == 2
    os.remove(tmp_path / "holes.csv")
    with pytest.raises(CommandError, match="no longer there"):
        cmd(b, "reload", card=t)
    blank = cmd(b, "new_table", rows=1)["card"]
    with pytest.raises(CommandError, match="not imported from a file"):
        cmd(b, "reload", card=blank)
