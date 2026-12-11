"""Solver: change the cells of one or more tables so a calc value is as small (or large, or as
close to a target) as possible, like the spreadsheet Solver.

A setup is plain JSON, saved with the board:

    {"name": "fit",
     "objective": {"card": "c7", "value": "v6"},      # a calc value
     "goal": "min" | "max" | "target", "target": 0.0,
     "variables": [{"card": "c3", "col": "k1", "lo": 0, "hi": 1}, ...],   # every row of each column
     "constraints": [{"card": "c7", "value": "v2", "op": "<=" | ">=" | "=", "rhs": 1.0}, ...],
     "method": "auto" | "lbfgsb" | "neldermead" | "powell" | "slsqp" | "evolution",
     "max_seconds": 60}

Each evaluation writes the trial values into the variable tables (without logging an edit),
recomputes only what the objective needs, and reads the value. At the end the tables get
their best values back as one ordinary cell edit per table, so Undo restores the old ones.
"""

from __future__ import annotations

import math
import time

import numpy as np
import pandas as pd

from . import edits as E
from .board import CommandError

METHODS = ("auto", "lbfgsb", "neldermead", "powell", "slsqp", "evolution")
GOALS = ("min", "max", "target")


class SolverError(CommandError):
    pass


class _Stop(Exception):
    """The search ends early: at the time limit, or because the person asked (`by_request`)."""

    def __init__(self, by_request: bool = False):
        super().__init__()
        self.by_request = by_request


def _num(v, what: str) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise SolverError(f"{what} must be a number.") from None
    if math.isnan(x):
        return None
    return x


def clean_setup(board, setup: dict) -> dict:
    """Check a setup against the board and return a normalised copy."""
    from .board import CalcCard, TableCard
    try:
        obj = setup.get("objective") or {}
        oc = board.cards.get(obj.get("card"))
        if not isinstance(oc, CalcCard):
            raise SolverError("Choose a calc value as the objective.")
        ov = oc.value(obj.get("value"))
        goal = setup.get("goal", "min")
        if goal not in GOALS:
            raise SolverError(f"Unknown goal {goal}.")
        target = _num(setup.get("target"), "The target")
        if goal == "target" and target is None:
            raise SolverError("Give the target value.")
        method = setup.get("method", "auto")
        if method not in METHODS:
            raise SolverError(f"Unknown method {method}.")
        variables = []
        seen = set()
        for v in setup.get("variables") or []:
            c = board.cards.get(v.get("card"))
            if not isinstance(c, TableCard):
                raise SolverError("A variable table no longer exists.")
            if c.derived:
                raise SolverError(f"“{c.name}” is computed from other tables; the solver can only change "
                                  "tables you type into (such as a new blank table).")
            col = v.get("col")
            if col not in c.cols.ids():
                raise SolverError(f"A variable column of “{c.name}” no longer exists.")
            if c.is_formula(col):
                raise SolverError(f"“{c.cols.name(col)}” in “{c.name}” is a formula column; choose plain columns.")
            if (c.id, col) in seen:
                continue
            seen.add((c.id, col))
            lo, hi = _num(v.get("lo"), "A lower bound"), _num(v.get("hi"), "An upper bound")
            if lo is not None and hi is not None and lo > hi:
                raise SolverError(f"The bounds of “{c.cols.name(col)}” are reversed.")
            variables.append({"card": c.id, "col": col, "lo": lo, "hi": hi})
        constraints = []
        for k in setup.get("constraints") or []:
            kc = board.cards.get(k.get("card"))
            if not isinstance(kc, CalcCard):
                raise SolverError("A constraint value no longer exists.")
            kc.value(k.get("value"))
            if k.get("op") not in ("<=", ">=", "="):
                raise SolverError("A constraint needs <=, >= or =.")
            rhs = _num(k.get("rhs"), "A constraint limit")
            if rhs is None:
                raise SolverError("Give each constraint a limit.")
            constraints.append({"card": kc.id, "value": k["value"], "op": k["op"], "rhs": rhs})
        max_seconds = _num(setup.get("max_seconds"), "The time limit") or 60.0
    except SolverError:
        raise
    except CommandError as e:
        raise SolverError(str(e)) from None
    return {"name": (setup.get("name") or ov["name"]).strip() or ov["name"],
            "objective": {"card": oc.id, "value": ov["id"]}, "goal": goal, "target": target,
            "variables": variables, "constraints": constraints, "method": method,
            "max_seconds": max(1.0, min(max_seconds, 3600.0))}


