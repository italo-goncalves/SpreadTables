"""Kernel process: message loop, transports and the hidden IPython shell.

Frame = u32 header length | header JSON (utf-8) | u32 buffer count | (u32 length | bytes)*
Over stdio every frame is prefixed by its u32 total length. Over WebSocket a frame is one
binary message. All integers are little-endian.

Requests:  {"type": "request", "id": n, "method": str, "params": {...}}
Responses: {"type": "response", "id": n, "ok": bool, "result"|"error": ...} (+ buffers)
Events:    {"type": "event", "event": str, "data": {...}}
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import queue
import struct
import sys
import threading
import time
import traceback
from typing import Any, Callable

from . import analysis, cleaning, fileio, formula, function_docs, persist, plots, script
from . import names as N
from .board import Board, CommandError, Stopped, TableCard
from .edits import EditError
from .formula import FormulaError
from .recipes import RecipeError
from .recovery import Recovery

VERSION = "0.3.2"
USER_ERRORS = (CommandError, FormulaError, RecipeError, EditError, fileio.FileError, N.NameError_,
               FileNotFoundError, PermissionError, ValueError, KeyError)


def encode(header: dict, buffers: list[bytes] | None = None) -> bytes:
    h = json.dumps(header, default=_json_default, allow_nan=False).encode()
    parts = [struct.pack("<I", len(h)), h, struct.pack("<I", len(buffers or []))]
    for b in buffers or []:
        parts += [struct.pack("<I", len(b)), b]
    return b"".join(parts)


def decode(frame: bytes) -> tuple[dict, list[bytes]]:
    (hl,) = struct.unpack_from("<I", frame, 0)
    header = json.loads(frame[4:4 + hl])
    off = 4 + hl
    (nb,) = struct.unpack_from("<I", frame, off)
    off += 4
    bufs = []
    for _ in range(nb):
        (bl,) = struct.unpack_from("<I", frame, off)
        off += 4
        bufs.append(frame[off:off + bl])
        off += bl
    return header, bufs


def _json_default(o: Any):
    from . import edits as E
    v = E.jsonable(o)
    if v is not o:
        return v
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def _sanitize(o: Any) -> Any:
    """Replace NaN/inf (not valid JSON) with None, recursively."""
    if isinstance(o, float):
        return o if o == o and o not in (float("inf"), float("-inf")) else None
    if isinstance(o, dict):
        return {k: _sanitize(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_sanitize(v) for v in o]
    return o


EDITS = {"command", "undo", "redo", "import_file"}    # the requests that change a board


class Kernel:
    def __init__(self, send: Callable[[bytes], None], recovery_folder: str | None = None):
        self.send_raw = send
        self.recovery = Recovery(recovery_folder)
        self.recovery_told = False      # that copies cannot be written: said once
        self.shell = None
        self.inbox: queue.Queue = queue.Queue()
        # open boards (tabs in the interface); requests act on the active one
        self.boards: dict[str, Board] = {}
        self.next_board = 0
        self.active = self._make_board()

    @property
    def board(self) -> Board:
        return self.boards[self.active]

    def _make_board(self) -> str:
        self.next_board += 1
        bid = f"b{self.next_board}"
        b = Board(on_progress=self._progress)
        b.namespace_hook = self._sync_namespace
        self.boards[bid] = b
        return bid

    @staticmethod
    def _is_blank(b: Board) -> bool:
        return not b.cards and not b.functions and not b.path and not b.modified

    def peek(self, frame: bytes) -> None:
        """Called by the reader thread as each message arrives: a stop request takes effect at
        once (a long run checks for it between steps), even while the kernel is busy."""
        try:
            header, _ = decode(frame)
        except Exception:  # noqa: BLE001 - handled (and reported) when it is processed
            return
        if header.get("method") == "stop":
            for b in self.boards.values():
                b.stop_flag = True

    def m_stop(self):
        """Stop a long run between its steps (the flag is set by `peek` on arrival)."""
        return {}

    def board_meta(self) -> dict:
        m = self.board.meta()
        m["board_id"] = self.active
        m["tabs"] = [{"id": bid, "path": b.path, "modified": b.modified,
                      "name": os.path.basename(b.path) if b.path else "Untitled board"}
                     for bid, b in self.boards.items()]
        return m

    # ---- IPython ---------------------------------------------------------------------
    def _ensure_shell(self):
        if self.shell is None:
            from IPython.core.interactiveshell import InteractiveShell
            self.shell = InteractiveShell.instance(colors="nocolor")
            self.shell.run_cell("import numpy as np, pandas as pd", store_history=False)
        return self.shell

    def _sync_namespace(self, ns: dict) -> None:
        if self.shell is not None:
            self.shell.user_ns.update(ns)

    # ---- events ------------------------------------------------------------------------
    def emit(self, event: str, data: Any) -> None:
        self.send_raw(encode({"type": "event", "event": event, "data": _sanitize(data)}))

    def _progress(self, card: str, label: str) -> None:
        self.emit("progress", {"card": card, "label": label})

    # ---- loop ----------------------------------------------------------------------------
    def run(self) -> None:
        try:
            self._loop()
        finally:
            # the app went away without closing this process (a reply then meets a closed
            # pipe): keep what it left unsaved
            self.recovery.write(self.boards)

    def _write_copies(self) -> None:
        self.recovery.write(self.boards)
        if self.recovery.error and not self.recovery_told:
            self.recovery_told = True
            self.emit("error", {"message": "Unsaved boards cannot be kept for recovery, so save often: "
                                           f"{self.recovery.error}"})

    def _loop(self) -> None:
        self.emit("ready", {"version": VERSION})
        while True:
            try:
                frame = self.inbox.get(timeout=self.recovery.wait())
            except queue.Empty:
                self._write_copies()
                continue
            if frame is None:
                return
            changed = self.handle(frame)
            while True:
                try:
                    frame = self.inbox.get_nowait()
                except queue.Empty:
                    break
                if frame is None:
                    return
                changed |= self.handle(frame)
            self.recovery.tidy(self.boards)
            # a fault in recomputing or describing the board must not end the kernel: the
            # boards (and unsaved work) live in this process
            try:
                if self.board.dirty:
                    self.board.recompute()
                    changed = True
                if changed:
                    self.emit("board", self.board_meta())
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self.emit("error", {"message": f"Internal error while updating the board: {type(e).__name__}: {e}"})

    def handle(self, item) -> bool:
        """`item` is a frame, or (reply function, frame) when several clients share the kernel:
        responses go back to the client that asked; events go to everyone."""
        reply, frame = item if isinstance(item, tuple) else (self.send_raw, item)
        try:
            header, _bufs = decode(frame)
        except Exception:  # noqa: BLE001
            return False
        rid = header.get("id")
        method = header.get("method", "")
        params = header.get("params") or {}
        t0 = time.perf_counter()
        # a stop asks to end what is running when it arrives: one left over from a finished run
        # must not stop the next request
        if method != "stop":
            for b in self.boards.values():
                b.stop_flag = False
        try:
            fn = getattr(self, "m_" + method, None)
            if fn is None:
                raise CommandError(f"Unknown method {method}.")
            out = fn(**params)
            result, buffers, changed = out if isinstance(out, tuple) else (out, [], False)
            if changed and method in EDITS:
                self.recovery.touch(self.active)
            msg = {"type": "response", "id": rid, "ok": True, "result": _sanitize(result),
                   "ms": round((time.perf_counter() - t0) * 1000, 1)}
            reply(encode(msg, buffers))
            return changed
        except USER_ERRORS as e:
            err = {"message": getattr(e, "message", None) or str(e), "kind": type(e).__name__}
            if isinstance(e, FormulaError):
                err.update(start=e.start, end=e.end)
            if isinstance(e, KeyError) and not isinstance(e, CommandError):
                err["message"] = f"Not found: {e}"
                err["detail"] = traceback.format_exc()
            reply(encode({"type": "response", "id": rid, "ok": False, "error": err}))
            return True
        except Exception as e:  # noqa: BLE001
            reply(encode({"type": "response", "id": rid, "ok": False,
                                  "error": {"message": f"{type(e).__name__}: {e}", "kind": "internal",
                                            "detail": traceback.format_exc()}}))
            return True

    # ---- methods ---------------------------------------------------------------------------
    def m_hello(self):
        print(f"spreadtables kernel {VERSION}: interface connected", file=sys.stderr, flush=True)
        return {"version": VERSION, "keywords": sorted(N.KEYWORDS),
                "functions": {k: {"category": v[4], "min": v[0], "max": v[1], "kw": list(v[3]),
                                  **function_docs.as_json().get(k, {})}
                              for k, v in formula.FUNCTIONS.items()},
                "categories": function_docs.CATEGORIES,
                "aggs": list(plots.AGGS), "marks": list(plots.MARKS), "cwd": os.getcwd(),
                "home": os.path.expanduser("~")}

    def m_get_board(self):
        self.board.recompute()
        return self.board_meta()

    def m_command(self, name: str, params: dict | None = None):
        result = self.board.command(name, params or {})
        return result, [], True

    def m_undo(self):
        return {"label": self.board.undo()}, [], True

    def m_redo(self):
        return {"label": self.board.redo()}, [], True

    def m_fetch_viewport(self, card: str, r0: int, r1: int, cols: list[str] | None = None, digits: int = 6):
        meta, buf = analysis.viewport(self.board, card, r0, r1, cols, digits)
        return meta, [buf], False

    def m_column_summary(self, card: str):
        return analysis.column_summary(self.board, card)

    def m_unique_values(self, card: str, col: str, limit: int = 500):
        return analysis.unique_values(self.board, card, col, limit)

    def m_find(self, card: str, q: str, regex: bool = False, cols: list[str] | None = None, digits: int = 6,
               r0: int = 0, r1: int | None = None):
        return analysis.find(self.board, card, q, regex, cols, digits, r0, r1)

    def m_find_step(self, card: str, q: str, regex: bool = False, cols: list[str] | None = None, digits: int = 6,
                    row: int = -1, col: str | None = None, backward: bool = False):
        return analysis.find_step(self.board, card, q, regex, cols, digits, row, col, backward)

    def m_find_hidden(self, card: str, q: str, regex: bool = False, cols: list[str] | None = None, digits: int = 6):
        return analysis.find_hidden(self.board, card, q, regex, cols, digits)

    def m_plot_data(self, card: str):
        return plots.plot_data(self.board, card)

    def m_join_preview(self, left: str, right: str, on: list):
        return analysis.join_preview(self.board, left, right, on)

    def m_solver_candidates(self, card: str, value: str):
        return self.board.solver_candidates(card, value)

    def m_changes(self, card: str):
        return self.board.changes(card)

    def m_column_profile(self, card: str, col: str):
        return cleaning.profile(self.board, card, col)

    def m_similar_values(self, card: str, col: str, method: str = "spelling"):
        return cleaning.similar_groups(self.board, card, col, method)

    def m_lex(self, text: str):
        return [t.to_json() for t in formula.lex(text, keep_space=True)]

    def m_check_formula(self, text: str, card: str | None = None, col: str | None = None,
                        params: list[dict] | None = None, function: str | None = None, name: str | None = None):
        """Parse, resolve and compile without changing anything. With `params`, `text` is the
        body of a custom function with those variables."""
        out: dict = {"tokens": [t.to_json() for t in formula.lex(text, keep_space=True)]}
        if params is not None:
            try:
                ps = [{"id": p.get("id") or f"new{i}", "name": p["name"], "kind": p.get("kind", "any")}
                      for i, p in enumerate(params)]
                fname = (name or "F").upper()
                ast = self.board.parse_function_body(text, ps, function or "__new__", fname)
                nm = self.board._function_namer(ps)
                out.update(ok=True, code="", kind="function", canonical=formula.render(ast, nm))
            except FormulaError as e:
                out.update(ok=False, error=e.to_json())
            except (CommandError, KeyError) as e:
                out.update(ok=False, error={"message": str(e), "start": 0, "end": 0})
            return out
        try:
            ast = formula.parse(text, self.board.custom_specs())
            c = self.board.table(card) if card else None
            own = None
            if c is not None:
                own = (c.cols.name(col), col) if col in c.cols.ids() else (name or "", "__new__")
            scope = self.board.scope(c, upto_col=col, own=own) if c else self.board.scope(None)
            ast = formula.resolve(ast, scope)
            try:
                code, kind = formula.compile_(ast, self.board.namer(c), has_table=c is not None)
            except (KeyError, ValueError):   # PREV of a column not added yet
                code, kind = "", "s"
            out.update(ok=True, code=code, kind=kind, canonical=formula.render(ast, self.board.namer(c)))
        except FormulaError as e:
            out.update(ok=False, error=e.to_json())
        return out

    def m_list_dir(self, path: str | None = None, show_hidden: bool = False):
        return fileio.list_dir(path, show_hidden)

    def m_places(self):
        return fileio.places()

    def m_path_info(self, path: str):
        return fileio.path_info(path)

    def m_inspect_file(self, path: str):
        return fileio.inspect(path)

    def m_import_file(self, path: str, options: dict | None = None, name: str | None = None,
                      x: float | None = None, y: float | None = None, into: str | None = None):
        """Read a file into a new table, or into the empty table `into`."""
        df, changes, code = fileio.read(path, options)
        # a file is read in one piece: a stop asked for meanwhile takes effect here, before anything is added
        if self.board.stop_flag:
            raise Stopped("Import stopped; no table was added.")
        stem = name or os.path.splitext(os.path.basename(path))[0]
        if options and options.get("sheet") and not name:
            stem = f"{stem} {options['sheet']}"
        b = self.board
        b.begin("import_file")
        try:
            origin = {"type": "source", "file": fileio.norm(os.path.abspath(os.path.expanduser(path))),
                      "options": options or {}, "read_code": code}
            if into:
                c = b.fill_table(into, df, origin=origin, changes=changes)
            else:
                c = b.add_table(df, stem, origin=origin, changes=changes, x=x, y=y)
        except Exception:
            b.rollback()
            raise
        b.commit()
        return {"card": c.id, "changes": changes}, [], True

    def m_save_board(self, path: str | None = None):
        path = path or self.board.path
        if not path:
            raise CommandError("Choose where to save the board.")
        if not path.endswith((".stb", ".spreadtables")):
            path += ".stb"
        persist.save(self.board, path)
        return {"path": self.board.path}, [], True

    def m_open_board(self, path: str, new_tab: bool = True):
        """Open a board in its own tab: the tab that already shows it, the current tab when
        it is an empty untitled board, or a new tab."""
        path = os.path.abspath(os.path.expanduser(path))
        for bid, b in self.boards.items():
            if b.path and os.path.exists(b.path) and os.path.exists(path) and os.path.samefile(b.path, path):
                self.active = bid
                self.board.recompute()
                self._sync_namespace(self.board.namespace())
                return {"path": fileio.norm(path), "board": bid, "already_open": True}, [], True
        reuse = not new_tab or self._is_blank(self.board)
        bid = self.active if reuse else self._make_board()
        try:
            persist.load(path, self.boards[bid])
        except Exception:
            if not reuse:
                del self.boards[bid]
            raise
        self.active = bid
        self.board.recompute()
        print(f"spreadtables kernel: opened {path}", file=sys.stderr, flush=True)
        return {"path": fileio.norm(path), "board": bid}, [], True

    def m_recovered_boards(self):
        """Copies of unsaved boards that an earlier run left."""
        return self.recovery.listing()

    def m_restore_boards(self):
        """Open every recovery copy in a tab of its own, still unsaved."""
        failed, n = [], 0
        for item, copy in zip(self.recovery.listing(), list(self.recovery.found)):
            reuse = self._is_blank(self.board)
            bid = self.active if reuse else self._make_board()
            try:
                self.recovery.restore(copy, bid, self.boards[bid], {b.path for b in self.boards.values() if b.path})
            except Exception as e:  # noqa: BLE001 - the others still open, and this copy is kept
                traceback.print_exc()
                del self.boards[bid]
                if reuse:
                    self.active = self._make_board()
                failed.append(f"{item['name']}: {e}")
                continue
            self.active = bid
            n += 1
        self.board.recompute()
        return {"boards": n, "failed": failed}, [], True

    def m_discard_recovered(self):
        self.recovery.discard()
        return {}

    def m_closing(self):
        """The window closes, and the person agreed to lose what is unsaved."""
        self.recovery.close()
        return {}

    def m_new_board(self):
        self.active = self._make_board()
        return {"board": self.active}, [], True

    def m_switch_board(self, board: str):
        if board not in self.boards:
            raise CommandError("That board is no longer open.")
        self.active = board
        self.board.recompute()
        self._sync_namespace(self.board.namespace())
        return {"board": board}, [], True

    def m_close_board(self, board: str):
        """Close a tab (the interface asks about unsaved changes first). The last tab is
        replaced by an empty board."""
        if board not in self.boards:
            return {"board": self.active}, [], True
        ids = list(self.boards)
        del self.boards[board]
        if not self.boards:
            self.active = self._make_board()
        elif board == self.active:
            i = ids.index(board)
            self.active = ids[i + 1] if i + 1 < len(ids) else ids[i - 1]
            self.board.recompute()
        return {"board": self.active}, [], True

    def m_export_table(self, card: str, path: str, format: str | None = None):
        c = self.board.table(card)
        fileio.export([(c.name, c.df)], path, format)
        return {"path": path}

    def m_export_tables(self, cards: list[str], path: str):
        frames = []
        for cid in cards:
            c = self.board.table(cid)
            frames.append((c.name, c.df))
        fileio.export(frames, path, "xlsx")
        return {"path": path}

    def m_export_script(self, path: str | None = None):
        text, files = script.export(self.board, path)
        return {"text": text, "path": path, "data_files": sorted(files)}

    def m_run_code(self, code: str):
        shell = self._ensure_shell()
        self._sync_namespace(self.board.namespace())
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            res = shell.run_cell(code, store_history=True)
        out = buf_out.getvalue()
        # IPython already printed "Out[n]: ..." for expression results; do not repeat it
        value = None if res.result is None or "Out[" in out else repr(res.result)[:5000]
        err = None
        if res.error_in_exec is not None:
            err = f"{type(res.error_in_exec).__name__}: {res.error_in_exec}"
        return {"stdout": buf_out.getvalue()[-20000:], "stderr": buf_err.getvalue()[-20000:],
                "value": value, "error": err}

    def m_table_info(self, card: str):
        c = self.board.table(card)
        assert isinstance(c, TableCard)
        return {"rows": len(c.df), "columns": c.cols.to_json()}


# =============================================================================
# Transports
# =============================================================================

def serve_stdio() -> None:
    out_fd = os.dup(1)
    if os.name == "nt":
        # binary frames: no \n -> \r\n translation on Windows pipes
        import msvcrt
        msvcrt.setmode(out_fd, os.O_BINARY)
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    out = os.fdopen(out_fd, "wb", buffering=0)
    os.dup2(2, 1)               # stray prints go to stderr, never into the protocol
    sys.stdout = sys.stderr
    lock = threading.Lock()

    def send(frame: bytes) -> None:
        data = memoryview(struct.pack("<I", len(frame)) + frame)
        with lock:
            while data:                     # a pipe may take a frame in pieces
                n = out.write(data)
                data = data[n:]

    k = Kernel(send, os.environ.get("SPREADTABLES_RECOVERY"))
    inp = sys.stdin.buffer

    def reader():
        while True:
            head = inp.read(4)
            if len(head) < 4:
                k.inbox.put(None)
                return
            (n,) = struct.unpack("<I", head)
            data = inp.read(n)
            k.peek(data)
            k.inbox.put(data)

    threading.Thread(target=reader, daemon=True).start()
    k.run()


def serve_ws(host: str = "127.0.0.1", port: int = 8977) -> None:
    from websockets.sync.server import serve

    conns: set = set()
    lock = threading.Lock()

    def send_to(conn, frame: bytes) -> None:
        with lock:
            try:
                conn.send(frame)
            except Exception:  # noqa: BLE001 - a closed connection; it is removed below
                pass

    def broadcast(frame: bytes) -> None:
        for conn in list(conns):
            send_to(conn, frame)

    k = Kernel(broadcast, os.environ.get("SPREADTABLES_RECOVERY"))

    def handler(conn):
        conns.add(conn)
        send_to(conn, encode({"type": "event", "event": "ready", "data": {"version": VERSION}}))
        reply = lambda frame: send_to(conn, frame)  # noqa: E731
        try:
            for msg in conn:
                if isinstance(msg, str):
                    msg = msg.encode()
                k.peek(msg)
                k.inbox.put((reply, msg))
        finally:
            conns.discard(conn)

    def run_server():
        with serve(handler, host, port, max_size=2**28) as server:
            print(f"SpreadTables kernel on ws://{host}:{port}", file=sys.stderr, flush=True)
            server.serve_forever()

    threading.Thread(target=run_server, daemon=True).start()
    k.run()
