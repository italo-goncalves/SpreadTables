"""Number tiles and text cards (SPEC 17.5)."""

from spreadtables_kernel import persist, script
from spreadtables_kernel.board import Board


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def test_tiles_follow_their_value_and_go_with_their_calc_card(tmp_path):
    b = Board()
    t = cmd(b, "new_table", rows=3, columns=[{"name": "x", "kind": "float"}], data={"x": [1, 2, 3]})["card"]
    calc = cmd(b, "new_calc_card", name="kpis")["card"]
    v = cmd(b, "add_calc_value", card=calc, name="total", text="=SUM(table[x])")["value"]
    tile = cmd(b, "pin_value", card=calc, value=v)["card"]
    cmd(b, "set_tile_format", card=tile, fmt={"decimals": 1, "unit": "t", "bogus": 1})
    meta = {c["id"]: c for c in b.meta()["cards"]}
    assert meta[tile]["kind"] == "tile" and meta[tile]["calc"] == calc and meta[tile]["value"] == v
    assert meta[tile]["fmt"] == {"decimals": 1, "unit": "t"}
    assert {"from": calc, "to": tile, "label": "tile", "kind": "plot"} in b.meta()["edges"]
    note = cmd(b, "new_text_card", text="# Totals\nThe sum of **x**.")["card"]
    cmd(b, "edit_text", card=note, text="# Totals\nThe sum of **x**, checked.")
    path = str(tmp_path / "x.stb")
    persist.save(b, path)
    b2 = Board()
    persist.load(path, b2)
    assert b2.cards[tile].value == v and b2.cards[note].text.endswith("checked.")
    assert "# The sum of **x**, checked." in script.export(b)[0]
    cmd(b, "delete_card", card=calc)
    assert tile not in b.cards
    b.undo()
    assert tile in b.cards and calc in b.cards
