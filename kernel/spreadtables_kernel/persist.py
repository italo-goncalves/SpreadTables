"""The board file (.stb; older boards used .spreadtables): a zip with board.json and Parquet
source data."""

from __future__ import annotations

import io
import json
import os
import tempfile
import zipfile

import pandas as pd

from . import edits as E
from .board import CARD_TYPES, Board, TableCard

FORMAT_VERSION = 1


def _clean(st: dict) -> dict:
    return {k: v for k, v in st.items() if not k.startswith("_")}


def _parquet_safe(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy(deep=False)
    for c in out.columns:
        if out[c].dtype == object:
            try:
                import pyarrow as pa
                pa.array(out[c])
            except Exception:  # noqa: BLE001 - mixed types: keep as text
                out[c] = out[c].astype("str").where(out[c].notna())
    return out


def save(board: Board, path: str) -> None:
    path = os.path.expanduser(path)
    write(board, path)
    board.path = _norm(path)
    board.modified = False


def write(board: Board, path: str, recovery: dict | None = None) -> None:
    """Write the board's file. `recovery`: it is a recovery copy, and this is noted in it."""
    doc = {"format": "spreadtables", "version": FORMAT_VERSION, "next_card": board.next_card,
           "cards": [_clean(c.state()) for c in board.cards.values()],
           "functions": list(board.functions.values()), "next_func": board.next_func,
           "solvers": list(board.solvers.values()), "next_solver": board.next_solver}
    if recovery:
        doc["recovery"] = recovery
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".stb.tmp")
    os.close(fd)
    try:
        # Parquet is compressed already: a copy made while the person works skips the second pass
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED if recovery else zipfile.ZIP_DEFLATED) as z:
            z.writestr("board.json", json.dumps(doc, indent=1, default=str))
            for c in board.cards.values():
                if isinstance(c, TableCard) and not c.derived and c.base is not None:
                    buf = io.BytesIO()
                    _parquet_safe(c.base).to_parquet(buf, index=True)
                    z.writestr(f"data/{c.id}/base.parquet", buf.getvalue())
                if isinstance(c, TableCard) and c.derived and getattr(c, "sim", None):
                    buf = io.BytesIO()
                    _parquet_safe(c.sim["result"]).to_parquet(buf, index=True)
                    z.writestr(f"data/{c.id}/simulation.parquet", buf.getvalue())
                elif isinstance(c, TableCard) and c.derived and c.frozen and c.edited is not None:
                    buf = io.BytesIO()
                    _parquet_safe(c.edited).to_parquet(buf, index=True)
                    z.writestr(f"data/{c.id}/frozen.parquet", buf.getvalue())
        if recovery:
            with open(tmp, "rb+") as f:     # on the disk before it replaces the last one: power cuts
                os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _norm(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/") if os.name == "nt" else path


def read_doc(z: zipfile.ZipFile) -> dict:
    doc = json.loads(z.read("board.json"))
    if doc.get("format") != "spreadtables":
        raise ValueError("This is not a SpreadTables board file.")
    if doc.get("version", 0) > FORMAT_VERSION:
        raise ValueError("This board was saved by a newer version of SpreadTables.")
    return doc


def load(path: str, board: Board) -> None:
    path = os.path.expanduser(path)
    with zipfile.ZipFile(path) as z:
        doc = read_doc(z)
        import uuid
        board.epoch = uuid.uuid4().hex[:12]
        board.cards.clear()
        board.undo_stack.clear()
        board.redo_stack.clear()
        board.dirty.clear()
        board.next_card = doc["next_card"]
        board.functions = {f["id"]: f for f in doc.get("functions", [])}
        board.next_func = doc.get("next_func", len(board.functions))
        board.solvers = {x["id"]: x for x in doc.get("solvers", [])}
        board.next_solver = doc.get("next_solver", len(board.solvers))
        names = set(z.namelist())
        for st in doc["cards"]:
            c = CARD_TYPES[st["kind"]](st["id"], st["name"])
            c.load(st)
            if isinstance(c, TableCard):
                bp = f"data/{c.id}/base.parquet"
                if bp in names:
                    c.base = pd.read_parquet(io.BytesIO(z.read(bp)))
                    c.base.index.name = E.ROW
                sp = f"data/{c.id}/simulation.parquet"
                if sp in names and st.get("sim_info"):
                    # version counters start again in a loaded board: taken again once it has computed
                    c.sim = {**st["sim_info"], "result": pd.read_parquet(io.BytesIO(z.read(sp))), "versions": None}
                fp = f"data/{c.id}/frozen.parquet"
                if fp in names and c.frozen:
                    c.edited = pd.read_parquet(io.BytesIO(z.read(fp)))
                    from .edits import Columns
                    c.edited_cols = Columns([(c.colids.get(n) or c.new_col_id(), n) for n in c.edited.columns])
            board.cards[c.id] = c
        for cid in board.cards:
            board.dirty.add(cid)
    board.path = _norm(path)
    board.modified = False