def run(board, setup: dict, log: bool = True) -> dict:
    """Optimise; the best values become one ordinary edit per table. With log=False (a
    Simulation's run), they are only written into the tables' current data, unrecorded."""
    if not setup["variables"]:
        raise SolverError("Choose at least one variable column.")
    oc = board.cards[setup["objective"]["card"]]
    ovid = setup["objective"]["value"]
    oname = oc.value(ovid)["name"]

    # the objective must depend on every variable table
    ancestors = board.node_ancestors(("v", oc.id, ovid))
    tables: dict[str, list[dict]] = {}
    for v in setup["variables"]:
        tables.setdefault(v["card"], []).append(v)
    for cid in tables:
        if ("b", cid) not in ancestors:
            raise SolverError(f"“{oname}” does not depend on “{board.cards[cid].name}”, so changing it "
                              "cannot change the objective.")

    # the variables: every row of each chosen column, in table order
    blocks = []     # (card, [col ids], [names], rows)
    lo, hi, x0 = [], [], []
    for cid, vs in tables.items():
        c = board.table(cid)
        board._bring_edits_up_to_date(c)
        rows = list(c.edited.index)
        if c.calc:
            # cells with their own formula (or a fixed value over a formula) are not variables
            chosen = {v["col"] for v in vs}
            fixed = {o["row"] for o in c.overrides() if o["col"] in chosen}
            rows = [r for r in rows if r not in fixed]
        if not rows:
            raise SolverError(f"“{c.name}” has no rows.")
        names = []
        for v in vs:
            name = c.edited_cols.name(v["col"])
            if E.kind_of(c.edited[name]) not in ("float", "int"):
                raise SolverError(f"“{name}” in “{c.name}” is not a number column. Change its type to "
                                  "decimal first.")
            names.append(name)
        blocks.append((c, [v["col"] for v in vs], names, rows))
        for v, name in zip(vs, names):
            cur = pd.to_numeric(c.edited.loc[rows, name], errors="coerce").to_numpy(dtype="float64",
                                                                                 na_value=np.nan)
            for val in cur:
                start = val if np.isfinite(val) else 0.0
                if v["lo"] is not None:
                    start = max(start, v["lo"])
                if v["hi"] is not None:
                    start = min(start, v["hi"])
                x0.append(start)
                lo.append(v["lo"])
                hi.append(v["hi"])
    n = len(x0)
    if n > 2000:
        raise SolverError(f"That is {n:,} cells to change; the solver handles up to 2,000.")
    originals = {c.id: c.edited for c, *_ in blocks}
    int_cols = {(c.id, name) for c, _, names, _ in blocks for name in names
                if E.kind_of(c.edited[name]) == "int"}
    if int_cols:
        c0, name0 = next(iter(int_cols))
        raise SolverError(f"“{name0}” in “{board.cards[c0].name}” holds whole numbers. Change its type to "
                          "decimal so the solver can try fractions.")

    goal, target = setup["goal"], setup["target"]
    t0 = time.perf_counter()
    deadline = t0 + setup["max_seconds"]
    board.recompute()
    before = _read(board, oc.id, ovid)
    span: dict[str, tuple[int, int]] = {}
    pos = 0
    for c, _cols, names, rows in blocks:
        span[c.id] = (pos, pos + len(rows) * len(names))
        pos = span[c.id][1]
    xcur = np.array(x0, dtype="float64")
    written: dict[str, np.ndarray] = {}
    counters = {"evals": 0, "last_report": 0.0}

    def plan(targets: list[tuple]):
        """Only the formulas between the variables and the targets run on each try."""
        needed = set(targets)
        for tn in targets:
            needed |= board.node_ancestors(tn)
        return [nd for nd in board.node_order() if nd in needed and nd[0] != "card"], None

    # Each formula reruns only when something it reads changed: the variable cells it reads
    # (only the rows it names, when it names rows literally, as in t[k]@{sample 3}), or
    # an input recomputed since it last ran. A numerical gradient changes one cell at a
    # time, so in a table of parameters with one row per sample a try reruns that
    # sample's formulas only.
    block_of = {c.id: (c, names, rows) for c, _cols, names, rows in blocks}
    info: dict[tuple, tuple] = {}
    runs: dict[tuple, int] = {}
    seen: dict[tuple, tuple] = {}

    def positions(cid: str, only_rows) -> list[int]:
        _c, names, rows = block_of[cid]
        a = span[cid][0]
        rs = range(len(rows)) if only_rows is None else [i for i, r in enumerate(rows) if r in only_rows]
        return [a + j * len(rows) + i for j in range(len(names)) for i in rs]

    def node_info(nd: tuple) -> tuple:
        if nd not in info:
            deps = set(board.node_deps(nd))
            pos: list[int] = []
            if nd[0] == "b" and nd[1] in block_of:
                pos = positions(nd[1], None)
            for cid in block_of:
                if cid != nd[1] and ("b", cid) in deps:
                    deps.discard(("b", cid))
                    pos += positions(cid, _rows_read(board, nd, cid))
            # formula cells of another calc table read through literal rows: compare those
            # cells' values, not whether their column group ran
            cells = []
            for d in sorted(deps, key=str):
                if d[0] == "ct" and d[1] != nd[1]:
                    rows = _rows_read(board, nd, d[1])
                    if rows is not None:
                        k = board.cards[d[1]]
                        ipos = k.df.index.get_indexer(sorted(rows)) if k.df is not None else np.array([], int)
                        cells.append((d[1], ipos[ipos >= 0], [k.cols.name(x) for x in board._calc_group(k, d[2])]))
                        deps.discard(d)
            info[nd] = (sorted(deps, key=str), np.array(sorted(set(pos)), dtype=int), cells)
        return info[nd]

    def cell_values(cells) -> tuple:
        out = []
        for cid, ipos, names in cells:
            df = board.cards[cid].df
            if df is None:
                out.append(None)
                continue
            for name in names:
                v = df[name].to_numpy()[ipos]
                out.append(v.tobytes() if v.dtype.kind in "fiub" else repr(v.tolist()))
        return tuple(out)

    def write(x: np.ndarray, order, _unused=None) -> None:
        for c, _cols, names, rows in blocks:
            a, b = span[c.id]
            seg = x[a:b]
            if c.id in written and np.array_equal(seg, written[c.id]):
                continue
            written[c.id] = seg.copy()
            df = originals[c.id].copy(deep=False)
            for j, name in enumerate(names):
                part = np.asarray(seg[j * len(rows):(j + 1) * len(rows)], dtype="float64")
                if len(rows) == len(df):
                    df[name] = pd.Series(part, index=df.index)
                else:
                    col = df[name].astype("float64")
                    col.loc[rows] = part
                    df[name] = col
            c.edited = df
        for nd in order:
            deps, pos, cells = node_info(nd)
            key = (x[pos].tobytes(), tuple(runs.get(d, 0) for d in deps), cell_values(cells))
            if seen.get(nd) != key:
                board._compute_node(nd)
                runs[nd] = runs.get(nd, 0) + 1
                seen[nd] = key

    def optimise(obj_nodes: list[tuple], idx: np.ndarray, constraints: list[dict], label: str):
        """Optimise the variables at positions `idx` for the sum of `obj_nodes`; updates xcur
        with the best values. Returns (found, status, message)."""
        vname = oname if len(obj_nodes) != 1 else _target_name(board, obj_nodes[0])
        order, downstream = plan([_target_node(board, t) for t in obj_nodes]
                                 + [("v", k["card"], k["value"]) for k in constraints])
        cache: dict = {}
        best = {"obj": None, "z": None}

        def values_at(z: np.ndarray) -> tuple[float, list[float]]:
            key = z.tobytes()
            if key in cache:
                return cache[key]
            if getattr(board, "stop_flag", False):
                raise _Stop(by_request=True)
            if time.perf_counter() > deadline:
                raise _Stop()
            x = xcur.copy()
            x[idx] = z
            write(x, order, downstream)
            obj = math.fsum(_read_target(board, t) for t in obj_nodes)
            cons = [_read(board, k["card"], k["value"]) for k in constraints]
            counters["evals"] += 1
            if len(cache) > 20000:
                cache.clear()
            cache[key] = (obj, cons)
            ok = math.isfinite(obj) and all(_satisfied(k, v) for k, v in zip(constraints, cons))
            if ok and (best["obj"] is None or _score(obj, goal, target) < _score(best["obj"], goal, target)):
                best["obj"], best["z"] = obj, z.copy()
            now = time.perf_counter()
            if now - counters["last_report"] > 0.25:
                counters["last_report"] = now
                shown = "…" if best["obj"] is None else f"{best['obj']:.6g}"
                board.on_progress(oc.id, f"Solving{label}: {counters['evals']} tries, {vname} = {shown}")
            return cache[key]

        def fun(z):
            obj, _ = values_at(np.asarray(z, dtype="float64"))
            sc = _score(obj, goal, target)
            return sc if math.isfinite(sc) else 1e30

        st, msg = "ok", ""
        try:
            res = _minimize(fun, values_at, xcur[idx].copy(), [lo[i] for i in idx], [hi[i] for i in idx],
                            {**setup, "constraints": constraints})
            msg = _message(res)
            if not getattr(res, "success", True):
                st = "warning"
        except _Stop as e:
            st = "stopped"
            msg = ("Stopped on request; the best values found are kept." if e.by_request
                   else f"Stopped after {setup['max_seconds']:g} s; the best values found are kept.")
        if best["z"] is not None:
            xcur[idx] = best["z"]
        return best["z"] is not None, st, msg

    parts = None
    if goal in ("min", "max"):
        terms = _sum_terms(board, oc, ovid)
        if terms:
            parts = _independent_parts(board, terms, setup["constraints"], blocks, span, xcur, plan, write,
                                       counters, lo, hi)
    status, message, found_any = "ok", "", False
    try:
        if parts:
            notes = []
            for k, (nodes, idx, cons) in enumerate(parts):
                found, st, msg = optimise(nodes, idx, cons, f" part {k + 1} of {len(parts)}")
                found_any |= found
                if st != "ok" and status != "stopped":
                    status = st
                if st != "ok":
                    names = ", ".join(_target_name(board, t) for t in nodes)
                    notes.append(f"{names}: {msg}")
                if st == "stopped":
                    break
            message = (f"“{oname}” is a sum of {len(parts)} parts that depend on different variables, so each "
                       "part was solved on its own. " + " ".join(notes)).strip()
        else:
            found_any, status, message = optimise([("v", oc.id, ovid)], np.arange(n), setup["constraints"], "")
    finally:
        for c, *_ in blocks:
            c.edited = originals[c.id]
            board.mark_dirty(c.id)

    if not found_any:
        board.recompute()
        raise SolverError(f"No values were found where “{oname}” could be computed"
                          + (" and the constraints hold." if setup["constraints"] else ".")
                          + " Try other starting values or bounds.")
    state = {"evals": counters["evals"], "best_x": xcur}
    best_x = state["best_x"]
    if not log:
        written.clear()   # the tables were restored above: write the best values whatever was tried last
        write(best_x, plan([("v", oc.id, ovid)])[0], {c.id: {("b", c.id)} | {nd for nd in board.node_order()
                                                                         if ("b", c.id) in board.node_ancestors(nd)}
                                                       for c, *_ in blocks})
        for c, *_ in blocks:
            board.mark_dirty(c.id)
        board.recompute()
        return {"status": status, "message": message, "after": _json_num(_read(board, oc.id, ovid)),
                "evaluations": state["evals"]}
    # write the best values as ordinary edits (one per table)
    i = 0
    changed = []
    for c, cols, names, rows in blocks:
        vals = []
        for _ in names:
            vals.append([float(v) for v in best_x[i:i + len(rows)]])
            i += len(rows)
        block = [list(r) for r in zip(*vals)]
        board._raw_block(c, rows, cols, block)
        changed.append({"card": c.id, "name": c.name,
                        "columns": {name: col_vals for name, col_vals in zip(names, vals)}})
    board.recompute(only_upto=oc.id)
    after = _read(board, oc.id, ovid)
    return {"status": status, "message": message, "before": _json_num(before), "after": _json_num(after),
            "evaluations": state["evals"], "seconds": round(time.perf_counter() - t0, 2), "changed": changed,
            "objective": oname}


