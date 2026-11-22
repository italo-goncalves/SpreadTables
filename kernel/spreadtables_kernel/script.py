"""Export the whole board as a runnable pandas script (SPEC section 11)."""

from __future__ import annotations

import inspect
import os
from datetime import datetime

import pandas as pd

from . import edits as E
from . import formula as F
from . import helpers
from .board import Board, CalcCard, TableCard, _advance_cols
from .edits import Columns


def _block_literal(values: list[list], ncols: int) -> str:
    if ncols == 1:
        return "[" + ", ".join(E._lit(r[0]) for r in values) + "]"
    return "[" + ", ".join("[" + ", ".join(E._lit(x) for x in r) + "]" for r in values) + "]"


def export(board: Board, path: str | None = None) -> tuple[str, dict[str, pd.DataFrame]]:
    """Returns (script text, {relative parquet path: frame} for embedded source data)."""
    board.recompute()
    pyn = board.pynames()
    order = board.node_order()
    stem = os.path.splitext(os.path.basename(path))[0] if path else "board"
    data_files: dict[str, pd.DataFrame] = {}
    used_helpers: set[str] = set()
    body: list[str] = []

    for node in order:
        kind, cid = node[0], node[1]
        c = board.cards[cid]
        if kind == "b" and isinstance(c, TableCard):
            var = pyn[cid]
            body.append("")
            if c.derived:
                r = c.origin["recipe"]
                srcs = ", ".join(board.cards[i].name for i in r["inputs"] if i in board.cards)
                body.append(f"# ---- {c.name}: {r['op'].replace('_', ' ')} of {srcs} ----")
                if c.frozen:
                    body.append("# (frozen on the board: the board shows an older result)")
                subs = {f"in{i}": pyn.get(x, x) for i, x in enumerate(r["inputs"])}
                for line in c.recipe_code:
                    for k, v in subs.items():
                        line = line.replace("{" + k + "}", v)
                    body.append(line)
                used_helpers |= c.helpers_used
                body.append(f"{var} = out.reset_index(drop=True)")
            else:
                o = c.origin
                body.append(f"# ---- {c.name}: source" + (f" ({o['file']})" if o.get("file") else "") + " ----")
                if o.get("read_code"):
                    body.extend(o["read_code"])
                else:
                    rel = f"{stem}_data/{var}.parquet"
                    data_files[rel] = c.base
                    body.append(f"df = pd.read_parquet(os.path.join(HERE, {rel!r}))")
                cols = c.base_cols.copy()
                for e in c.edits:
                    line = E.code(e, cols, f"block_{e['n']}")
                    if f"block_{e['n']}" in line:
                        body.append(f"block_{e['n']} = {_block_literal(e['values'], len(e['cols']))}")
                    body.append(line)
                    _advance_cols(cols, e)
                body.append(f"{var} = df")
        elif kind == "f" and isinstance(c, TableCard):
            f = next(f for f in c.formulas if f["col"] == node[2])
            if f.get("error"):
                body.append(f"# formula column {f['name']!r} of {c.name} has an error: {f['error']}")
                continue
            code, _ = F.compile_(f["ast"], board.namer(c, pyn), df=pyn[cid])
            body.append(f"# {c.name}[{f['name']}] {f.get('text', '')}")
            body.append(f"{pyn[cid]}[{f['name']!r}] = {code}")
        elif kind == "v" and isinstance(c, CalcCard):
            v = c.value(node[2])
            if v.get("error") or not v.get("ast"):
                body.append(f"# {v['name']}: {v.get('error') or 'empty'}")
                continue
            code, _ = F.compile_(v["ast"], board.namer(None, pyn), has_table=False)
            body.append(f"{pyn[(cid, v['id'])]} = {code}  # {c.name}: {v['name']} {v.get('text', '')}")

    head = [
        '"""SpreadTables board exported as a pandas script.',
        "",
        f"Board: {board.path or 'unsaved'}",
        f"Exported: {datetime.now().isoformat(timespec='seconds')}",
        "Each table on the board is a variable below; names in comments are the board names.",
        '"""',
        "",
        "import os",
        "",
        "import numpy as np",
        "import pandas as pd",
        "",
        "HERE = os.path.dirname(os.path.abspath(__file__))",
    ]
    if board.functions:
        head += ["", "# Board functions (written out in place wherever a formula uses them):"]
        for f in board.functions_meta():
            sig = ", ".join(f"{p['name']}: {p['kind']}" for p in f["params"])
            head.append(f"#   {f['name']}({sig}) {f['text']}" + (f"  -- {f['doc']}" if f["doc"] else ""))
    joined = "\n".join(body)
    used_helpers |= {name for name in helpers.HELPERS if f"{name}(" in joined}
    for h in sorted(used_helpers):
        head += ["", "", inspect.getsource(helpers.HELPERS[h]).rstrip()]
    text = "\n".join(head + [""] + body) + "\n"
    if path:
        path = os.path.expanduser(path)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        base = os.path.dirname(os.path.abspath(path))
        for rel, frame in data_files.items():
            full = os.path.join(base, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            frame.to_parquet(full, index=True)
    _ = Columns
    return text, data_files
