"""Stop requests: they reach the kernel while it is busy, end only what is running, and leave the board unchanged."""

import pandas as pd

from spreadtables_kernel import server
from spreadtables_kernel.server import Kernel, decode, encode


def request(k: Kernel, replies: list, method: str, **params) -> dict:
    k.handle(encode({"type": "request", "id": len(replies) + 1, "method": method, "params": params}))
    header, _ = decode(replies[-1])
    return header


def test_stop_while_reading_a_file_adds_no_table(monkeypatch):
    replies: list = []
    k = Kernel(replies.append)

    def slow_read(path, options=None):
        # the stop arrives (on the reader thread) while the file is being read
        k.peek(encode({"type": "request", "id": 99, "method": "stop", "params": {}}))
        return pd.DataFrame({"a": [1, 2]}), [], []

    monkeypatch.setattr(server.fileio, "read", slow_read)
    out = request(k, replies, "import_file", path="big.csv")
    assert out["ok"] is False and out["error"]["kind"] == "Stopped"
    assert "no table was added" in out["error"]["message"]
    assert not k.board.cards and not k.board.modified


def test_a_stop_left_over_does_not_stop_the_next_request(monkeypatch):
    replies: list = []
    k = Kernel(replies.append)
    monkeypatch.setattr(server.fileio, "read", lambda path, options=None: (pd.DataFrame({"a": [1]}), [], []))
    # a stop pressed when nothing was running
    k.peek(encode({"type": "request", "id": 1, "method": "stop", "params": {}}))
    assert request(k, replies, "stop")["ok"] is True
    out = request(k, replies, "import_file", path="small.csv")
    assert out["ok"] is True and len(k.board.cards) == 1