def _rows_read(board, nd: tuple, cid: str):
    """The rows of table `cid` that node `nd` reads, when its formulas name them all
    literally (t[k]@{sample 3}); None when it may read any row."""
    c = board.cards.get(nd[1])
    if nd[0] == "f":
        asts = [f.get("ast") for f in c.formulas if f["col"] == nd[2]]
    elif nd[0] == "v":
        asts = [c.value(nd[2]).get("ast")]
    elif nd[0] == "ct":
        asts = board._calc_group_asts(c, board._calc_group(c, nd[2]))
    else:
        return None
    rows: set = set()
    whole = False

    def go(n: dict) -> None:
        nonlocal whole
        if whole:
            return
        t = n.get("t")
        if t == "at" and n.get("card") == cid:
            if "row" in n:
                rows.add(n["row"])
                return
            whole = True
            return
        if t == "tcol" and n.get("card") == cid:
            whole = True
            return
        for k in ("a", "b"):
            if k in n:
                go(n[k])
        for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
            go(x)

    for ast in asts:
        if ast:
            go(ast)
    return None if whole else rows


def _sum_terms(board, oc, ovid: str) -> list[tuple] | None:
    """The terms an objective adds up, when it is a plain sum: calc values (a + b + c),
    cells of a calc table (t[error]@A + t[error]@B) and whole calc-table columns
    (SUM(t[error]), one term per row). Terms are ("v", card, value id) or
    ("cell", card, row, column id)."""
    from .board import TableCard
    terms: list[tuple] = []

    def calc_col(n: dict):
        c = board.cards.get(n.get("card"))
        return c if n.get("t") == "tcol" and isinstance(c, TableCard) and c.calc and c.df is not None else None

    def flat(nd: dict) -> bool:
        t = nd["t"]
        if t == "paren":
            return flat(nd["a"])
        if t == "bin" and nd["op"] == "+":
            return flat(nd["a"]) and flat(nd["b"])
        if t == "val":
            terms.append(("v", nd["card"], nd["vid"]))
            return True
        if t == "at" and "row" in nd and calc_col(nd["a"]) is not None:
            terms.append(("cell", nd["card"], nd["row"], nd["a"]["id"]))
            return True
        if t == "call" and nd["f"] == "SUM" and len(nd["args"]) == 1 and not nd.get("kw"):
            c = calc_col(nd["args"][0])
            if c is None:
                return False
            terms.extend(("cell", c.id, r, nd["args"][0]["id"]) for r in c.edited.index)
            return True
        return False

    ast = oc.value(ovid).get("ast")
    if not ast or not flat(ast):
        return None
    terms = list(dict.fromkeys(terms))
    return terms if len(terms) >= 2 else None


