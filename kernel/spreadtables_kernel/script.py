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
from .calctable import is_missing
from .edits import Columns


def _block_literal(values: list[list], ncols: int) -> str:
    if ncols == 1:
        return "[" + ", ".join(E._lit(r[0]) for r in values) + "]"
    return "[" + ", ".join("[" + ", ".join(E._lit(x) for x in r) + "]" for r in values) + "]"


def _calc_lines(board: Board, c: TableCard, pyn: dict, group: list[str] | None = None) -> list[str]:
    """A calc table's formulas: each formula column as one vectorised line, then each cell
    with its own formula or value as one line, in an order where every cell comes after
    what it uses. When the cells and columns depend on each other in a circle (allowed on
    the board, where cells are computed one at a time), every formula cell gets its own
    line, in the order the board computed them."""
    var = pyn[c.id]
    namer = board.namer(c, pyn)
    names = dict(c.cols.pairs)
    mine = set(group) if group is not None else set(names)
    fcols = {f["col"]: f for f in c.formulas if f["col"] in mine}
    overs = {(o["row"], o["col"]): o for o in c.overrides()
             if o["col"] in names and o["col"] in mine and o["row"] in c.df.index}
    labels = list(c.df.index)
    rn = names[c.calc["rownames"]]
    keys = {lab: v for lab, v in zip(labels, c.df[rn].tolist()) if not is_missing(v)}

    def prev_label(label: int, bycol: str | None) -> int | None:
        p = labels.index(label)
        if bycol is None:
            return labels[p - 1] if p > 0 else None
        g = c.df.at[label, names[bycol]]
        for q in range(p - 1, -1, -1):
            if c.df.at[labels[q], names[bycol]] == g:
                return labels[q]
        return None

    def where(label: int) -> str:
        if label in keys:
            return f"{var}[{rn!r}] == {F._lit(F._py(keys[label]))}"
        return repr(label)

    def target(label: int, col: str) -> str:
        if label in keys:
            return f"{var}.loc[{where(label)}, {names[col]!r}]"
        return f"{var}.at[{label!r}, {names[col]!r}]"

    def cell_name(label: int, col: str) -> str:
        row = F._render_key(keys[label], F.FUNCTION_NAMES) if label in keys else f"row {labels.index(label) + 1}"
        return f"{c.name}[{names[col]}]@{row}"

    def column_unit(col: str) -> set:
        return ({("col", col)} if col in fcols else set()) | {("ov", r, x) for r, x in overs if x == col}

    def cell_unit(label: int, col: str) -> set:
        if (label, col) in overs:
            return {("ov", label, col)}
        return {("col", col)} if col in fcols else set()

    def deps(ast: dict, row: int | None) -> set:
        out: set = set()

        def go(n: dict, series: bool):
            t = n["t"]
            if t in ("col", "tcol") and (t == "col" or n["card"] == c.id):
                out.update(column_unit(n["id"]) if series or row is None else cell_unit(row, n["id"]))
                return
            if t == "at" and n["card"] == c.id:
                col = n["a"]["id"]
                if "row" in n:
                    out.update(cell_unit(n["row"], col))
                else:
                    out.update(column_unit(col))
                    go(n["b"], series)
                return
            if t == "call" and n["f"] == "PREV":
                if row is not None:
                    before = prev_label(row, n["kw"]["by"]["id"] if "by" in n["kw"] else None)
                    if before is not None:
                        out.update(cell_unit(before, n["args"][0]["id"]))
                go(n["args"][1], series)
                for v in n["kw"].values():
                    go(v, series)
                return
            inner = series or F.takes_columns(n)
            for k in ("a", "b"):
                if k in n:
                    go(n[k], inner)
            for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
                go(x, inner)
        go(ast, False)
        return out

    units: dict[tuple, set] = {}
    for col, f in fcols.items():
        if f.get("ast"):
            units[("col", col)] = deps(f["ast"], None)
    for (r, col), o in overs.items():
        d = deps(o["ast"], r) if o.get("ast") else set()
        if col in fcols:
            d.add(("col", col))
        units[("ov", r, col)] = d - {("ov", r, col)}
    order: list[tuple] = []
    state: dict[tuple, int] = {}
    circular = any(F.has_call(f.get("ast"), "PREV") and any(x == col for _, x in overs)
                   for col, f in fcols.items())

    def visit(u: tuple) -> None:
        nonlocal circular
        if state.get(u) == 2 or circular:
            return
        if state.get(u) == 1:
            circular = True
            return
        state[u] = 1
        for d in sorted(units.get(u, ()), key=str):
            if d in units:
                visit(d)
        state[u] = 2
        order.append(u)

    for u in sorted(units, key=str):
        visit(u)

    if not units:
        return []
    lines = [f"# {c.name} is a calc table: cells with their own formula are set one by one"]

    def cell_line(label: int, col: str, ast: dict | None, value=None, text: str = "") -> list[str]:
        if ast is None:
            return [f"{target(label, col)} = {F._lit(value)}"]
        code = F.compile_rowx(ast, namer, var, c.id, label, prev_label)
        return [f"# {cell_name(label, col)} {text}", f"{target(label, col)} = {code}"]

    if not circular:
        for u in order:
            if u[0] == "col":
                f = fcols[u[1]]
                if f.get("error"):
                    lines.append(f"# formula column {f['name']!r} of {c.name} has an error: {f['error']}")
                    continue
                code, _ = F.compile_(f["ast"], namer, df=var)
                lines += [f"# {c.name}[{f['name']}] {f.get('text', '')}", f"{var}[{f['name']!r}] = {code}"]
            else:
                o = overs[(u[1], u[2])]
                lines += cell_line(u[1], u[2], o.get("ast"), o.get("value"), o.get("text", ""))
        return lines
    lines.append("# (its cells use each other across columns, so each formula cell is written out in turn)")
    for col in fcols:
        lines.append(f"{var}[{names[col]!r}] = None")
    done = set()
    for r, col in c.calc_order:
        if (r, col) in done or col not in names or col not in mine or r not in c.df.index:
            continue
        done.add((r, col))
        o = overs.get((r, col))
        if o is not None:
            lines += cell_line(r, col, o.get("ast"), o.get("value"), o.get("text", ""))
        elif col in fcols:
            lines += cell_line(r, col, fcols[col]["ast"], text=fcols[col].get("text", ""))
    for (r, col), o in overs.items():
        if (r, col) not in done and "value" in o:
            lines += cell_line(r, col, None, o["value"])
    for col in fcols:
        lines.append(f"{var}[{names[col]!r}] = tidy({var}[{names[col]!r}].tolist(), {var}.index)")
    return lines


