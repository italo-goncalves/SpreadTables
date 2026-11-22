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


def run(board, setup: dict) -> dict:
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
            cur = pd.to_numeric(c.edited[name], errors="coerce").to_numpy(dtype="float64", na_value=np.nan)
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
    state = {"evals": 0, "best": None, "best_x": None, "last_report": 0.0, "cache": {}}

    def values_at(x: np.ndarray) -> tuple[float, list[float]]:
        key = x.tobytes()
        if key in state["cache"]:
            return state["cache"][key]
        if time.perf_counter() > deadline:
            raise _Stop()
        i = 0
        for c, _cols, names, rows in blocks:
            df = originals[c.id].copy(deep=False)
            for name in names:
                df[name] = pd.Series(np.asarray(x[i:i + len(rows)], dtype="float64"), index=df.index)
                i += len(rows)
            c.edited = df
            board.mark_dirty(c.id)
        board.recompute(only_upto=oc.id)
        for k in setup["constraints"]:
            board.ensure_fresh(k["card"])
        obj = _read(board, oc.id, ovid)
        cons = [_read(board, k["card"], k["value"]) for k in setup["constraints"]]
        state["evals"] += 1
        out = (obj, cons)
        if len(state["cache"]) > 20000:
            state["cache"].clear()
        state["cache"][key] = out
        ok = math.isfinite(obj) and all(_satisfied(k, v) for k, v in zip(setup["constraints"], cons))
        if ok and (state["best"] is None or _score(obj, goal, target) < _score(state["best"], goal, target)):
            state["best"], state["best_x"] = obj, x.copy()
        now = time.perf_counter()
        if now - state["last_report"] > 0.25:
            state["last_report"] = now
            best = "…" if state["best"] is None else f"{state['best']:.6g}"
            board.on_progress(oc.id, f"Solving: {state['evals']} tries, {oname} = {best}")
        return out

    def fun(x):
        obj, _ = values_at(np.asarray(x, dtype="float64"))
        s = _score(obj, goal, target)
        return s if math.isfinite(s) else 1e30

    before = _read(board, oc.id, ovid)
    status, message = "ok", ""
    try:
        res = _minimize(fun, values_at, np.array(x0, dtype="float64"), lo, hi, setup)
        message = _message(res)
        if not getattr(res, "success", True):
            status = "warning"
    except _Stop:
        status, message = "stopped", f"Stopped after {setup['max_seconds']:g} s; the best values found are kept."
    finally:
        for c, *_ in blocks:
            c.edited = originals[c.id]
            board.mark_dirty(c.id)

    if state["best_x"] is None:
        board.recompute()
        raise SolverError(f"No values were found where “{oname}” could be computed"
                          + (" and the constraints hold." if setup["constraints"] else ".")
                          + " Try other starting values or bounds.")
    best_x = state["best_x"]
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
                                     options={"maxiter": 20000, "xtol": 1e-10, "ftol": 1e-12})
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
