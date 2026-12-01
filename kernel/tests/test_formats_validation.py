"""Number formats (a view setting) and validation rules (SPEC 17.1)."""

import pytest

from spreadtables_kernel import analysis as A
from spreadtables_kernel import script
from spreadtables_kernel.board import Board, CommandError


def cmd(b: Board, _command: str, **params):
    out = b.command(_command, params)
    b.recompute()
    return out


@pytest.fixture
def prices():
    b = Board()
    t = cmd(b, "new_table", name="prices", rows=3,
            columns=[{"name": "item", "kind": "text"}, {"name": "price", "kind": "float"},
                     {"name": "share", "kind": "float"}, {"name": "n", "kind": "int"}],
            data={"item": ["a", "b", "c"], "price": [1234.5, 0.125, None], "share": [0.25, 0.5, 0.125],
                  "n": [1500000, 2, 3]})["card"]
    return b, t


def col(b, t, name):
    return b.cards[t].cols.id(name)


def shown(b, t, name):
    header, _ = A.viewport(b, t, 0, 10)
    import pyarrow as pa
    tbl = pa.ipc.open_stream(_).read_all()
    return tbl.column(col(b, t, name)).to_pylist()


def test_format_number_options():
    f = A.format_number
    assert f(1234.5, {"decimals": 2, "thousands": True}) == "1,234.50"
    assert f(0.256, {"percent": True, "decimals": 1}) == "25.6%"
    assert f(123456.0, {"sci": True, "decimals": 2}) == "1.23e+05"
    assert f(3.5, {"unit": "kg"}) == "3.5 kg"
    assert f(1234.25, {"thousands": True}) == "1,234.25"
    assert f(2.675, {"decimals": 2}) == "2.68"
    assert f(-1234.0, {"thousands": True}) == "-1,234"
    assert f(float("inf"), {"unit": "m"}) == "∞ m"


def test_number_formats_change_only_the_display(prices, tmp_path):
    b, t = prices
    before = b.cards[t].df.copy()
    cmd(b, "set_number_format", card=t, cols=[col(b, t, "price")], fmt={"decimals": 2, "thousands": True})
    cmd(b, "set_number_format", card=t, cols=[col(b, t, "share")], fmt={"percent": True})
    cmd(b, "set_number_format", card=t, cols=[col(b, t, "n")], fmt={"thousands": True, "unit": "t"})
    assert shown(b, t, "price") == ["1,234.50", "0.13", None]
    assert shown(b, t, "share") == ["25%", "50%", "12.5%"]
    assert shown(b, t, "n") == ["1,500,000 t", "2 t", "3 t"]
    assert b.cards[t].df.equals(before)
    assert "1,234" not in script.export(b)[0]
    # Find matches the text as shown
    hits = A.find(b, t, "1,234")
    assert hits["found"] == 1
    b.undo()
    b.recompute()
    assert shown(b, t, "n") == ["1500000", "2", "3"]
    cmd(b, "set_number_format", card=t, cols=[col(b, t, "share")], fmt=None)
    assert shown(b, t, "share") == ["0.25", "0.5", "0.125"]


def test_validation_rules_check_typing_pasting_and_fill(prices):
    b, t = prices
    item, price, n = col(b, t, "item"), col(b, t, "price"), col(b, t, "n")
    cmd(b, "set_validation", card=t, cols=[item], rule={"values": ["a", "b", "c", "d"], "required": True})
    cmd(b, "set_validation", card=t, cols=[price], rule={"min": "0", "max": "5000"})
    cmd(b, "edit_cell", card=t, row=0, col=item, text="D")       # case does not matter
    with pytest.raises(CommandError, match="not an allowed value of \\[item\\]: a, b, c, d"):
        cmd(b, "edit_cell", card=t, row=0, col=item, text="z")
    with pytest.raises(CommandError, match="required"):
        cmd(b, "edit_cell", card=t, row=0, col=item, text="")
    with pytest.raises(CommandError, match="outside the allowed range of \\[price\\] \\(from 0.0 to 5000.0\\)"):
        cmd(b, "paste_block", card=t, rows=[0, 1], cols=[price], values=[["10"], ["-1"]])
    assert b.cards[t].df["price"].tolist()[:2] == [1234.5, 0.125]   # nothing of the block was written
    cmd(b, "edit_cell", card=t, row=1, col=price, text="")           # not required: may be empty
    cmd(b, "set_validation", card=t, cols=[n], rule={"max": "10"})
    with pytest.raises(CommandError, match="outside"):
        cmd(b, "fill_down", card=t, rows=[0, 1, 2], cols=[n])
    with pytest.raises(CommandError, match="reversed"):
        cmd(b, "set_validation", card=t, cols=[price], rule={"min": "5", "max": "1"})
    with pytest.raises(CommandError, match="range"):
        cmd(b, "set_validation", card=t, cols=[item], rule={"min": "1"})
    meta = next(c for c in b.meta()["cards"] if c["id"] == t)
    assert next(c for c in meta["columns"] if c["id"] == item)["rule"] == {"values": ["a", "b", "c", "d"],
                                                                           "required": True}
    cmd(b, "set_validation", card=t, cols=[item], rule=None)
    cmd(b, "edit_cell", card=t, row=0, col=item, text="z")


def test_rules_and_formats_are_saved(prices, tmp_path):
    from spreadtables_kernel import persist
    b, t = prices
    cmd(b, "set_validation", card=t, cols=[col(b, t, "item")], rule={"values": ["a", "b", "c"]})
    cmd(b, "set_number_format", card=t, cols=[col(b, t, "price")], fmt={"decimals": 1})
    path = str(tmp_path / "x.stb")
    persist.save(b, path)
    b2 = Board()
    persist.load(path, b2)
    b2.recompute()
    assert b2.cards[t].rules == b.cards[t].rules
    assert b2.cards[t].view["numfmt"] == {col(b, t, "price"): {"decimals": 1}}