def _node_lines(board: Board, node: tuple, pyn: dict, ctx: dict) -> list[str]:
    """The script lines that compute one node of the board (a table's data, a formula
    column, a calc table's cells, a calc value)."""
    kind, cid = node[0], node[1]
    c = board.cards[cid]
    body: list[str] = []
    if kind == "b" and isinstance(c, TableCard):
        var = pyn[cid]
        body.append("")
        if c.derived:
            r = c.origin["recipe"]
            srcs = ", ".join(board.cards[i].name for i in r["inputs"] if i in board.cards)
            body.append(f"# ---- {c.name}: {r['op'].replace('_', ' ')}" + (f" of {srcs}" if srcs else "") + " ----")
            if c.frozen:
                body.append("# (frozen on the board: the board shows an older result)")
            subs = {f"in{i}": pyn.get(x, x) for i, x in enumerate(r["inputs"])}
            for line in c.recipe_code:
                for k, v in subs.items():
                    line = line.replace("{" + k + "}", v)
                body.append(line)
            ctx["used"] |= c.helpers_used
            body.append(f"{var} = out.reset_index(drop=True)")
        else:
            o = c.origin
            body.append(f"# ---- {c.name}: source" + (f" ({o['file']})" if o.get("file") else "") + " ----")
            if o.get("read_code"):
                body.extend(o["read_code"])
            else:
                rel = f"{ctx['stem']}_data/{var}.parquet"
                ctx["data_files"][rel] = c.base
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
            return [f"# formula column {f['name']!r} of {c.name} has an error: {f['error']}"]
        code, _ = F.compile_(f["ast"], board.namer(c, pyn), df=pyn[cid])
        body.append(f"# {c.name}[{f['name']}] {f.get('text', '')}")
        body.append(f"{pyn[cid]}[{f['name']!r}] = {code}")
    elif kind == "ct" and isinstance(c, TableCard):
        body.extend(_calc_lines(board, c, pyn, board._calc_group(c, node[2])))
    elif kind == "v" and isinstance(c, CalcCard):
        v = c.value(node[2])
        if v.get("error") or not v.get("ast"):
            return [f"# {v['name']}: {v.get('error') or 'empty'}"]
        code, _ = F.compile_(v["ast"], board.namer(None, pyn), has_table=False)
        body.append(f"{pyn[(cid, v['id'])]} = {code}  # {c.name}: {v['name']} {v.get('text', '')}")
    return body


