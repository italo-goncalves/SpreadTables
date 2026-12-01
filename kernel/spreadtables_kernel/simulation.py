"""Simulations (SPEC 17.7, docs/adr/0003).

A Simulation runs part of the board once per row of its Driver table: it sets its inputs
from that row (a parameter cell, or a table swapped for a seeded resample of itself),
recomputes only the formulas between the inputs and the outputs (optionally running a saved
solver setup first, unrecorded), and records the output calc values. The results are a
table, one row per run, kept with the board; a Simulation runs only when asked, can be
stopped between runs, and keeps the runs it finished.
"""

from __future__ import annotations

import time
from typing import Callable

import numpy as np
import pandas as pd

from . import edits as E
from . import helpers as H
from . import names as N


class SimulationError(Exception):
    pass


def plan(board, tables: list[str], outputs: list[tuple]) -> tuple[list[tuple], set[tuple]]:
    """(the nodes to recompute on each run, in order; the input tables' own nodes)."""
    starts = {("b", t) for t in tables}
    needed = set(outputs)
    for o in outputs:
        needed |= board.node_ancestors(o)
    order = [nd for nd in board.node_order() if nd in needed and nd[0] != "card"
             and (nd in starts or starts & board.node_ancestors(nd))]
    return order, starts


def output_columns(board, recipe: dict) -> list[str]:
    names = []
    for o in recipe.get("record", []):
        c = board.cards.get(o["card"])
        try:
            names.append(c.value(o["value"])["name"])
        except Exception:  # noqa: BLE001 - a value deleted since
            names.append(o.get("name") or o["value"])
    return names


def input_columns(recipe: dict) -> list[str]:
    return list(dict.fromkeys(i["from"] for i in recipe.get("set", []) if i.get("from")))


def run(board, card, should_stop: Callable[[], bool], progress: Callable[[str], None]) -> dict:
    from . import solver as SV
    r = card.origin["recipe"]
    driver = board.table(r["inputs"][0])
    ddf = driver.df.reset_index(drop=True)
    sets = r.get("set", [])
    record = r.get("record", [])
    if not sets:
        raise SimulationError("Choose at least one input to change on each run.")
    if not record:
        raise SimulationError("Choose at least one calc value to record on each run.")
    for i in sets:
        if i.get("from") and i["from"] not in ddf.columns:
            raise SimulationError(f"The driver table has no column {N.quote_column(i['from'])}.")
    tables = list(dict.fromkeys(i["card"] for i in sets))
    for t in tables:
        tc = board.table(t)
        if tc.derived:
            raise SimulationError(f"“{tc.name}” is computed from other tables; a Simulation changes tables you "
                                  "type into (parameters, or data to resample).")
        board._bring_edits_up_to_date(tc)
    outputs = [("v", o["card"], o["value"]) for o in record]
    setup = board.solvers.get(r["solver"]) if r.get("solver") else None
    if r.get("solver") and setup is None:
        raise SimulationError("The solver setup this Simulation runs no longer exists.")
    order, starts = plan(board, tables, outputs)
    # the solver's own tables too: each run starts from the same values, and all are put back
    solved = list(dict.fromkeys(v["card"] for v in (setup or {}).get("variables", []) if v["card"] in board.cards))
    for t in solved:
        board._bring_edits_up_to_date(board.cards[t])
    originals = {t: board.cards[t].edited for t in dict.fromkeys([*tables, *solved])}
    rows: list[dict] = []
    partial = False
    t0 = time.perf_counter()
    last = 0.0
    try:
        for i in range(len(ddf)):
            if should_stop():
                partial = True
                break
            row = ddf.iloc[i]
            for t in solved:
                board.cards[t].edited = originals[t]
            for inp in sets:
                t = board.cards[inp["card"]]
                base = originals[t.id]
                if inp["kind"] == "cell":
                    df = base.copy(deep=False)
                    name = t.edited_cols.name(inp["col"])
                    label = inp.get("row") if inp.get("row") is not None else df.index[0]
                    col = df[name].astype("float64") if E.kind_of(df[name]) in ("int", "float") else df[name].copy()
                    col.at[label] = row[inp["from"]]
                    df[name] = col
                    t.edited = df
                elif inp["kind"] == "resample":
                    rep = int(row[inp["from"]]) if inp.get("from") else i
                    rng = np.random.default_rng(int(inp.get("seed", 0)) + rep)
                    df = H.resample_rows(base, len(base), rng, by=inp.get("by"), block=inp.get("block"))
                    df.index = base.index[: len(df)]
                    t.edited = df
                else:
                    raise SimulationError(f"Unknown input {inp['kind']}.")
            for nd in order:
                board._compute_node(nd)
            if setup is not None:
                SV.run(board, SV.clean_setup(board, setup), log=False)
                for nd in order:
                    if nd not in starts:
                        board._compute_node(nd)
            out = {f: row[f] for f in input_columns(r)}
            for o, name in zip(record, output_columns(board, r)):
                v = board.cards[o["card"]].value(o["value"])
                out[name] = v.get("_raw") if v.get("error") is None else np.nan
            rows.append(out)
            now = time.perf_counter()
            if now - last > 0.25:
                progress(f"Run {i + 1:,} of {len(ddf):,}")
                last = now
    finally:
        for t, base in originals.items():
            board.cards[t].edited = base
            board.mark_dirty(t)
    cols = input_columns(r) + output_columns(board, r)
    result = pd.DataFrame(rows, columns=cols)
    for c in result.columns:
        result[c] = H.tidy(result[c].tolist(), result.index)
    return {"result": result, "partial": partial, "runs": len(rows), "of": len(ddf),
            "seconds": round(time.perf_counter() - t0, 2), "when": time.strftime("%Y-%m-%d %H:%M")}


def watched(recipe: dict) -> list[str]:
    """The cards whose change makes a Simulation's results out of date."""
    return list(dict.fromkeys([*recipe.get("inputs", []), *(i["card"] for i in recipe.get("set", [])),
                               *(o["card"] for o in recipe.get("record", []))]))