def _target_node(board, t: tuple) -> tuple:
    return board._col_node(t[1], t[3]) if t[0] == "cell" else t


def _read_target(board, t: tuple) -> float:
    if t[0] == "v":
        return _read(board, t[1], t[2])
    c = board.cards[t[1]]
    try:
        return float(c.df.at[t[2], c.cols.name(t[3])])
    except (TypeError, ValueError, KeyError):
        return math.nan


def _target_name(board, t: tuple) -> str:
    c = board.cards[t[1]]
    if t[0] == "v":
        return c.value(t[2])["name"]
    rn = c.calc["rownames"]
    return f"{c.name}[{c.cols.name(t[3])}]@{c.df.at[t[2], c.cols.name(rn)]}"


def _independent_parts(board, terms, constraints, blocks, span, xcur, plan, write, counters, lo, hi):
    """When the objective is a plain sum of calc values and its variables fall into groups
    that each move different terms (and constraints), optimising each group for its own
    terms gives the same answer, faster and more reliably: a kink in one term (a square
    root reaching zero, say) no longer stalls the search for the others.

    Variables are grouped by table row: the cells of one row (one sample's parameters, say)
    stay together. A table that feeds a single term or constraint belongs to it whole;
    for a table that feeds several (a calc table of parameters, one row per sample) each
    cell is nudged once to see which terms and constraints it moves.

    Returns [(term nodes, variable positions, constraints)], or None when everything is
    linked (one part)."""
    targets = list(terms) + [("v", k["card"], k["value"]) for k in constraints]
    nodes = [_target_node(board, t) for t in targets]
    anc = [board.node_ancestors(nd) | {nd} for nd in nodes]

    # groups of variable positions, each with the targets it moves
    groups: list[tuple[np.ndarray, set[int]]] = []
    probe: list[tuple[np.ndarray, set[int]]] = []    # groups linked to several targets
    for c, _cols, names, rows in blocks:
        a, _b = span[c.id]
        linked = {i for i, an in enumerate(anc) if ("b", c.id) in an}
        nrow, ncol = len(rows), len(names)
        for r in range(nrow):
            idx = np.array([a + j * nrow + r for j in range(ncol)])
            (probe if len(linked) > 1 else groups).append((idx, set(linked)))
    if probe:
        order, downstream = plan(nodes)

        def read_all(x):
            write(x, order, downstream)
            counters["evals"] += 1
            return np.array([_read_target(board, t) for t in targets])

        base = read_all(xcur)
        for idx, linked in probe:
            moved: set[int] = set()
            for i in idx:
                x = xcur.copy()
                h = 1e-4 * max(abs(x[i]), 1.0)
                if hi[i] is not None and x[i] + h > hi[i]:
                    h = -h
                x[i] += h
                got = read_all(x)
                moved |= {t for t in linked
                          if not (got[t] == base[t] or (np.isnan(got[t]) and np.isnan(base[t])))}
            groups.append((idx, moved or linked))     # moved nothing: keep every structural link
        write(xcur, order, downstream)

    # union-find over targets: a group joins every target it moves
    parent = list(range(len(targets)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for _idx, linked in groups:
        ls = sorted(linked)
        for t in ls[1:]:
            parent[find(t)] = find(ls[0])
    comps: dict[int, dict] = {}
    for t in range(len(targets)):
        comps.setdefault(find(t), {"terms": [], "cons": [], "idx": []})
    for t in range(len(terms)):
        comps[find(t)]["terms"].append(terms[t])
    for j, k in enumerate(constraints):
        comps[find(len(terms) + j)]["cons"].append(k)
    for idx, linked in groups:
        if linked:
            comps[find(min(linked))]["idx"].append(idx)
    parts = [(cp["terms"], np.sort(np.concatenate(cp["idx"])), cp["cons"]) for cp in comps.values() if cp["idx"]]
    if len(parts) < 2 or any(not terms_ for terms_, _, _ in parts):
        return None      # one part, or a constraint whose variables move no term
    return parts


def _read(board, cid: str, vid: str) -> float:
    v = board.cards[cid].value(vid)
    raw = v.get("_raw")
    if v.get("error") or raw is None:
        return math.nan
    try:
        return float(raw)
    except (TypeError, ValueError):
        return math.nan


def _score(obj: float, goal: str, target: float | None) -> float:
    if not math.isfinite(obj):
        return math.inf
    if goal == "min":
        return obj
    if goal == "max":
        return -obj
    return (obj - target) ** 2


def _satisfied(k: dict, v: float, tol: float = 1e-6) -> bool:
    if not math.isfinite(v):
        return False
    scale = tol * max(1.0, abs(k["rhs"]))
    if k["op"] == "<=":
        return v <= k["rhs"] + scale
    if k["op"] == ">=":
        return v >= k["rhs"] - scale
    return abs(v - k["rhs"]) <= max(scale, 1e-4 * max(1.0, abs(k["rhs"])))


def _json_num(x: float):
    return x if math.isfinite(x) else None


def _message(res) -> str:
    m = getattr(res, "message", "")
    if isinstance(m, bytes):
        m = m.decode()
    return str(m)


def _minimize(fun, values_at, x0, lo, hi, setup):
    from scipy import optimize

    bounds = [(a, b) for a, b in zip(lo, hi)]
    has_bounds = any(a is not None or b is not None for a, b in bounds)
    method = setup["method"]
    cons_spec = setup["constraints"]

    def cons_fun(j):
        k = cons_spec[j]

        def g(x):
            _, cons = values_at(np.asarray(x, dtype="float64"))
            v = cons[j]
            if not math.isfinite(v):
                return -1e30
            return (k["rhs"] - v) if k["op"] == "<=" else (v - k["rhs"])
        return g

    constraints = [{"type": "eq" if k["op"] == "=" else "ineq", "fun": cons_fun(j)} for j, k in enumerate(cons_spec)]
    if method == "auto":
        method = "slsqp" if constraints else "lbfgsb"
    if constraints and method not in ("slsqp", "evolution"):
        method = "slsqp"
    scale = np.maximum(np.abs(x0), 1e-3)
    if method == "lbfgsb":
        opts = {"maxiter": 2000, "ftol": 1e-12, "gtol": 1e-9}
        res = optimize.minimize(fun, x0, method="L-BFGS-B", bounds=bounds if has_bounds else None, options=opts)
        # with numerical gradients L-BFGS-B can stop early when its curvature estimate is
        # poor (a fit started far from the data); starting again from where it stopped
        # resets that estimate, and costs little once the point is a real minimum
        for _ in range(5):
            if not (res.success and math.isfinite(res.fun)):
                break
            again = optimize.minimize(fun, res.x, method="L-BFGS-B", bounds=bounds if has_bounds else None,
                                      options=opts)
            if not (math.isfinite(again.fun) and again.fun < res.fun - 1e-12 * max(1.0, abs(res.fun))):
                break
            res = again
        if not res.success or not math.isfinite(res.fun):
            # rough surfaces (or a start where the objective cannot be computed): try a
            # derivative-free method from the better of the two points
            start = res.x if math.isfinite(res.fun) else x0
            res2 = optimize.minimize(fun, start, method="Powell", bounds=bounds if has_bounds else None,
                                     options={"maxiter": 20000, "maxfev": 600 * len(x0) + 400,
                                              "xtol": 1e-10, "ftol": 1e-12})
            if res2.fun <= res.fun:
                res = res2
        return res
    if method == "neldermead":
        return optimize.minimize(fun, x0, method="Nelder-Mead", bounds=bounds if has_bounds else None,
                                 options={"maxiter": 20000, "xatol": 1e-10, "fatol": 1e-12, "adaptive": len(x0) > 4,
                                          "initial_simplex": _simplex(x0, scale, lo, hi)})
    if method == "powell":
        return optimize.minimize(fun, x0, method="Powell", bounds=bounds if has_bounds else None,
                                 options={"maxiter": 20000, "xtol": 1e-10, "ftol": 1e-12})
    if method == "slsqp":
        return optimize.minimize(fun, x0, method="SLSQP", bounds=bounds if has_bounds else None,
                                 constraints=constraints, options={"maxiter": 1000, "ftol": 1e-12})
    # evolution: global search inside finite bounds, then polish
    if any(a is None or b is None for a, b in bounds):
        raise SolverError("The evolutionary method searches inside the bounds: give every variable a lower "
                          "and an upper bound.")
    nlc = []
    if constraints:
        for j, k in enumerate(cons_spec):
            g = cons_fun(j)
            nlc.append(optimize.NonlinearConstraint(g, 0, 0 if k["op"] == "=" else np.inf))
    return optimize.differential_evolution(fun, bounds, x0=np.clip(x0, [b[0] for b in bounds], [b[1] for b in bounds]),
                                           constraints=nlc or (), tol=1e-10, maxiter=1000, polish=True, seed=1)


def _simplex(x0, scale, lo, hi):
    pts = [x0.copy()]
    for i in range(len(x0)):
        p = x0.copy()
        step = 0.1 * scale[i]
        p[i] += step
        if hi[i] is not None and p[i] > hi[i]:
            p[i] = x0[i] - step
        pts.append(p)
    return np.array(pts)
