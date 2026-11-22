"""Several open boards (tabs) in one kernel."""

import os
import shutil

from spreadtables_kernel.server import Kernel

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEMO = os.path.join(ROOT, "samples", "demo.stb")


def k_():
    return Kernel(lambda frame: None)


def test_open_reuses_blank_tab_then_adds_tabs(tmp_path):
    k = k_()
    first = k.active
    r, _, _ = k.m_open_board(DEMO)
    assert r["board"] == first                      # the empty untitled tab is reused
    other = tmp_path / "copy.stb"
    shutil.copy(DEMO, other)
    r2, _, _ = k.m_open_board(str(other))
    assert r2["board"] != first and k.active == r2["board"]
    meta = k.board_meta()
    assert [t["name"] for t in meta["tabs"]] == ["demo.stb", "copy.stb"]
    assert meta["board_id"] == r2["board"]
    # opening a board that is already open switches to its tab
    r3, _, _ = k.m_open_board(DEMO)
    assert r3["already_open"] and k.active == first and len(k.boards) == 2


def test_boards_are_independent_and_close():
    k = k_()
    a = k.active
    k.m_command("new_table", {"name": "only in a"})
    b = k.m_new_board()[0]["board"]
    assert k.active == b and not k.board.cards
    k.m_command("new_calc_card", {"name": "only in b"})
    k.m_switch_board(a)
    assert [c.name for c in k.board.cards.values()] == ["only in a"]
    assert k.board.undo() == "new_table"            # undo history is per board
    k.m_close_board(a)
    assert k.active == b and list(k.boards) == [b]
    k.m_close_board(b)                              # the last tab becomes an empty board
    assert len(k.boards) == 1 and not k.board.cards


def test_failed_open_leaves_tabs_unchanged(tmp_path):
    k = k_()
    k.m_command("new_table", {})
    bad = tmp_path / "bad.stb"
    bad.write_text("not a zip")
    try:
        k.m_open_board(str(bad))
    except Exception:
        pass
    assert len(k.boards) == 1 and k.board.cards
