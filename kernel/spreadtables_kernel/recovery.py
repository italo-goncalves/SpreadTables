"""Recovery copies: boards with unsaved changes are written to a folder of the app's own every
so often, and offered again after a start that finds some (a crash, a power cut, a forced
shutdown). A copy goes away when its board is saved or closed."""

from __future__ import annotations

import os
import sys
import time
import uuid
import zipfile

from . import persist
from .board import Board

EVERY = 20.0    # seconds between copies
COST = 20       # ... or this many times what the last ones took, if longer: at most 5% of the time
SOON = 2.0      # the first change waits this long, so a burst of them makes one copy


class Recovery:
    """`folder`: where the copies go; None keeps none."""

    def __init__(self, folder: str | None):
        self.folder = folder
        self.found: list[str] = []          # left by an earlier run, not restored yet
        self.copies: dict[str, str] = {}    # board id -> its copy
        self.stale: set[str] = set()        # boards changed since their copy
        self.due = 0.0
        self.next = 0.0                     # the earliest time for the next copies
        self.error: str | None = None
        if not folder:
            return
        try:
            os.makedirs(folder, exist_ok=True)
            for f in sorted(os.listdir(folder)):
                p = os.path.join(folder, f)
                if f.endswith(".stb.tmp"):      # a copy cut short, or one the last run still writes
                    self._remove(p)
                elif f.endswith(".stb"):
                    self.found.append(p)
        except OSError as e:
            self._failed(e)

    def _failed(self, e: Exception) -> None:
        print(f"spreadtables kernel: recovery copies: {e}", file=sys.stderr, flush=True)
        self.error = str(e)

    # ---- writing -----------------------------------------------------------------------
    def touch(self, bid: str) -> None:
        """Board `bid` changed."""
        if self.folder:
            if not self.stale:
                self.due = max(time.monotonic() + SOON, self.next)
            self.stale.add(bid)

    def wait(self) -> float | None:
        """Seconds until copies are due; None: nothing to copy."""
        return max(0.0, self.due - time.monotonic()) if self.stale else None

    def tidy(self, boards: dict[str, Board]) -> None:
        """Remove the copies of boards that were saved or closed."""
        for bid in [b for b in self.copies if b not in boards or not boards[b].modified]:
            self._remove(self.copies.pop(bid))
        self.stale = {b for b in self.stale if b in boards and boards[b].modified}

    def write(self, boards: dict[str, Board]) -> None:
        t0 = time.monotonic()
        self.tidy(boards)
        failed = set()
        for bid in self.stale:
            path = self.copies.get(bid) or os.path.join(self.folder, f"{uuid.uuid4().hex}.stb")
            try:
                persist.write(boards[bid], path, recovery={"path": boards[bid].path})
                self.copies[bid] = path
            except Exception as e:  # noqa: BLE001 - a copy that fails must not stop the work
                self._failed(e)
                failed.add(bid)
        self.stale = failed     # tried again next time: a file may be in use for a moment
        now = time.monotonic()
        self.due = self.next = now + max(EVERY, COST * (now - t0))

    def close(self) -> None:
        """The person chose to close without saving: this run's copies go, and no more are made."""
        for p in self.copies.values():
            self._remove(p)
        self.copies.clear()
        self.stale.clear()
        self.folder = None

    @staticmethod
    def _remove(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            pass

    # ---- restoring ---------------------------------------------------------------------
    @staticmethod
    def _origin(copy: str) -> tuple[str | None, bool, int]:
        """(the board's own file, whether that file was saved after the copy, number of cards)"""
        with zipfile.ZipFile(copy) as z:
            doc = persist.read_doc(z)
        path = (doc.get("recovery") or {}).get("path")
        newer = bool(path) and os.path.exists(path) and os.path.getmtime(path) > os.path.getmtime(copy)
        return path, newer, len(doc["cards"])

    def listing(self) -> list[dict]:
        out = []
        for p in self.found:
            item = {"name": "Untitled board", "path": None, "newer": False, "cards": None, "time": None}
            try:
                item["time"] = os.path.getmtime(p) * 1000
                path, item["newer"], item["cards"] = self._origin(p)
                if path:
                    item.update(path=path, name=os.path.basename(path))
            except Exception as e:  # noqa: BLE001 - listed all the same, so it can be discarded
                print(f"spreadtables kernel: recovery copy {p}: {e}", file=sys.stderr, flush=True)
            out.append(item)
        return out

    def restore(self, copy: str, bid: str, board: Board, open_paths: set[str]) -> None:
        """Load `copy` as an unsaved board. It keeps its file, unless that would write over
        something newer: a file saved after the copy, or one open in another tab."""
        path, newer, _n = self._origin(copy)
        persist.load(copy, board)
        board.path = None if newer or path in open_paths else path
        board.modified = True
        self.copies[bid] = copy     # stays until the board is saved or closed
        self.found.remove(copy)

    def discard(self) -> None:
        for p in self.found:
            self._remove(p)
        self.found.clear()