def _simulation_lines(board: Board, c: TableCard, pyn: dict, ctx: dict) -> list[str]:
    """A Simulation (ADR 0003): the steps between its inputs and outputs as a function, and a
    loop calling it once per row of the Driver table."""
    from . import names as N
    from . import simulation as SIM
    r = c.origin["recipe"]
    var, driver = pyn[c.id], pyn.get(r["inputs"][0], r["inputs"][0])
    tables = list(dict.fromkeys(i["card"] for i in r.get("set", [])))
    outputs = [("v", o["card"], o["value"]) for o in r.get("record", [])]
    order, starts = SIM.plan(board, tables, outputs)
    inner = [nd for nd in order if nd not in starts]
    in_plan = {nd[1] for nd in inner if nd[0] == "b"}
    # tables changed inside the function are its own copies, so runs never leak into each other
    own = list(dict.fromkeys([pyn[t] for t in tables] + [pyn[nd[1]] for nd in inner if nd[0] in ("f", "ct")
                                                         and nd[1] not in in_plan]))
    taken = {"i", "row", "rows", "np", "pd", *own}
    args = {f: N.python_identifier(f, taken) for f in SIM.input_columns(r)}
    fn = f"model_{var}"
    lines = ["", f"# ---- {c.name}: a Simulation, one run per row of {board.cards[r['inputs'][0]].name} ----",
             f"def {fn}({', '.join(args.values())}{', ' if args else ''}i=0, "
             + ", ".join(f"{t}={t}" for t in own) + "):"]
    body = [f"{t} = {t}.copy()" for t in own]
    for inp in r.get("set", []):
        t = board.cards[inp["card"]]
        tv = pyn[t.id]
        if inp["kind"] == "cell":
            name = t.edited_cols.name(inp["col"])
            row = repr(inp["row"]) if inp.get("row") is not None else f"{tv}.index[0]"
            body.append(f"{tv}.loc[{row}, {name!r}] = {args[inp['from']]}")
        else:
            rep = args[inp["from"]] if inp.get("from") else "i"
            body.append(f"{tv} = resample_rows({tv}, len({tv}), np.random.default_rng({int(inp['seed'])} + int({rep})), "
                        f"by={inp.get('by')!r}, block={inp.get('block')!r})")
            ctx["used"].add("resample_rows")
    for nd in inner:
        body.extend(ln for ln in _node_lines(board, nd, pyn, ctx) if ln != "")
    if r.get("solver"):
        name = board.solvers.get(r["solver"], {}).get("name", r["solver"])
        body.append(f"# (on the board, the solver setup {name!r} runs here on each run; this script does not)")
    rec = ", ".join(f"{o['name']!r}: {pyn.get((o['card'], o['value']), o['value'])}" for o in r.get("record", []))
    body.append(f"return {{{rec}}}")
    lines += ["    " + ln for ln in body]
    keep = ", ".join(f"{f!r}: row[{f!r}]" for f in args)
    call = ", ".join(f"row[{f!r}]" for f in args)
    lines += ["", "rows = []", f"for i, (_, row) in enumerate({driver}.iterrows()):",
              f"    rows.append({{{keep}{', ' if keep else ''}**{fn}({call}{', ' if call else ''}i=i)}})",
              f"{var} = pd.DataFrame(rows)"]
    return lines


def export(board: Board, path: str | None = None) -> tuple[str, dict[str, pd.DataFrame]]:
    """Returns (script text, {relative parquet path: frame} for embedded source data)."""
    board.recompute()
    pyn = board.pynames()
    order = board.node_order()
    stem = os.path.splitext(os.path.basename(path))[0] if path else "board"
    data_files: dict[str, pd.DataFrame] = {}
    used_helpers: set[str] = set()
    body: list[str] = []

    notes = [c for c in board.cards.values() if c.kind == "text" and getattr(c, "text", "").strip()]
    for c in notes:
        body.append("")
        body.append(f"# ---- {c.name} (notes on the board) ----")
        body.extend(("# " + line).rstrip() for line in c.text.splitlines())
    ctx = {"stem": stem, "data_files": data_files, "used": used_helpers}
    for node in order:
        c = board.cards[node[1]]
        if node[0] == "b" and isinstance(c, TableCard) and c.derived and c.origin["recipe"].get("op") == "simulate":
            body.extend(_simulation_lines(board, c, pyn, ctx))
        else:
            body.extend(_node_lines(board, node, pyn, ctx))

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
    for h in list(used_helpers):
        used_helpers |= helpers.NEEDS.get(h, set())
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
