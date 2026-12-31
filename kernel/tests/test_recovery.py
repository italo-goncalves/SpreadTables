"""Recovery copies of unsaved boards: written while working, offered after a crash."""

import os
import threading
import time

import pytest

from spreadtables_kernel import recovery
from spreadtables_kernel.server import Kernel, decode, encode


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "SOON", 0.0)
    monkeypatch.setattr(recovery, "EVERY", 0.0)
    monkeypatch.setattr(recovery, "COST", 0)
    return str(tmp_path / "recovery")


def start(folder):
    return Kernel(lambda frame: None, folder)


def do(k, method, **params):
    """One request, as the loop handles it, and the copies that are then due."""
    got = []
    k.handle((got.append, encode({"id": 1, "method": method, "params": params})))
    k.recovery.tidy(k.boards)
    if k.recovery.wait() is not None:
        k._write_copies()
    header = decode(got[0])[0]
    assert header["ok"], header
    return header["result"]


def names(k):
    return [[c.name for c in b.cards.values()] for b in k.boards.values()]


def copies(folder):
    return [f for f in os.listdir(folder) if f.endswith(".stb")]


def test_unsaved_boards_come_back_after_a_crash(folder, tmp_path):
    k = start(folder)
    do(k, "command", name="new_table", params={"name": "first"})
    file = str(tmp_path / "mine.stb")
    do(k, "save_board", path=file)
    assert copies(folder) == []                                     # saved: nothing to recover
    do(k, "command", name="new_table", params={"name": "second"})
    do(k, "new_board")
    do(k, "command", name="new_calc_card", params={"name": "untitled"})
    assert len(copies(folder)) == 2

    k = start(folder)                                               # the first kernel never ended properly
    found = {f["name"]: f for f in do(k, "recovered_boards")}
    assert found["mine.stb"]["cards"] == 2 and not found["mine.stb"]["newer"]
    assert found["Untitled board"]["path"] is None
    assert do(k, "restore_boards") == {"boards": 2, "failed": []}
    assert sorted(names(k)) == [["first", "second"], ["untitled"]]
    assert all(b.modified for b in k.boards.values())
    assert {os.path.basename(b.path or "") for b in k.boards.values()} == {"mine.stb", ""}
    assert do(k, "recovered_boards") == []
    assert len(copies(folder)) == 2                                 # kept until each is saved or closed
    for bid, b in list(k.boards.items()):
        do(k, "switch_board", board=bid)
        do(k, "save_board", path=b.path or str(tmp_path / "other.stb"))
    assert copies(folder) == []


def test_closing_a_tab_or_the_window_leaves_nothing_to_offer(folder):
    k = start(folder)
    do(k, "command", name="new_table", params={})
    do(k, "close_board", board=k.active)
    assert copies(folder) == []
    do(k, "command", name="new_table", params={})
    assert len(copies(folder)) == 1
    do(k, "closing")
    do(k, "command", name="new_table", params={})
    assert copies(folder) == []


def test_a_restored_board_does_not_write_over_a_newer_file(folder, tmp_path):
    k = start(folder)
    file = str(tmp_path / "mine.stb")
    do(k, "command", name="new_table", params={"name": "a"})
    do(k, "save_board", path=file)
    do(k, "command", name="new_table", params={"name": "b"})
    later = time.time() + 60
    os.utime(file, (later, later))                                  # saved elsewhere since
    k = start(folder)
    assert do(k, "recovered_boards")[0]["newer"]
    do(k, "restore_boards")
    assert k.board.path is None and names(k) == [["a", "b"]]


def test_a_damaged_copy_is_kept_and_the_others_open(folder):
    k = start(folder)
    do(k, "command", name="new_table", params={"name": "good"})
    for f in ("0.stb", "1.stb.tmp"):
        with open(os.path.join(folder, f), "w") as h:
            h.write("not a board")
    k = start(folder)
    assert len(do(k, "recovered_boards")) == 2
    r = do(k, "restore_boards")
    assert r["boards"] == 1 and len(r["failed"]) == 1 and ["good"] in names(k)
    assert sorted(os.listdir(folder))[0] == "0.stb" and len(os.listdir(folder)) == 2   # the cut-short one is gone
    do(k, "discard_recovered")
    assert len(copies(folder)) == 1                                 # not the copy of the board now open


def test_the_loop_writes_when_idle_and_when_the_app_goes_away(folder, monkeypatch):
    def running(wait_for_copy):
        k = start(folder)
        t = threading.Thread(target=k.run)
        t.start()
        k.inbox.put(encode({"id": 1, "method": "command", "params": {"name": "new_table", "params": {}}}))
        if wait_for_copy:
            end = time.time() + 10
            while not copies(folder) and time.time() < end:
                time.sleep(0.02)
            assert len(copies(folder)) == 1
        k.inbox.put(None)
        t.join(10)
        assert not t.is_alive()

    running(True)
    monkeypatch.setattr(recovery, "SOON", 3600.0)                   # no copy was due yet
    running(False)
    assert len(copies(folder)) == 2


def test_a_folder_that_cannot_be_written_is_said_once(folder, tmp_path):
    (tmp_path / "file").write_text("")
    sent = []
    k = Kernel(sent.append, str(tmp_path / "file" / "recovery"))
    do(k, "command", name="new_table", params={})
    do(k, "command", name="new_table", params={})
    assert [decode(f)[0]["event"] for f in sent].count("error") == 1


def test_no_folder_keeps_no_copies():
    k = start(None)
    do(k, "command", name="new_table", params={})
    assert k.recovery.wait() is None and do(k, "recovered_boards") == []


def test_a_cut_short_copy_still_in_use_hides_nothing(folder, monkeypatch):
    k = start(folder)
    do(k, "command", name="new_table", params={})
    with open(os.path.join(folder, "0.stb.tmp"), "w"):
        pass

    def held(path):
        raise PermissionError("in use")
    monkeypatch.setattr(recovery.os, "remove", held)
    k = start(folder)
    assert len(do(k, "recovered_boards")) == 1 and k.recovery.error is None


def test_a_copy_that_fails_is_tried_again(folder, monkeypatch):
    k = start(folder)
    write = recovery.persist.write

    def held(*a, **kw):
        raise PermissionError("in use")
    monkeypatch.setattr(recovery.persist, "write", held)
    do(k, "command", name="new_table", params={})
    assert copies(folder) == [] and k.recovery.wait() is not None
    monkeypatch.setattr(recovery.persist, "write", write)
    k._write_copies()
    assert len(copies(folder)) == 1 and k.recovery.wait() is None


def test_the_app_dying_during_a_command_keeps_the_last_changes(folder, monkeypatch):
    monkeypatch.setattr(recovery, "SOON", 3600.0)

    def send(frame):
        if decode(frame)[0]["type"] == "response":
            raise BrokenPipeError("the app is gone")
    k = Kernel(send, folder)
    k.inbox.put(encode({"id": 1, "method": "command", "params": {"name": "new_table", "params": {}}}))
    with pytest.raises(BrokenPipeError):
        k.run()
    assert len(copies(folder)) == 1
