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
    pass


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
        """Only the formulas between the variables and the targets run on each try, and only
        those downstream of the tables whose values changed (a numerical gradient changes
        one cell at a time)."""
        needed = set(targets)
        for tn in targets:
            needed |= board.node_ancestors(tn)
        order = [nd for nd in board.node_order() if nd in needed and nd[0] != "card"]
        downstream = {}
        for c, *_ in blocks:
            src = ("b", c.id)
            downstream[c.id] = {nd for nd in needed if nd == src or src in board.node_ancestors(nd)}
        return order, downstream

    def write(x: np.ndarray, order, downstream) -> None:
        todo: set = set()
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
            todo |= downstream[c.id]
        for nd in order:
            if nd in todo:
                board._compute_node(nd)

    def optimise(obj_node: tuple, part_tables: list[str], constraints: list[dict], label: str):
        """Optimise the cells of `part_tables` for one objective; updates xcur with the best
        values. Returns (found, status, message)."""
        ocard, ovalue = obj_node[1], obj_node[2]
        vname = board.cards[ocard].value(ovalue)["name"]
        order, downstream = plan([obj_node] + [("v", k["card"], k["value"]) for k in constraints])
        idx = np.concatenate([np.arange(*span[t]) for t in part_tables])
        cache: dict = {}
        best = {"obj": None, "z": None}

        def values_at(z: np.ndarray) -> tuple[float, list[float]]:
            key = z.tobytes()
            if key in cache:
                return cache[key]
            if time.perf_counter() > deadline:
                raise _Stop()
            x = xcur.copy()
            x[idx] = z
            write(x, order, downstream)
            obj = _read(board, ocard, ovalue)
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
        except _Stop:
            st, msg = "stopped", f"Stopped after {setup['max_seconds']:g} s; the best values found are kept."
        if best["z"] is not None:
            xcur[idx] = best["z"]
        return best["z"] is not None, st, msg

    parts = None
    if goal in ("min", "max") and not setup["constraints"]:
        parts = _independent_parts(board, oc, ovid, list(tables))
    status, message, found_any = "ok", "", False
    try:
        if parts:
            notes = []
            for k, (node, part_tables) in enumerate(parts):
                found, st, msg = optimise(node, part_tables, [], f" {k + 1}/{len(parts)}")
                found_any |= found
                if st != "ok" and status != "stopped":
                    status = st
                if st != "ok":
                    notes.append(f"{board.cards[node[1]].value(node[2])['name']}: {msg}")
                if st == "stopped":
                    break
            message = (f"“{oname}” is a sum of {len(parts)} parts that depend on different tables, so each part "
                       "was solved on its own. " + " ".join(notes)).strip()
        else:
            found_any, status, message = optimise(("v", oc.id, ovid), list(tables), setup["constraints"], "")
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


def _independent_parts(board, oc, ovid: str, var_tables: list[str]):
    """When the objective is a plain sum of calc values (a + b + c) and each variable table
    feeds only one of them, minimising (or maximising) each term on its own gives the same
    answer, faster and more reliably: a kink in one term (a square root reaching zero, say)
    no longer stalls the search for the others. Returns [(value node, [tables])] or None."""
    ast = oc.value(ovid).get("ast")
    terms: list[dict] = []

    def flat(n: dict) -> bool:
        if n["t"] == "paren":
            return flat(n["a"])
        if n["t"] == "bin" and n["op"] == "+":
            return flat(n["a"]) and flat(n["b"])
        if n["t"] == "val":
            terms.append(n)
            return True
        return False

    if not ast or not flat(ast) or len(terms) < 2:
        return None
    parts, seen = [], set()
    for term in terms:
        node = ("v", term["card"], term["vid"])
        anc = board.node_ancestors(node)
        tabs = [t for t in var_tables if ("b", t) in anc]
        if set(tabs) & seen:
            return None
        seen |= set(tabs)
        if tabs:
            parts.append((node, tabs))
    if seen != set(var_tables) or len(parts) < 2:
        return None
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
        res = optimize.minimize(fun, x0, method="L-BFGS-B", bounds=bounds if has_bounds else None,
                                options={"maxiter": 2000, "ftol": 1e-12, "gtol": 1e-9})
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
