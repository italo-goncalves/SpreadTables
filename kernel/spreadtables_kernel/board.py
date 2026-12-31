"""The board: cards, lineage DAG, recompute, commands and undo (SPEC sections 4 and 6)."""

from __future__ import annotations

import copy
import json
import os
import re
import time
import uuid
from typing import Any, Callable

import numpy as np
import pandas as pd

from . import calctable as CT
from . import cleaning as CL
from . import sampling as SA
from . import simulation as SIM
from . import edits as E
from . import formula as F
from . import names as N
from . import recipes as R
from .edits import Columns


class CommandError(Exception):
    pass


class Stopped(CommandError):
    """The person asked to stop; raised inside a command, so the board is rolled back."""
    pass


DEFAULT_TABLE_SIZE = (560, 380)
DEFAULT_PLOT_SIZE = (520, 380)
PCA_PLOT_SIZE = (680, 600)
DEFAULT_CALC_SIZE = (360, 240)
DEFAULT_TEXT_SIZE = (420, 300)
MAX_TEXT_CHARS = 200_000

_FUNC_NAME_RE = re.compile(r"^[^\W\d]\w*$", re.UNICODE)
BLANK_DTYPES = {"text": "str", "float": "float64", "int": "Int64", "bool": "boolean", "date": "datetime64[ns]"}


# =============================================================================
# Cards
# =============================================================================

def _row_filter_list(view: dict) -> list[dict]:
    return [view["rows"]] if view.get("rows") else []


class Card:
    kind = "card"

    def __init__(self, cid: str, name: str, x: float = 0, y: float = 0, w: float = 0, h: float = 0):
        self.id = cid
        self.name = name
        self.x, self.y, self.w, self.h = x, y, w, h
        self.version = 0
        self.error: str | None = None

    # persistent state (no data frames except by reference under "_" keys)
    def state(self) -> dict:
        return {"kind": self.kind, "id": self.id, "name": self.name, "x": self.x, "y": self.y,
                "w": self.w, "h": self.h}

    def load(self, st: dict) -> None:
        self.name = st["name"]
        self.x, self.y, self.w, self.h = st["x"], st["y"], st["w"], st["h"]

    def deps(self) -> set[str]:
        return set()


class TableCard(Card):
    kind = "table"

    def __init__(self, cid: str, name: str, **kw):
        super().__init__(cid, name, **kw)
        self.origin: dict = {"type": "source"}
        self.base: pd.DataFrame | None = None       # source data, index named _row
        self.base_cols: Columns = Columns([])
        self.edits: list[dict] = []
        self.next_row = 0
        self.next_col = 0
        self.next_edit = 0
        self.formulas: list[dict] = []                # {"col","name","ast","text","error"}
        self.view: dict = {"sort": [], "filters": {}, "formats": [], "widths": {}}
        self.frozen = False
        self.colids: dict[str, str] = {}             # derived: output name -> id
        self.renames: dict[str, str] = {}            # derived: col id -> new name
        self.src_names: list[dict[str, str]] = []    # derived: per input, col id -> name when last computed
        self.import_changes: list[str] = []
        # a calc table: {"rownames": col id, "cells": [{"row", "col", "ast", "text"} | {"row", "col", "value"}]}
        self.calc: dict | None = None
        # validation rules of columns you type into: col id -> {"values", "min", "max", "required"}
        self.rules: dict[str, dict] = {}
        # a Simulation's last results: {"result": DataFrame, "partial", "runs", "of", "seconds",
        # "when", "versions"} (versions of the cards it watched, to tell when it is out of date)
        self.sim: dict | None = None
        self.cell_errors: dict[tuple, str] = {}
        self.calc_order: list[tuple] = []
        # caches
        self.edited: pd.DataFrame | None = None       # base + edits (source) / recipe result (derived)
        self.edited_cols: Columns = Columns([])
        self.edited_log: list[int] = []               # edit ids applied in `edited`
        self.df: pd.DataFrame | None = None           # final, with formula columns
        self.cols: Columns = Columns([])
        self.recipe_code: list[str] = []
        self.helpers_used: set[str] = set()
        self._pos_cache: tuple | None = None
        self._mask_cache: tuple | None = None
        self.row_filter_error: str | None = None
        self._find: dict | None = None               # Find results for the current query (not saved)
        self._touched: set | None = set()
        self.fmt_cache: dict = {}
        self.summary_cache: tuple | None = None

    @property
    def derived(self) -> bool:
        return self.origin["type"] == "derived"

    def follow_renames(self, moves: dict[str, str], present: set[str]) -> None:
        """Source columns got new names: the derived columns named after them keep their ids, so
        plots, formulas and filters still find them. `moves`: old output name -> new one."""
        moves = {o: n for o, n in moves.items() if n in present}
        # a name still in the result belongs to another column, unless that one took it over (a swap)
        moves = {o: n for o, n in moves.items() if o not in present or o in moves.values()}
        ids = {n: self.colids.pop(o) for o, n in moves.items() if o in self.colids}
        self.colids.update(ids)

    def new_col_id(self) -> str:
        self.next_col += 1
        return f"k{self.next_col}"

    def state(self) -> dict:
        st = super().state()
        st.update(origin=copy.deepcopy(self.origin), base_cols=self.base_cols.to_json(),
                  edits=[E.public(e) for e in self.edits], next_row=self.next_row, next_col=self.next_col,
                  next_edit=self.next_edit,
                  formulas=[{k: v for k, v in f.items() if k != "error"} for f in self.formulas],
                  view=copy.deepcopy(self.view), frozen=self.frozen, colids=dict(self.colids),
                  renames=dict(self.renames), src_names=copy.deepcopy(self.src_names), import_changes=list(self.import_changes),
                  calc=copy.deepcopy(self.calc), rules=copy.deepcopy(self.rules),
                  sim_info={k: v for k, v in self.sim.items() if k != "result"} if self.sim else None)
        st["_base"] = self.base
        st["_sim"] = self.sim["result"] if self.sim else None
        st["_edits"] = list(self.edits)   # keep in-memory "_prev" data for undo
        return st

    def load(self, st: dict) -> None:
        super().load(st)
        self.origin = copy.deepcopy(st["origin"])
        self.base_cols = Columns([tuple(p) for p in st["base_cols"]])
        self.edits = list(st.get("_edits") or [dict(e) for e in st["edits"]])
        self.next_row, self.next_col = st["next_row"], st["next_col"]
        self.next_edit = st.get("next_edit", len(self.edits))
        self.formulas = [dict(f) for f in st["formulas"]]
        self.view = copy.deepcopy(st["view"])
        self.frozen = st["frozen"]
        self.colids = dict(st["colids"])
        self.renames = dict(st.get("renames", {}))
        self.src_names = copy.deepcopy(st.get("src_names", []))
        self.import_changes = list(st.get("import_changes", []))
        self.calc = copy.deepcopy(st.get("calc"))
        self.rules = copy.deepcopy(st.get("rules") or {})
        info = st.get("sim_info")
        self.sim = {**info, "result": st.get("_sim")} if info and st.get("_sim") is not None else None
        if "_base" in st:
            self.base = st["_base"]

    def deps(self) -> set[str]:
        d = set(self.origin.get("recipe", {}).get("inputs", [])) if self.derived else set()
        for f in self.formulas:
            if f.get("ast"):
                d |= F.references(f["ast"])[1]
        for r in self.view.get("formats", []) + _row_filter_list(self.view):
            if r.get("ast"):
                d |= F.references(r["ast"])[1]
        if self.derived and self.origin["recipe"].get("rows", {}).get("ast"):
            d |= F.references(self.origin["recipe"]["rows"]["ast"])[1]
        for st in self.clean_steps() + self.sample_columns():
            if st.get("ast"):
                d |= F.references(st["ast"])[1]
        for ov in self.overrides():
            if ov.get("ast"):
                d |= F.references(ov["ast"])[1]
        if self.derived and self.origin["recipe"].get("op") == "simulate":
            d |= set(SIM.watched(self.origin["recipe"]))
        d.discard(self.id)
        return d

    def sample_columns(self) -> list[dict]:
        """The columns of a Sample table (empty for any other table)."""
        if self.derived and self.origin["recipe"].get("op") == "sample":
            return self.origin["recipe"].setdefault("columns", [])
        return []

    def clean_steps(self) -> list[dict]:
        """The steps of a Cleaned table (empty for any other table)."""
        if self.derived and self.origin["recipe"].get("op") == "clean":
            return self.origin["recipe"].setdefault("steps", [])
        return []

    def overrides(self) -> list[dict]:
        return self.calc["cells"] if self.calc else []

    def override(self, row: int, col: str) -> dict | None:
        return next((o for o in self.overrides() if o["row"] == row and o["col"] == col), None)

    def kind_of(self, cid: str) -> str:
        return E.kind_of(self.df[self.cols.name(cid)])

    def is_formula(self, cid: str) -> bool:
        return any(f["col"] == cid for f in self.formulas)


class PlotCard(Card):
    kind = "plot"

    def __init__(self, cid: str, name: str, **kw):
        super().__init__(cid, name, **kw)
        self.input: str | None = None
        self.spec: dict = {"mark": "point", "x": None, "y": [], "color": None, "size": None, "agg": "none",
                           "bins": 20}

    def state(self) -> dict:
        st = super().state()
        st.update(input=self.input, spec=copy.deepcopy(self.spec))
        return st

    def load(self, st: dict) -> None:
        super().load(st)
        self.input = st["input"]
        self.spec = copy.deepcopy(st["spec"])

    def deps(self) -> set[str]:
        return {self.input} if self.input else set()


class CalcCard(Card):
    kind = "calc"

    def __init__(self, cid: str, name: str, **kw):
        super().__init__(cid, name, **kw)
        self.values: list[dict] = []    # {"id","name","ast","text"} + runtime "value","error"
        self.next_value = 0

    def state(self) -> dict:
        st = super().state()
        st.update(values=[{k: v for k, v in val.items() if k not in ("value", "error") and not k.startswith("_")}
                          for val in self.values], next_value=self.next_value)
        return st

    def load(self, st: dict) -> None:
        super().load(st)
        old = {v["id"]: v for v in self.values}
        self.values = []
        for v in st["values"]:
            nv = dict(v)
            if v["id"] in old:
                for k in ("value", "error", "_raw"):
                    if k in old[v["id"]]:
                        nv[k] = old[v["id"]][k]
            self.values.append(nv)
        self.next_value = st["next_value"]

    def deps(self) -> set[str]:
        d: set[str] = set()
        for v in self.values:
            if v.get("ast"):
                d |= F.references(v["ast"])[1]
        d.discard(self.id)
        return d

    def value(self, vid: str) -> dict:
        for v in self.values:
            if v["id"] == vid:
                return v
        raise CommandError("That value no longer exists.")


class TileCard(Card):
    """A calc value shown as a large number (SPEC 17.5)."""
    kind = "tile"

    def __init__(self, cid: str, name: str, **kw):
        super().__init__(cid, name, **kw)
        self.calc: str | None = None
        self.value: str | None = None
        self.fmt: dict = {}

    def state(self) -> dict:
        st = super().state()
        st.update(calc=self.calc, value=self.value, fmt=dict(self.fmt))
        return st

    def load(self, st: dict) -> None:
        super().load(st)
        self.calc, self.value, self.fmt = st.get("calc"), st.get("value"), dict(st.get("fmt") or {})


class TextCard(Card):
    """Formatted notes on the board (SPEC 17.5)."""
    kind = "text"

    def __init__(self, cid: str, name: str, **kw):
        super().__init__(cid, name, **kw)
        self.text = ""

    def state(self) -> dict:
        st = super().state()
        st.update(text=self.text)
        return st

    def load(self, st: dict) -> None:
        super().load(st)
        self.text = st.get("text", "")


CARD_TYPES = {"table": TableCard, "plot": PlotCard, "calc": CalcCard, "tile": TileCard, "text": TextCard}


# =============================================================================
# Board
# =============================================================================

class Board:
    def __init__(self, on_progress: Callable[[str, str], None] | None = None):
        self.cards: dict[str, Card] = {}
        self.next_card = 0
        self.dirty: set[str] = set()
        self.undo_stack: list[tuple[str, dict, dict]] = []
        self.redo_stack: list[tuple[str, dict, dict]] = []
        self._tx: dict | None = None
        self._tx_after_extra: set[str] = set()
        self.on_progress = on_progress or (lambda card, label: None)
        # set from the reader thread when a stop request arrives; long runs check it between steps
        self.stop_flag = False
        self.path: str | None = None
        self.modified = False
        self.namespace_hook: Callable[[dict], None] | None = None
        self.epoch = uuid.uuid4().hex[:12]   # changes whenever a different board is loaded
        # board-level state (undo keys "@functions" and "@solvers")
        # id -> {"id","name","params","ast","text","doc","notes","next_param"}; doc is a one-line
        # description, notes a longer one in Markdown
        self.functions: dict[str, dict] = {}
        self.next_func = 0
        self.solvers: dict[str, dict] = {}     # id -> solver setup (see solver.py)
        self.next_solver = 0

    # ---- lookup --------------------------------------------------------------------

    def card(self, cid: str) -> Card:
        if cid not in self.cards:
            raise CommandError("That card no longer exists.")
        return self.cards[cid]

    def table(self, cid: str) -> TableCard:
        c = self.card(cid)
        if not isinstance(c, TableCard):
            raise CommandError(f"“{c.name}” is not a table.")
        self.ensure_fresh(cid)
        if c.df is None:
            raise CommandError(f"“{c.name}” has no data: {c.error or 'not computed yet'}.")
        return c

    def board_names(self, exclude: tuple[str, str | None] | None = None) -> list[str]:
        out = []
        for c in self.cards.values():
            if exclude and exclude == (c.id, None):
                continue
            out.append(c.name)
            if isinstance(c, CalcCard):
                out += [v["name"] for v in c.values if not (exclude and exclude == (c.id, v["id"]))]
        return out

    def new_id(self) -> str:
        self.next_card += 1
        return f"c{self.next_card}"

    def lookup_board(self, name: str):
        key = N.fold(name)
        for c in self.cards.values():
            if isinstance(c, TableCard) and N.fold(c.name) == key:
                return ("table", c.id)
            if isinstance(c, CalcCard):
                for v in c.values:
                    if N.fold(v["name"]) == key:
                        return ("value", c.id, v["id"])
        return None

    def table_col_names(self, cid: str) -> dict[str, str]:
        c = self.cards.get(cid)
        if not isinstance(c, TableCard):
            return {}
        self.ensure_fresh(cid)
        return {n: i for i, n in c.cols.pairs}

    def pynames(self) -> dict:
        """card id -> python identifier; (card id, value id) -> identifier."""
        taken: set[str] = set()
        out: dict = {}
        for c in self.cards.values():
            if isinstance(c, TableCard):
                out[c.id] = N.python_identifier(c.name, taken)
        for c in self.cards.values():
            if isinstance(c, CalcCard):
                for v in c.values:
                    out[(c.id, v["id"])] = N.python_identifier(v["name"], taken)
        return out

    def namer(self, card: TableCard | None, pyn: dict | None = None) -> F.Namer:
        pyn = pyn if pyn is not None else self.pynames()

        def tcol(cid, colid):
            c = self.cards.get(cid)
            return c.cols.name(colid) if isinstance(c, TableCard) else colid

        def value(cid, vid):
            c = self.cards.get(cid)
            return c.value(vid)["name"] if isinstance(c, CalcCard) else vid

        def coltype(cid, colid):
            c = card if cid is None else self.cards.get(cid)
            if not isinstance(c, TableCard) or c.df is None or colid not in c.cols.ids():
                return None
            f = next((f for f in c.formulas if f["col"] == colid), None)
            if f is not None and f.get("error"):
                return None
            s = c.df[c.cols.name(colid)]
            if s.dtype == object and s.isna().all():
                return None   # not computed yet
            return E.kind_of(s)

        return F.Namer(
            col=(lambda colid: card.cols.name(colid)) if card else (lambda colid: colid),
            card=lambda cid: self.cards[cid].name if cid in self.cards else cid,
            tcol=tcol, value=value,
            pyname=lambda cid: pyn.get(cid, cid),
            pyvalue=lambda cid, vid: pyn.get((cid, vid), vid),
            func=lambda fid: self.functions[fid]["name"] if fid in self.functions else "MISSING",
            fdef=lambda fid: self.functions.get(fid),
            coltype=coltype, rowname=self._row_name, rowcol=self._rowcol_name)

    def scope(self, card: TableCard | None, upto_col: str | None = None,
              own: tuple[str, str] | None = None) -> F.Scope:
        """`upto_col`: a formula column sees the columns before it (in a calc table, every
        column: cells are checked for loops one by one). `own`: (name, id) of the formula's
        own column, which PREV may name."""
        if card is None:
            cols = None
        else:
            cols = {}
            for i, n in card.cols.pairs:
                if i == upto_col and not card.calc:
                    continue   # any other column: loops are refused when the board orders its formulas
                cols[n] = i
        return F.Scope(cols=cols, board=self.lookup_board, table_cols=self.table_col_names,
                       own_card=card.id if card is not None else None, own=own, rows=self.calc_rows)

    def calc_rows(self, cid: str) -> list[tuple[int, Any]] | None:
        """[(row label, row name)] of a calc table, None for anything else."""
        c = self.cards.get(cid)
        if not isinstance(c, TableCard) or not c.calc:
            return None
        if c.edited is None:
            self._bring_edits_up_to_date(c)
        name = c.edited_cols.name(c.calc["rownames"])
        return [(int(lab), E.jsonable(v)) for lab, v in zip(c.edited.index, c.edited[name].tolist())
                if not CT.is_missing(v)]

    def _row_name(self, cid: str, label: int):
        c = self.cards.get(cid)
        if not isinstance(c, TableCard) or not c.calc or c.edited is None:
            return None
        name = c.edited_cols.name(c.calc["rownames"])
        if label not in c.edited.index:
            return None
        v = c.edited.at[label, name]
        return None if CT.is_missing(v) else E.jsonable(v)

    def _rowcol_name(self, cid: str) -> str | None:
        c = self.cards.get(cid)
        if not isinstance(c, TableCard) or not c.calc:
            return None
        return c.edited_cols.name(c.calc["rownames"])

    # ---- DAG -------------------------------------------------------------------------

    def edges(self) -> list[dict]:
        out = []
        for c in self.cards.values():
            if isinstance(c, TableCard) and c.derived:
                op = c.origin["recipe"]["op"]
                for i in c.origin["recipe"]["inputs"]:
                    out.append({"from": i, "to": c.id, "label": op.replace("_", " "), "kind": "recipe"})
            elif isinstance(c, PlotCard) and c.input:
                out.append({"from": c.input, "to": c.id, "label": c.spec.get("mark", "plot"), "kind": "plot"})
            elif isinstance(c, TileCard) and c.calc in self.cards:
                out.append({"from": c.calc, "to": c.id, "label": "tile", "kind": "plot"})
            ex = set()
            if isinstance(c, TableCard) and c.derived:
                ex = set(c.origin["recipe"]["inputs"])
            if not isinstance(c, (PlotCard, TileCard, TextCard)):
                for d in c.deps() - ex:
                    out.append({"from": d, "to": c.id, "label": "formula", "kind": "formula"})
        return out

    def topo(self) -> list[str]:
        order: list[str] = []
        state: dict[str, int] = {}

        def visit(cid: str, stack: list[str]):
            if state.get(cid) == 2:
                return
            if state.get(cid) == 1:
                names = " → ".join(self.cards[c].name for c in stack[stack.index(cid):] + [cid] if c in self.cards)
                raise CommandError(f"That would create a loop: {names}.")
            state[cid] = 1
            for d in sorted(self.cards[cid].deps()):
                if d in self.cards:
                    visit(d, stack + [cid])
            state[cid] = 2
            order.append(cid)

        for cid in self.cards:
            visit(cid, [])
        return order

    def dependents(self, cid: str) -> set[str]:
        out: set[str] = set()
        frontier = {cid}
        while frontier:
            nxt = set()
            for c in self.cards.values():
                if c.id not in out and c.deps() & frontier:
                    nxt.add(c.id)
            out |= nxt
            frontier = nxt
        return out

    def mark_dirty(self, cid: str) -> None:
        self.dirty.add(cid)
        self.dirty |= self.dependents(cid)
        for d in {cid} | self.dependents(cid):
            c = self.cards.get(d)
            if isinstance(c, TableCard):
                c._touched = None   # unknown change: the view order must be recomputed

    # ---- recompute --------------------------------------------------------------------

    def ensure_fresh(self, cid: str) -> None:
        if cid in self.dirty:
            self.recompute(only_upto=cid)

    # ---- node graph: finer than cards, so a table can use a calc value computed from it ----

    def nodes_of(self, c: Card) -> list[tuple]:
        if isinstance(c, TableCard) and c.calc:
            # one node per group of formula columns (a calc table checks loops between its
            # own cells as it computes them)
            return [("b", c.id)] + [("ct", c.id, g[0]) for g in self.calc_groups(c)] + [("card", c.id)]
        if isinstance(c, TableCard):
            return [("b", c.id)] + [("f", c.id, f["col"]) for f in c.formulas] + [("card", c.id)]
        if isinstance(c, CalcCard):
            return [("v", c.id, v["id"]) for v in c.values] + [("card", c.id)]
        return [("card", c.id)]

    def calc_groups(self, c: "TableCard") -> list[list[str]]:
        """A calc table's formula columns (a column formula or any cell of its own), grouped
        so that columns which use each other, directly or not, share a group; groups come in
        the order they can be computed. Each group starts with its first column in table
        order, which names its node ("ct", card, column id)."""
        # formula columns come from the formulas themselves: a column just added is not
        # among the table's columns until its base is computed again
        order = list(dict.fromkeys(c.cols.ids() + [f["col"] for f in c.formulas]
                                   + [o["col"] for o in c.overrides()]))
        fcols = [i for i in order if c.is_formula(i) or any(o["col"] == i for o in c.overrides())]
        if not fcols:
            return []
        fset = set(fcols)
        uses: dict[str, set[str]] = {}
        for col in fcols:
            u: set[str] = set()
            for ast in self._calc_group_asts(c, [col]):
                own, tcols, _ = F.reference_details(ast)
                u |= own | {x for card, x in tcols if card == c.id}
            uses[col] = u & fset
        # Tarjan's strongly connected components: each comes out after those it uses
        index: dict[str, int] = {}
        low: dict[str, int] = {}
        stack: list[str] = []
        on: set[str] = set()
        out: list[list[str]] = []

        def strong(v: str) -> None:
            index[v] = low[v] = len(index)
            stack.append(v)
            on.add(v)
            for w in sorted(uses[v], key=order.index):
                if w not in index:
                    strong(w)
                    low[v] = min(low[v], low[w])
                elif w in on:
                    low[v] = min(low[v], index[w])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                out.append(sorted(comp, key=order.index))

        for v in fcols:
            if v not in index:
                strong(v)
        return out

    def _calc_group(self, c: "TableCard", first: str) -> list[str]:
        return next((g for g in self.calc_groups(c) if g[0] == first), [])

    @staticmethod
    def _calc_group_asts(c: "TableCard", cols: list[str]) -> list[dict]:
        cs = set(cols)
        return ([f.get("ast") for f in c.formulas if f["col"] in cs]
                + [o.get("ast") for o in c.overrides() if o["col"] in cs and o.get("ast")])

    def _col_node(self, cid: str, colid: str) -> tuple:
        c = self.cards.get(cid)
        if isinstance(c, TableCard) and c.calc:
            # a column of typed values only is final once the table's base is computed, and
            # each group of formula columns is its own node: using one column does not wait
            # for the rest of the table, so the table's other formulas may in turn use what
            # is computed from it (fitted parameters and the fit's error in one table)
            for g in self.calc_groups(c):
                if colid in g:
                    return ("ct", cid, g[0])
            return ("b", cid)
        if isinstance(c, TableCard) and c.is_formula(colid):
            return ("f", cid, colid)
        return ("b", cid)

    def _ast_deps(self, ast: dict | None, own_card: str | None) -> set[tuple]:
        out: set[tuple] = set()
        if not ast:
            return out
        own, tcols, vals = F.reference_details(ast)
        if own_card is not None:
            out |= {self._col_node(own_card, x) for x in own}
        out |= {self._col_node(cid, x) for cid, x in tcols}
        out |= {("v", cid, vid) for cid, vid in vals}
        return out

    def node_deps(self, n: tuple) -> set[tuple]:
        kind, cid = n[0], n[1]
        c = self.cards.get(cid)
        if c is None:
            return set()
        if kind == "b":
            if isinstance(c, TableCard) and c.derived:
                d = {("card", i) for i in c.origin["recipe"]["inputs"]}
                rows = c.origin["recipe"].get("rows")
                if rows and rows.get("ast"):
                    d |= {x for x in self._ast_deps(rows["ast"], None) if x[1] != cid}
                for st in c.clean_steps() + c.sample_columns():
                    d |= {x for x in self._ast_deps(st.get("ast"), None) if x[1] != cid}
                if c.origin["recipe"].get("op") == "simulate":
                    d |= {("card", x) for x in SIM.watched(c.origin["recipe"]) if x in self.cards and x != cid}
                return d
            return set()
        if kind == "ct":
            d = {("b", cid)}
            for ast in self._calc_group_asts(c, self._calc_group(c, n[2])):
                d |= self._ast_deps(ast, cid)
            d.discard(n)
            return d
        if kind == "f":
            f = next((f for f in c.formulas if f["col"] == n[2]), None)
            d = {("b", cid)} | (self._ast_deps(f.get("ast"), cid) if f else set())
            d.discard(n)
            return d
        if kind == "v":
            v = next((v for v in c.values if v["id"] == n[2]), None)
            return self._ast_deps(v.get("ast"), None) if v else set()
        d = {x for x in self.nodes_of(c) if x[0] != "card"}
        if isinstance(c, PlotCard) and c.input:
            d.add(("card", c.input))
        if isinstance(c, TableCard):
            for r in c.view.get("formats", []) + _row_filter_list(c.view):
                d |= {x for x in self._ast_deps(r.get("ast"), None) if x[1] != cid}
        return d

    def _node_name(self, n: tuple) -> str:
        c = self.cards.get(n[1])
        if c is None:
            return "?"
        if n[0] == "f":
            f = next((f for f in c.formulas if f["col"] == n[2]), None)
            return f"{c.name}[{f['name']}]" if f else c.name
        if n[0] == "v":
            v = next((v for v in c.values if v["id"] == n[2]), None)
            return v["name"] if v else c.name
        return c.name

    def node_order(self, cards: list[str] | None = None) -> list[tuple]:
        """Topological order of the nodes of `cards` (default: all). Raises CommandError on a loop."""
        cards = list(self.cards) if cards is None else cards
        wanted: set[tuple] = set()
        for cid in cards:
            wanted.update(self.nodes_of(self.cards[cid]))
        order: list[tuple] = []
        state: dict[tuple, int] = {}

        def visit(n: tuple, stack: list[tuple]):
            st = state.get(n)
            if st == 2:
                return
            if st == 1:
                names: list[str] = []
                for x in stack[stack.index(n):] + [n]:
                    nm = self._node_name(x)
                    if not names or names[-1] != nm:
                        names.append(nm)
                raise CommandError("That would create a loop: " + " → ".join(names) + ".")
            state[n] = 1
            for d in sorted(self.node_deps(n), key=str):
                if d in wanted:
                    visit(d, stack + [n])
            state[n] = 2
            order.append(n)

        for n in sorted(wanted, key=lambda x: (int(x[1][1:]), str(x))):
            visit(n, [])
        return order

    def recompute(self, only_upto: str | None = None) -> list[str]:
        if not self.dirty:
            return []
        dirty = [c for c in self.cards if c in self.dirty]
        try:
            order = self.node_order(dirty)
        except CommandError:
            order = [n for c in dirty for n in self.nodes_of(self.cards[c])]
        if only_upto is not None:
            need: set[tuple] = set()
            stack = [("card", only_upto)]
            while stack:
                n = stack.pop()
                if n in need or n[1] not in self.dirty:
                    continue
                need.add(n)
                stack.extend(self.node_deps(n))
            order = [n for n in order if n in need]
        done = []
        for n in order:
            self._compute_node(n)
            if n[0] == "card":
                done.append(n[1])
        if done and self.namespace_hook:
            self.namespace_hook(self.namespace())
        return done

    def namespace(self) -> dict:
        pyn = self.pynames()
        ns = {}
        for c in self.cards.values():
            if isinstance(c, TableCard) and c.df is not None:
                ns[pyn[c.id]] = c.df
            elif isinstance(c, CalcCard):
                for v in c.values:
                    if v.get("error") is None and "_raw" in v:
                        ns[pyn[(c.id, v["id"])]] = v["_raw"]
        return ns

    def _compute_node(self, n: tuple) -> None:
        kind, cid = n[0], n[1]
        c = self.cards.get(cid)
        if c is None:
            return
        if kind == "card":
            c.version += 1
            if isinstance(c, TableCard):
                self._carry_view_cache(c)
                c.fmt_cache = {}
                c.summary_cache = None
            self.dirty.discard(cid)
            return
        try:
            if kind == "b":
                c.error = None
                self._compute_base(c)
            elif kind == "f":
                if c.df is not None:
                    self._compute_formula(c, n[2])
            elif kind == "v":
                self._compute_value(c, n[2])
            elif kind == "ct":
                if c.df is not None:
                    CT.Evaluator(self, c).run(self._calc_group(c, n[2]))
        except (CommandError, R.RecipeError, E.EditError, F.FormulaError) as e:
            if kind == "b":
                c.error, c.df = getattr(e, "message", None) or str(e), None
        except Exception as e:  # noqa: BLE001 - surface pandas errors on the card
            if kind == "b":
                c.error, c.df = f"{type(e).__name__}: {e}", None
            elif kind == "ct":
                c.error = f"{type(e).__name__}: {e}"

    def _carry_view_cache(self, c: TableCard) -> None:
        """Keep the sort order and filter mask when only cell values outside every sort and
        filter column changed (rows are the same): re-sorting millions of rows after each
        edit would make typing slow."""
        touched = getattr(c, "_touched", None)
        c._touched = set()
        keys = {k for k, _ in c.view.get("sort", [])} | set(c.view.get("filters", {}))
        formula_cols = {f["col"] for f in c.formulas}
        old_pos, old_mask = c._pos_cache, getattr(c, "_mask_cache", None)
        c._pos_cache = None
        if touched is None or c.df is None or keys & (touched | formula_cols) or c.view.get("rows"):
            c._mask_cache = None
            return
        if old_pos is not None:
            c._pos_cache = ((c.version, old_pos[0][1]), old_pos[1])
        if old_mask is not None:
            c._mask_cache = ((c.version, old_mask[0][1]), old_mask[1], old_mask[2])

    def _compute_base(self, c: Card) -> None:
        if not isinstance(c, TableCard):
            return
        if c.derived:
            if not (c.frozen and c.edited is not None):
                recipe = c.origin["recipe"]
                inputs = []
                for i in recipe["inputs"]:
                    src = self.cards.get(i)
                    if not isinstance(src, TableCard):
                        raise CommandError("A source table of this card was deleted.")
                    if src.df is None:
                        raise CommandError(f"Source “{src.name}” has an error.")
                    inputs.append(src.df)
                big = max((len(d) for d in inputs), default=0)
                if big > 300_000:
                    self.on_progress(c.id, f"Computing {recipe['op'].replace('_', ' ')}…")

                def colname(card_id, col_id):
                    return self.cards[card_id].cols.name(col_id)
                if recipe["op"] == "simulate":
                    cols = SIM.input_columns(recipe) + SIM.output_columns(self, recipe)
                    out = c.sim["result"] if c.sim else pd.DataFrame(columns=cols)
                    recipe = {**recipe, "_clean": (out.copy(), ["out = None  # written by the exporter"], set())}
                if recipe["op"] == "sample":
                    try:
                        out, code, used, reports = SA.run(self, recipe, inputs)
                    except SA.SampleError as e:
                        raise CommandError(str(e)) from None
                    recipe = {**recipe, "_clean": (out, code, used)}
                    c.sample_report = reports
                if recipe["op"] == "clean":
                    src = self.cards[recipe["inputs"][0]]
                    out, code, used, reports = CL.run(self, src, recipe.get("steps", []), src.df)
                    recipe = {**recipe, "_clean": (out, code, used)}
                    c.clean_report = reports
                if recipe["op"] == "view" and recipe.get("rows", {}).get("ast"):
                    src = self.cards[recipe["inputs"][0]]
                    recipe = {**recipe, "_rows": self._row_filter_mask(src, recipe["rows"]["ast"], "{in0}")}
                out, code, used = R.run(recipe, inputs, colname)
                out = out.reset_index(drop=True)
                out.index.name = E.ROW
                src_names = [dict(self.cards[i].cols.pairs) for i in recipe["inputs"]]
                if c.src_names != src_names and len(c.src_names) == len(src_names):
                    c.follow_renames(R.renamed_outputs(recipe, c.src_names, src_names, c.colids), set(out.columns))
                c.src_names = src_names
                pairs = []
                for name in out.columns:
                    if name not in c.colids:
                        c.colids[name] = c.new_col_id()
                    pairs.append((c.colids[name], name))
                if c.renames:
                    mapping = {n: c.renames[i] for i, n in pairs if i in c.renames and c.renames[i] != n}
                    if mapping:
                        out = out.rename(columns=mapping)
                        code = code + [f"out = out.rename(columns={mapping!r})"]
                        pairs = [(i, mapping.get(n, n)) for i, n in pairs]
                c.edited = out
                c.edited_cols = Columns(pairs)
                c.recipe_code = code
                c.helpers_used = used
        else:
            self._bring_edits_up_to_date(c)
        df = c.edited.copy(deep=False)
        cols = c.edited_cols.copy()
        for f in c.formulas:
            f["error"] = None
            df[f["name"]] = pd.Series(pd.NA, index=df.index, dtype="object")
        cols.pairs = _place_formulas(cols.pairs, c.formulas)
        df = df[[n for _, n in cols.pairs]]
        c.df, c.cols = df, cols

    def _compute_formula(self, c: TableCard, col: str) -> None:
        f = next((f for f in c.formulas if f["col"] == col), None)
        if f is None:
            return
        df = c.df
        pyn = self.pynames()
        try:
            ast = f["ast"]
            own, _t, _v = F.reference_details(ast)
            if own - set(c.cols.ids()):
                raise F.FormulaError("A column this formula uses was deleted.")
            namer = self.namer(c, pyn)
            code, kind = F.compile_(ast, namer)
            val = F.evaluate(code, {**self.namespace(), "df": df})
            if not hasattr(val, "index"):
                val = pd.Series([val] * len(df), index=df.index)
            elif len(val) != len(df) or not val.index.equals(df.index):
                raise F.FormulaError("The result does not line up with this table's rows.")
            df[f["name"]] = val
            f["text"] = F.render(ast, namer)
            f["error"] = None
        except F.FormulaError as e:
            f["error"] = e.message
        except Exception as e:  # noqa: BLE001
            f["error"] = F.friendly(e)

    def _compute_value(self, c: Card, vid: str) -> None:
        if not isinstance(c, CalcCard):
            return
        v = next((v for v in c.values if v["id"] == vid), None)
        if v is None:
            return
        pyn = self.pynames()
        v.pop("_raw", None)
        try:
            if not v.get("ast"):
                raise F.FormulaError("Empty formula.")
            namer = self.namer(None, pyn)
            code, kind = F.compile_(v["ast"], namer, has_table=False)
            if kind != "c":
                raise F.FormulaError("A calc value must be a single value: use an aggregate such as SUM.")
            val = F.evaluate(code, self.namespace())
            v["_raw"] = val
            v["value"] = E.jsonable(val)
            v["error"] = None
            v["text"] = F.render(v["ast"], namer)
        except F.FormulaError as e:
            v["error"], v["value"] = e.message, None
        except Exception as e:  # noqa: BLE001
            v["error"], v["value"] = F.friendly(e), None

    def _bring_edits_up_to_date(self, c: TableCard) -> None:
        want = [e["n"] for e in c.edits]
        have = c.edited_log
        if c.edited is not None and have == want:
            return
        p = 0
        while p < len(have) and p < len(want) and have[p] == want[p]:
            p += 1
        if c.edited is not None and p == len(have):
            # only new entries: apply forward
            df, cols = c.edited, c.edited_cols
            for e in c.edits[p:]:
                df = E.apply(df, cols, e)
            c.edited, c.edited_cols, c.edited_log = df, cols, want
            return
        if c.edited is not None and p == len(want) and getattr(c, "_undo_tail", None):
            tail = c._undo_tail
            if [e["n"] for e in tail] == have[p:] and all(E.invert(e) for e in tail):
                df, cols = c.edited, c.edited_cols
                for e in reversed(tail):
                    df = E.apply(df, cols, E.invert(e))
                c.edited, c.edited_cols, c.edited_log = df, cols, want
                c._undo_tail = None
                return
        # full replay
        if c.base is None:
            raise CommandError("This table has no data.")
        if len(c.base) > 300_000:
            self.on_progress(c.id, "Replaying edits…")
        df = c.base.copy(deep=False)
        cols = c.base_cols.copy()
        for e in c.edits:
            df = E.apply(df, cols, e)
        c.edited, c.edited_cols, c.edited_log = df, cols, want

    # ---- undo ---------------------------------------------------------------------------

    def begin(self, label: str) -> None:
        self._tx = {"label": label, "before": {}}

    def _snapshot(self, cid: str):
        if cid.startswith("@"):
            return copy.deepcopy(getattr(self, cid[1:]))
        c = self.cards.get(cid)
        return c.state() if c else None

    def touch(self, cid: str) -> None:
        """Record a card's state before it is changed (or created: state None). Board-level
        state uses the keys "@functions" and "@solvers"."""
        if self._tx is not None and cid not in self._tx["before"]:
            self._tx["before"][cid] = self._snapshot(cid)

    def commit(self) -> None:
        tx, self._tx = self._tx, None
        if not tx or not tx["before"]:
            return
        after = {cid: self._snapshot(cid) for cid in tx["before"]}
        self.undo_stack.append((tx["label"], tx["before"], after))
        del self.undo_stack[:-200]
        self.redo_stack.clear()
        self.modified = True

    def rollback(self) -> None:
        tx, self._tx = self._tx, None
        if tx:
            self._restore(tx["before"])

    def _restore(self, states: dict) -> None:
        for cid, st in states.items():
            if cid == "@functions":
                before = set(self.functions)
                changed = {f for f in before | set(st) if self.functions.get(f) != st.get(f)}
                users = self.function_users(changed)
                self.functions = copy.deepcopy(st)
                for u in users | self.function_users(changed):
                    self.mark_dirty(u)
                continue
            if cid == "@solvers":
                self.solvers = copy.deepcopy(st)
                continue
            if st is None:
                self.cards.pop(cid, None)
                self.dirty.discard(cid)
                for d in self.dependents(cid):
                    self.dirty.add(d)
                continue
            c = self.cards.get(cid)
            if c is None or c.kind != st["kind"]:
                c = CARD_TYPES[st["kind"]](cid, st["name"])
                self.cards[cid] = c
            if isinstance(c, TableCard):
                cur = {e["n"] for e in st.get("_edits") or st["edits"]}
                c._undo_tail = [e for e in c.edits if e["n"] not in cur]
            base = getattr(c, "base", None)
            c.load(st)
            if isinstance(c, TableCard) and not c.derived and c.base is not base:
                c.edited, c.edited_log = None, []   # computed from the other data
            self.mark_dirty(cid)
        # keep card order stable by id number
        self.cards = dict(sorted(self.cards.items(), key=lambda kv: int(kv[0][1:])))

    def undo(self) -> str | None:
        if not self.undo_stack:
            return None
        label, before, after = self.undo_stack.pop()
        self._restore(before)
        self.redo_stack.append((label, before, after))
        self.modified = True
        return label

    def redo(self) -> str | None:
        if not self.redo_stack:
            return None
        label, before, after = self.redo_stack.pop()
        self._restore(after)
        self.undo_stack.append((label, before, after))
        self.modified = True
        return label

    # ---- commands -------------------------------------------------------------------------

    NO_UNDO = {"move_card", "resize_card", "arrange_size", "set_column_width", "undo", "redo", "count_duplicates"}

    def command(self, name: str, params: dict) -> Any:
        fn = getattr(self, "cmd_" + name, None)
        if fn is None:
            raise CommandError(f"Unknown command {name}.")
        if name in self.NO_UNDO:
            return fn(**params)
        self.begin(name)
        try:
            result = fn(**params)
        except Exception:
            self.rollback()
            raise
        self.commit()
        return result

    # -- board

    def _place(self, near: str | None, w: float, h: float) -> tuple[float, float]:
        if near and near in self.cards:
            src = self.cards[near]
            x, y = src.x + src.w + 120, src.y
        else:
            x = 40.0
            y = max((c.y + c.h for c in self.cards.values()), default=0) + 60 if self.cards else 40.0
        # avoid overlapping exactly
        for _ in range(40):
            if not any(abs(c.x - x) < 40 and abs(c.y - y) < 40 for c in self.cards.values()):
                break
            y += 60
        return x, y

    def add_table(self, df: pd.DataFrame, name: str, *, origin: dict, changes: list[str] | None = None,
                  x: float | None = None, y: float | None = None, near: str | None = None) -> TableCard:
        cid = self.new_id()
        name = N.unique(N.validate(name, what="card name") if name else "table", self.board_names())
        w, h = DEFAULT_TABLE_SIZE
        if x is None or y is None:
            x, y = self._place(near, w, h)
        c = TableCard(cid, name, x=x, y=y, w=w, h=h)
        c.origin = origin
        c.import_changes = changes or []
        if origin["type"] == "source":
            df = df.copy()
            df.index = pd.RangeIndex(len(df), name=E.ROW)
            c.base = df
            c.next_row = len(df)
            pairs = [(c.new_col_id(), n) for n in df.columns]
            c.base_cols = Columns(pairs)
        self.touch(cid)
        self.cards[cid] = c
        self.mark_dirty(cid)
        return c

    def is_blank(self, c: Card) -> bool:
        """A table made with New table that still holds nothing: a file dropped on it fills it."""
        return (isinstance(c, TableCard) and bool(c.origin.get("blank")) and not c.calc and not c.formulas
                and c.df is not None and bool(c.df.isna().all(axis=None)))

    def fill_table(self, card: str, df: pd.DataFrame, *, origin: dict, changes: list[str] | None = None) -> TableCard:
        """Put a file's rows and columns into a table that is still empty; the card stays."""
        c = self.table(card)
        if not self.is_blank(c):
            raise CommandError(f"“{c.name}” is no longer empty; import the file as a new table.")
        self.touch(card)
        df = df.copy()
        df.index = pd.RangeIndex(len(df), name=E.ROW)
        # a column of the same name keeps its id, so what already refers to it still works
        by_name = {n: i for i, n in c.cols.pairs}
        c.base, c.base_cols = df, Columns([(by_name.get(n) or c.new_col_id(), n) for n in df.columns])
        c.next_row = len(df)
        c.origin, c.import_changes = origin, changes or []
        c.edits, c.edited, c.edited_log = [], None, []
        c.view, c.rules = {"sort": [], "filters": {}, "formats": [], "widths": {}}, {}
        self.mark_dirty(card)
        return c

    def cmd_new_table(self, name: str = "", rows: int = 10, cols: int = 3, columns: list[dict] | None = None,
                      data: dict | None = None, x=None, y=None) -> dict:
        """A blank table. `columns`: [{"name", "kind"}] (default: `cols` text columns A, B, C…);
        `data`: optional {column name: list of values} to fill it."""
        rows = int(rows)
        if not 0 <= rows <= 1_000_000:
            raise CommandError("A new table can have from 0 to 1,000,000 rows.")
        if columns is None:
            columns = [{"name": chr(65 + i) if i < 26 else f"col{i + 1}", "kind": "text"} for i in range(int(cols))]
        if not columns:
            raise CommandError("A table needs at least one column.")
        frame: dict = {}
        names: list[str] = []
        for col in columns:
            cname = N.validate(col.get("name", ""), names, what="column name")
            kind = col.get("kind", "text")
            if kind not in BLANK_DTYPES:
                raise CommandError(f"Unknown column type {kind}.")
            names.append(cname)
            vals = (data or {}).get(cname)
            if vals is not None and len(vals) != rows:
                raise CommandError(f"Column “{cname}” has {len(vals)} values for {rows} rows.")
            s = pd.Series([None] * rows if vals is None else list(vals), dtype="object")
            frame[cname] = E.convert(s, kind) if vals is not None else s.astype(BLANK_DTYPES[kind])
        df = pd.DataFrame(frame)
        c = self.add_table(df, name or "table", origin={"type": "source", "file": None, "blank": True}, x=x, y=y)
        return {"card": c.id}

    def cmd_add_dataframe(self, df: pd.DataFrame, name: str, origin: dict, changes=None, x=None, y=None) -> dict:
        c = self.add_table(df, name, origin=origin, changes=changes, x=x, y=y)
        return {"card": c.id}

    def cmd_duplicate_card(self, card: str) -> dict:
        src = self.card(card)
        st = copy.copy(src.state())
        nid = self.new_id()
        st["id"] = nid
        st["name"] = N.unique(src.name + " copy", self.board_names())
        st["x"], st["y"] = src.x + 40, src.y + src.h + 40
        nc = CARD_TYPES[src.kind](nid, st["name"])
        if isinstance(nc, CalcCard):
            st["values"] = [dict(v, name=N.unique(v["name"] + "_copy", self.board_names())) for v in st["values"]]
        nc.load(st)
        if isinstance(nc, TableCard):
            nc.edits = [dict(e) for e in nc.edits]
        self.touch(nid)
        self.cards[nid] = nc
        self.mark_dirty(nid)
        return {"card": nid}

    def cmd_delete_card(self, card: str) -> dict:
        c = self.card(card)
        deps = [self.cards[d].name for d in self.dependents(card) if self.cards[d].kind != "plot"
                and card in self.cards[d].deps()]
        if deps:
            raise CommandError(f"“{c.name}” is used by {', '.join(deps)}. Delete or detach those first.")
        for d in list(self.dependents(card)):
            if isinstance(self.cards[d], PlotCard) and self.cards[d].input == card:
                self.touch(d)
                del self.cards[d]
        for d in [x.id for x in self.cards.values() if isinstance(x, TileCard) and x.calc == card]:
            self.touch(d)   # a calc card's number tiles go with it
            del self.cards[d]
        self.touch(card)
        del self.cards[card]
        self.dirty.discard(card)
        return {}

    def cmd_rename_card(self, card: str, name: str) -> dict:
        c = self.card(card)
        name = N.validate(name, self.board_names(exclude=(card, None)), what="name")
        self.touch(card)
        c.name = name
        # formulas show names, so dependents re-render
        for d in self.dependents(card):
            self.dirty.add(d)
        return {}

    def cmd_move_card(self, card: str, x: float, y: float) -> dict:
        c = self.card(card)
        c.x, c.y = float(x), float(y)
        self.modified = True
        return {}

    def cmd_arrange(self, positions: dict) -> dict:
        """Move many cards at once (automatic layout). Undoable as one step."""
        for cid, (x, y) in positions.items():
            c = self.card(cid)
            self.touch(cid)
            c.x, c.y = float(x), float(y)
        return {}

    def cmd_arrange_size(self, card: str, x: float, y: float, w: float, h: float) -> dict:
        """Resize from any edge (the position changes when the top or left edge moves)."""
        c = self.card(card)
        c.x, c.y = float(x), float(y)
        c.w, c.h = max(200.0, float(w)), max(120.0, float(h))
        self.modified = True
        return {}

    def cmd_resize_card(self, card: str, w: float, h: float) -> dict:
        c = self.card(card)
        c.w, c.h = max(200.0, float(w)), max(120.0, float(h))
        self.modified = True
        return {}

    def cmd_set_column_width(self, card: str, col: str, width: float) -> dict:
        c = self.card(card)
        if isinstance(c, TableCard):
            c.view.setdefault("widths", {})[col] = int(width)
            self.modified = True
        return {}

    def source_path(self, c: TableCard) -> str | None:
        """The file a source table was imported from; a bare name is next to the board file."""
        f = c.origin.get("file")
        if not f or c.derived:
            return None
        f = os.path.expanduser(f)
        if not os.path.isabs(f) and self.path:
            f = os.path.join(os.path.dirname(os.path.abspath(self.path)), f)
        return f

    def cmd_reload(self, card: str) -> dict:
        """Read a source table's file again with the same import options. Edits are replayed
        where they still fit: a cell edit only where the cell still holds the value it had
        before the edit. The others are dropped and listed."""
        from . import fileio
        c = self.table(card)
        path = self.source_path(c)
        if path is None:
            raise CommandError(f"“{c.name}” was not imported from a file.")
        if not os.path.exists(path):
            raise CommandError(f"The file {path} is no longer there.")
        df, changes, code = fileio.read(path, c.origin.get("options") or {})
        self.touch(card)
        old_n = len(c.base) if c.base is not None else 0
        # rows keep their labels by position; rows beyond the old length get unused labels,
        # so they never collide with rows inserted by hand
        extra = max(0, len(df) - old_n)
        labels = list(range(min(len(df), old_n))) + list(range(c.next_row, c.next_row + extra))
        df = df.copy()
        df.index = pd.Index(labels, name=E.ROW)
        c.next_row += extra
        by_name = {n: i for i, n in c.base_cols.pairs}
        pairs = [(by_name.get(n) or c.new_col_id(), n) for n in df.columns]
        c.base, c.base_cols = df, Columns(pairs)
        cur, cols = df.copy(deep=False), Columns(pairs)
        kept: list[dict] = []
        dropped: list[str] = []
        for e in c.edits:
            e = {k: v for k, v in e.items() if not k.startswith("_")}
            try:
                desc = E.describe(e, cols)
            except Exception:  # noqa: BLE001
                desc = e["op"].replace("_", " ")
            try:
                if e["op"] == "at" and "prev" in e:
                    here = E.jsonable(cur.at[e["row"], cols.name(e["col"])])
                    if here != e["prev"]:
                        raise E.EditError("the cell no longer holds the value it had")
                if e["op"] == "loc" and "prev" in e:
                    names = [cols.name(x) for x in e["cols"]]
                    sub = cur.loc[E._rows(e), names]
                    here = [[E.jsonable(v) for v in r] for r in sub.itertuples(index=False)]
                    if here != e["prev"]:
                        raise E.EditError("the cells no longer hold the values they had")
                trial = cols.copy()
                cur = E.apply(cur, trial, e)
                cols.pairs = trial.pairs
                kept.append(e)
            except Exception:  # noqa: BLE001 - any edit that no longer applies is listed
                dropped.append(desc)
        c.edits = kept
        c.edited, c.edited_log = None, []
        c.import_changes = list(changes)
        c.origin["read_code"] = code if not c.origin.get("read_code") or os.path.isabs(c.origin["file"]) \
            else c.origin["read_code"]
        c.origin["reloaded"] = time.strftime("%Y-%m-%d %H:%M")
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        return {"rows": len(df), "kept": len(kept), "dropped": dropped}

    def cmd_detach(self, card: str) -> dict:
        c = self.table(card)
        if not c.derived:
            raise CommandError("This table is not derived from another one.")
        self.touch(card)
        base = c.edited.copy()
        base.index = pd.RangeIndex(len(base), name=E.ROW)
        c.base = base
        c.base_cols = c.edited_cols.copy()
        c.origin = {"type": "source", "file": None, "detached_from": c.origin}
        c.edits, c.edited, c.edited_log = [], None, []
        c.next_row = len(base)
        c.frozen = False
        self.mark_dirty(card)
        return {}

    def cmd_freeze(self, card: str) -> dict:
        c = self.table(card)
        if not c.derived:
            raise CommandError("Only derived tables can be frozen.")
        self.touch(card)
        c.frozen = True
        return {}

    def cmd_unfreeze(self, card: str) -> dict:
        c = self.card(card)
        self.touch(card)
        c.frozen = False
        self.mark_dirty(card)
        return {}

    # -- cells and structure

    def _source(self, card: str) -> TableCard:
        c = self.table(card)
        if c.derived:
            raise CommandError(f"“{c.name}” is derived from other tables and is read-only. "
                               "Detach it to edit its cells.")
        return c

    def _add_edit(self, c: TableCard, e: dict) -> None:
        self.touch(c.id)
        c.next_edit += 1
        e["n"] = c.next_edit
        e["t"] = time.time()
        # apply now so errors surface before the command is committed
        self._bring_edits_up_to_date(c)
        cols = c.edited_cols
        c.edited = E.apply(c.edited, cols, e)
        c.edits.append(e)
        c.edited_log = [x["n"] for x in c.edits]
        if c.calc:
            self._check_calc_shape(c)
        prev = getattr(c, "_touched", set()) if c.id in self.dirty or getattr(c, "_touched", None) is not None else set()
        self.mark_dirty(c.id)
        if e["op"] in ("at", "loc") and prev is not None:
            c._touched = prev | set(e["cols"] if e["op"] == "loc" else [e["col"]])

    def _check_plain_cols(self, c: TableCard, cols: list[str]) -> None:
        for cid in cols:
            if c.is_formula(cid):
                raise CommandError(f"“{c.cols.name(cid)}” is a formula column; edit its formula instead.")

    def cmd_edit_cell(self, card: str, row: int, col: str, text: Any) -> dict:
        c = self._source(card)
        if c.calc:
            return self._calc_edit(c, int(row), col, text)
        self._check_plain_cols(c, [col])
        name = c.edited_cols.name(col)
        kind = E.kind_of(c.edited[name])
        value = E.parse_value(text, kind)
        self._check_rule(c, col, value)
        prev = E.jsonable(c.edited.at[row, name])
        if value == prev:
            return {"changed": False}
        self._add_edit(c, {"op": "at", "row": int(row), "col": col, "value": value, "prev": prev})
        return {"changed": True}

    def _rows_spec(self, c: TableCard, labels: list[int]) -> dict:
        idx = c.edited.index
        pos = idx.get_indexer(labels)
        if (pos < 0).any():
            raise CommandError("Some of those rows no longer exist.")
        if len(pos) > 1 and (np.diff(pos) == 1).all():
            return {"rows": [int(labels[0]), int(labels[-1])]}
        return {"labels": [int(x) for x in labels]}

    def cmd_paste_block(self, card: str, rows: list[int], cols: list[str], values: list[list[Any]]) -> dict:
        c = self._source(card)
        if c.calc:
            if len(values) != len(rows) or any(len(r) != len(cols) for r in values):
                raise CommandError("The pasted block does not match the selection.")
            for r, vals in zip(rows, values):
                for col, v in zip(cols, vals):
                    self._calc_edit(c, int(r), col, v)
            return {}
        self._check_plain_cols(c, cols)
        if len(values) != len(rows) or any(len(r) != len(cols) for r in values):
            raise CommandError("The pasted block does not match the selection.")
        names = [c.edited_cols.name(x) for x in cols]
        kinds = [E.kind_of(c.edited[n]) for n in names]
        parsed = [[E.parse_value(v, k) for v, k in zip(r, kinds)] for r in values]
        for r in parsed:
            for col, v in zip(cols, r):
                self._check_rule(c, col, v)
        if len(rows) == 1 and len(cols) == 1:
            return self.cmd_edit_cell(card, rows[0], cols[0], values[0][0])
        prev = [[E.jsonable(c.edited.at[r, n]) for n in names] for r in rows]
        e = {"op": "loc", **self._rows_spec(c, rows), "cols": cols, "values": parsed, "prev": prev}
        self._add_edit(c, e)
        return {}

    def cmd_fill_down(self, card: str, rows: list[int], cols: list[str]) -> dict:
        c = self._source(card)
        if len(rows) < 2:
            raise CommandError("Select at least two rows to fill down.")
        self._check_rows(c, rows)
        first = [E.jsonable(c.edited.at[rows[0], c.edited_cols.name(x)]) for x in cols]
        for col, v in zip(cols, first):
            self._check_rule(c, col, v)
        vals = [list(first) for _ in rows[1:]]
        return self._raw_block(c, rows[1:], cols, vals)

    def cmd_clear_cells(self, card: str, rows: list[int], cols: list[str]) -> dict:
        c = self._source(card)
        if c.calc:
            keys = {(int(r), x) for r in rows for x in cols}
            if any((o["row"], o["col"]) in keys for o in c.overrides()):
                self.touch(card)
                c.calc["cells"] = [o for o in c.overrides() if (o["row"], o["col"]) not in keys]
                self.mark_dirty(card)
            cols = [x for x in cols if not c.is_formula(x)]
            if not cols:
                return {}
        return self._raw_block(c, rows, cols, [[None] * len(cols) for _ in rows])

    def _check_rows(self, c: TableCard, rows) -> None:
        if not rows:
            raise CommandError("Select some rows first.")
        missing = [r for r in rows if r not in c.edited.index]
        if missing:
            raise CommandError("Some of those rows no longer exist.")

    def _raw_block(self, c: TableCard, rows, cols, vals) -> dict:
        self._check_rows(c, rows)
        self._check_plain_cols(c, cols)
        names = [c.edited_cols.name(x) for x in cols]
        prev = [[E.jsonable(c.edited.at[r, n]) for n in names] for r in rows]
        if len(rows) == 1 and len(cols) == 1:
            self._add_edit(c, {"op": "at", "row": int(rows[0]), "col": cols[0], "value": vals[0][0], "prev": prev[0][0]})
        else:
            self._add_edit(c, {"op": "loc", **self._rows_spec(c, rows), "cols": cols, "values": vals, "prev": prev})
        return {}

    def cmd_insert_rows(self, card: str, pos: int | None = None, count: int = 1) -> dict:
        c = self._source(card)
        n = len(c.edited)
        pos = n if pos is None else max(0, min(int(pos), n))
        labels = list(range(c.next_row, c.next_row + int(count)))
        self.touch(c.id)
        c.next_row += int(count)
        self._add_edit(c, {"op": "insert_rows", "pos": pos, "labels": labels})
        return {"labels": labels}

    def cmd_delete_rows(self, card: str, rows: list[int]) -> dict:
        c = self._source(card)
        if not rows:
            return {}
        if c.calc:
            gone = {int(r) for r in rows}
            users = self._row_users(card, gone)
            if users:
                raise CommandError(users)
            if any(o["row"] in gone for o in c.overrides()):
                self.touch(card)
                c.calc["cells"] = [o for o in c.overrides() if o["row"] not in gone]
        self._add_edit(c, {"op": "delete_rows", "labels": [int(r) for r in rows]})
        return {}

    def cmd_insert_column(self, card: str, name: str = "", pos: int | None = None, kind: str = "text") -> dict:
        c = self._source(card)
        existing = c.cols.names()
        name = N.validate(name, existing, what="column name") if name else N.unique("new column", existing)
        if kind not in E.KINDS:
            raise CommandError(f"Unknown column type {kind}.")
        npos = len(c.edited_cols.pairs) if pos is None else max(0, min(int(pos), len(c.edited_cols.pairs)))
        self.touch(c.id)
        cid = c.new_col_id()
        self._add_edit(c, {"op": "insert_column", "pos": npos, "col": cid, "name": name, "kind": kind})
        return {"col": cid}

    def cmd_delete_columns(self, card: str, cols: list[str]) -> dict:
        c = self.table(card)
        formula_cols = [x for x in cols if c.is_formula(x)]
        plain = [x for x in cols if not c.is_formula(x)]
        if plain and c.derived:
            raise CommandError("Columns of a derived table come from its recipe; detach it to delete them.")
        self.touch(c.id)
        for x in cols:
            c.rules.pop(x, None)
        if c.calc:
            if c.calc["rownames"] in cols:
                raise CommandError("This column holds the row names of the calc table; it cannot be deleted.")
            c.calc["cells"] = [o for o in c.overrides() if o["col"] not in cols]
        if formula_cols:
            c.formulas = [f for f in c.formulas if f["col"] not in formula_cols]
            self.mark_dirty(c.id)
        if plain:
            self._add_edit(c, {"op": "delete_columns", "cols": plain})
        return {}

    def cmd_rename_column(self, card: str, col: str, name: str) -> dict:
        c = self.table(card)
        others = [n for i, n in c.cols.pairs if i != col]
        new = N.validate(name, others, what="column name")
        old = c.cols.name(col)
        if new == old:
            return {}
        self.touch(c.id)
        if c.is_formula(col):
            for f in c.formulas:
                if f["col"] == col:
                    f["name"] = new
            self.mark_dirty(c.id)
        elif c.derived:
            c.renames[col] = new
            self.mark_dirty(c.id)
        else:
            self._add_edit(c, {"op": "rename_column", "col": col, "old": old, "new": new})
        return {}

    def cmd_retype_column(self, card: str, col: str, kind: str, format: str | None = None) -> dict:
        c = self._source(card)
        self._check_plain_cols(c, [col])
        if kind not in E.KINDS:
            raise CommandError(f"Unknown column type {kind}.")
        e = {"op": "retype", "col": col, "kind": kind}
        if format:
            e["format"] = format
        self._add_edit(c, e)
        return {}

    def cmd_reorder_columns(self, card: str, order: list[str]) -> dict:
        c = self._source(card)
        plain = [x for x in order if not c.is_formula(x)]
        if sorted(plain) != sorted(c.edited_cols.ids()):
            raise CommandError("The new order must list every column.")
        self._add_edit(c, {"op": "reorder_columns", "order": plain, "prev": c.edited_cols.ids()})
        return {}

    def cmd_revert_edit(self, card: str, n: int) -> dict:
        c = self._source(card)
        for e in c.edits:
            if e["n"] == n:
                inv = E.invert(e)
                if inv is None:
                    raise CommandError("This kind of change can only be undone with Undo, not reverted later.")
                inv.pop("n", None)
                self._add_edit(c, inv)
                return {}
        raise CommandError("That change is not in the log.")

    # -- view

    def _view_change(self, card: str) -> TableCard:
        c = self.card(card)
        if not isinstance(c, TableCard):
            raise CommandError("Only tables can be sorted or filtered.")
        self.touch(card)
        return c

    def cmd_set_number_format(self, card: str, cols: list[str], fmt: dict | None) -> dict:
        """Set how numbers of these columns are shown (a view setting; None: back to default).
        fmt: {"decimals": 0-12 | None, "percent", "thousands", "sci": bool, "unit": text}."""
        c = self._view_change(card)
        clean = None
        if fmt:
            clean = {}
            dec = fmt.get("decimals")
            if dec is not None:
                if not isinstance(dec, (int, float)) or not 0 <= int(dec) <= 12:
                    raise CommandError("Decimals go from 0 to 12.")
                clean["decimals"] = int(dec)
            for k in ("percent", "thousands", "sci"):
                if fmt.get(k):
                    clean[k] = True
            unit = str(fmt.get("unit") or "").strip()
            if unit:
                clean["unit"] = unit[:20]
        nf = c.view.setdefault("numfmt", {})
        for col in cols:
            if col not in c.cols.ids():
                raise CommandError("That column no longer exists.")
            if clean:
                nf[col] = dict(clean)
            else:
                nf.pop(col, None)
        return {}

    def _check_rule(self, c: TableCard, col: str, value: Any) -> None:
        rule = c.rules.get(col)
        if not rule:
            return
        name = N.quote_column(c.edited_cols.name(col)) if col in c.edited_cols.ids() else col
        empty = value is None or (isinstance(value, str) and not value.strip())
        if empty:
            if rule.get("required"):
                raise CommandError(f"{name} is required: its cells cannot be empty.")
            return
        allowed = rule.get("values")
        if allowed is not None:
            ok = any(v == value or (isinstance(v, str) and isinstance(value, str) and v.strip().lower() == value.strip().lower())
                     for v in allowed)
            if not ok:
                shown = ", ".join(str(v) for v in allowed[:12]) + (", …" if len(allowed) > 12 else "")
                raise CommandError(f"“{value}” is not an allowed value of {name}: {shown}.")
        lo, hi = rule.get("min"), rule.get("max")
        if lo is not None or hi is not None:
            try:
                bad = (lo is not None and value < lo) or (hi is not None and value > hi)
            except TypeError:
                bad = True
            if bad:
                rng = f"from {lo} to {hi}" if lo is not None and hi is not None else \
                    (f"at least {lo}" if lo is not None else f"at most {hi}")
                raise CommandError(f"{value} is outside the allowed range of {name} ({rng}).")

    def cmd_set_validation(self, card: str, cols: list[str], rule: dict | None) -> dict:
        """Set what these columns may hold (None: no rule). rule: {"values": [...], "min", "max",
        "required"}; values are read like typed text, in each column's type."""
        c = self._source(card)
        self.touch(card)
        for col in cols:
            if col not in c.edited_cols.ids():
                raise CommandError("Only columns typed in can have a validation rule, not formula columns.")
            if not rule:
                c.rules.pop(col, None)
                continue
            kind = E.kind_of(c.edited[c.edited_cols.name(col)])
            out: dict = {}
            if rule.get("values") is not None:
                vals = [E.parse_value(v, kind) for v in rule["values"]]
                vals = [v for v in vals if v is not None]
                if not vals:
                    raise CommandError("List at least one allowed value.")
                out["values"] = list(dict.fromkeys(vals))
            for k in ("min", "max"):
                if rule.get(k) not in (None, ""):
                    if kind not in ("int", "float", "date"):
                        raise CommandError("Only number and date columns can have a range.")
                    out[k] = E.parse_value(rule[k], kind)
            if out.get("min") is not None and out.get("max") is not None and out["min"] > out["max"]:
                raise CommandError("The range is reversed: the minimum is above the maximum.")
            if rule.get("required"):
                out["required"] = True
            if not out:
                c.rules.pop(col, None)
            else:
                c.rules[col] = out
        return {}

    def cmd_sort(self, card: str, keys: list) -> dict:
        c = self._view_change(card)
        c.view["sort"] = [[k, bool(a)] for k, a in keys]
        c._pos_cache = None
        return {}

    def cmd_clear_sort(self, card: str) -> dict:
        return self.cmd_sort(card, [])

    def cmd_filter(self, card: str, col: str, spec: dict | None) -> dict:
        c = self._view_change(card)
        if spec:
            c.view["filters"][col] = spec
        else:
            c.view["filters"].pop(col, None)
        c._pos_cache = None
        return {}

    def cmd_filter_from_cells(self, card: str, col: str, rows: list[int], mode: str) -> dict:
        """Filter a column by the values of some of its cells (row labels):
        only: keep just these values (replaces the column's filter);
        exclude: hide these values, narrowing the column's value filter when it has one;
        min / max: these values as the lower / upper bound, keeping the other bound."""
        c = self.table(card)
        if col not in c.cols.ids():
            raise CommandError("That column no longer exists.")
        s = c.df[c.cols.name(col)]
        try:
            picked = s.loc[[int(r) for r in rows]]
        except KeyError:
            raise CommandError("Some of those rows no longer exist.") from None
        vals: list = []
        for v in picked:
            j = E.jsonable(v)
            if j not in vals:
                vals.append(j)
        cur = c.view.get("filters", {}).get(col)
        if mode == "only":
            spec = {"kind": "values", "values": vals}
        elif mode == "exclude":
            if cur and cur.get("kind") == "values" and not cur.get("exclude"):
                spec = {"kind": "values", "values": [v for v in cur["values"] if v not in vals]}
            elif cur and cur.get("kind") == "values":
                spec = {"kind": "values", "exclude": True, "values": cur["values"] + [v for v in vals if v not in cur["values"]]}
            else:
                spec = {"kind": "values", "exclude": True, "values": vals}
        elif mode in ("min", "max"):
            kind = E.kind_of(s)
            if kind not in ("int", "float", "date"):
                raise CommandError("Only number and date columns have a range.")
            nn = picked.dropna()
            if not len(nn):
                raise CommandError("These cells are empty.")
            bound = E.jsonable(nn.min() if mode == "min" else nn.max())
            spec = dict(cur) if cur and cur.get("kind") == "range" else {"kind": "range", "min": None, "max": None}
            spec[mode] = bound
        else:
            raise CommandError(f"Unknown filter mode {mode}.")
        return self.cmd_filter(card, col, spec)

    def cmd_clear_filter(self, card: str, rows: bool = False) -> dict:
        """Clear every column filter, and the row filter too when `rows`."""
        c = self._view_change(card)
        c.view["filters"] = {}
        if rows:
            c.view.pop("rows", None)
        c._pos_cache = None
        return {}

    def cmd_row_filter(self, card: str, text: str | None) -> dict:
        """Set (or, with no text, remove) the table's row filter: a formula true or false per row."""
        c = self._view_change(card)
        if text and text.strip().lstrip("=").strip():
            ast = self._parse_formula(text, self.scope(c))
            c.view["rows"] = {"text": F.render(ast, self.namer(c)), "ast": ast}
            self._check_loops()
        else:
            c.view.pop("rows", None)
        c._pos_cache = None
        c._mask_cache = None
        self.mark_dirty(card)
        return {}

    def _row_filter_mask(self, c: TableCard, ast: dict, df_var: str = "df") -> tuple[np.ndarray, str]:
        """(boolean mask over c.df, pandas code for it with the table called `df_var`).
        A missing result counts as false. Raises FormulaError when the formula fails or
        does not give true or false."""
        own = F.reference_details(ast)[0]
        if own - set(c.cols.ids()):
            raise F.FormulaError("A column this row filter uses was deleted.")
        namer = self.namer(c)
        code, kind = F.compile_(ast, namer)
        try:
            val = F.evaluate(code, {**self.namespace(), "df": c.df})
        except F.FormulaError:
            raise
        except Exception as e:  # noqa: BLE001
            raise F.FormulaError(F.friendly(e)) from None
        out_code = F.compile_(ast, namer, df=df_var)[0]
        if hasattr(val, "index"):
            if len(val) != len(c.df) or not val.index.equals(c.df.index):
                raise F.FormulaError("The result does not line up with this table's rows.")
            if not pd.api.types.is_bool_dtype(val.dtype):
                raise F.FormulaError("A row filter must be true or false for each row, for example [mpg] > 30.")
            return val.fillna(False).to_numpy(dtype=bool), f"({out_code}).fillna(False).astype(bool)"
        if not isinstance(val, (bool, np.bool_)):
            raise F.FormulaError("A row filter must be true or false for each row, for example [mpg] > 30.")
        return np.full(len(c.df), bool(val)), f"pd.Series({out_code}, index={df_var}.index)"

    def _view_mask(self, c: TableCard):
        """(filter mask or None, number of rows shown), cached per version and filters."""
        filters = {k: v for k, v in c.view.get("filters", {}).items() if k in c.cols.ids()}
        rows = c.view.get("rows")
        key = (c.version, json.dumps([filters, rows and rows["text"]], sort_keys=True, default=str))
        cache = getattr(c, "_mask_cache", None)
        if cache and cache[0] == key:
            return cache[1], cache[2]
        mask, _ = R.filter_mask(c.df, filters, c.cols.name)
        c.row_filter_error = None
        if rows:
            try:
                rm, _code = self._row_filter_mask(c, rows["ast"])
                mask = rm if mask is None else (mask & rm)
            except F.FormulaError as e:
                c.row_filter_error = e.message
        n = len(c.df) if mask is None else int(mask.sum())
        c._mask_cache = (key, mask, n)
        return mask, n

    def view_count(self, c: TableCard) -> int:
        return self._view_mask(c)[1]

    def view_positions(self, c: TableCard) -> np.ndarray | None:
        """Row positions as shown (filtered, then sorted); None means all rows in order."""
        sort = [[k, a] for k, a in c.view.get("sort", []) if k in c.cols.ids()]
        mask, _n = self._view_mask(c)
        rows = c.view.get("rows")
        key = (c.version, json.dumps([sort, c.view.get("filters"), rows and rows["text"]], sort_keys=True,
                                     default=str))
        if c._pos_cache and c._pos_cache[0] == key:
            return c._pos_cache[1]
        if mask is None and not sort:
            pos = None
        else:
            pos = np.arange(len(c.df)) if mask is None else np.flatnonzero(mask)
            if sort:
                by = [c.cols.name(k) for k, _ in sort]
                sub = c.df.iloc[pos][by]
                sub.index = pos
                pos = sub.sort_values(by, ascending=[bool(a) for _, a in sort], kind="stable",
                                      na_position="last").index.to_numpy()
        c._pos_cache = (key, pos)
        return pos

    # -- derived tables

    def _derive(self, op: str, inputs: list[str], params: dict, name: str | None = None) -> dict:
        for i in inputs:
            self.table(i)
        recipe = {"op": op, "inputs": list(inputs), **params}
        src = self.cards[inputs[0]]
        default = {"pivot": "pivot", "melt": "long", "group_by": "grouped", "join": "joined",
                   "concat": "stacked", "transpose": "transposed", "dedupe": "unique", "view": "view",
                   "summary": "summary", "clean": "cleaned", "fit": "fits", "pca": "PCA"}[op]
        nm = name or f"{src.name} {default}"
        if op == "join":
            nm = name or f"{src.name} + {self.cards[inputs[1]].name}"
        c = self.add_table(None, nm, origin={"type": "derived", "recipe": recipe}, near=inputs[0])
        self.recompute(only_upto=c.id)
        if c.error:
            raise CommandError(c.error)
        return {"card": c.id}

    def cmd_pivot(self, card: str, index: list[str], columns: list[str], values: list[str], agg: str = "sum",
                  fill=None, name: str | None = None, bins: dict | None = None) -> dict:
        """`bins`: {col id: {"width": w} | {"count": n} | {"period": "month"…}} for key columns."""
        return self._derive("pivot", [card], {"index": index, "columns": columns, "values": values, "agg": agg,
                                              "fill": fill, "bins": bins or {}}, name)

    def cmd_melt(self, card: str, id_vars: list[str], value_vars: list[str] | None = None,
                 var_name: str = "variable", value_name: str = "value", name: str | None = None) -> dict:
        return self._derive("melt", [card], {"id_vars": id_vars, "value_vars": value_vars or [],
                                             "var_name": var_name, "value_name": value_name}, name)

    def cmd_group_by(self, card: str, keys: list[str], aggs: list[dict], name: str | None = None,
                     bins: dict | None = None) -> dict:
        """`bins`: {col id: {"width": w} | {"count": n} | {"period": "month"…}} for key columns."""
        return self._derive("group_by", [card], {"keys": keys, "aggs": aggs, "bins": bins or {}}, name)

    def cmd_join(self, left: str, right: str, on: list, how: str = "inner", suffixes=None,
                 name: str | None = None) -> dict:
        if how not in ("inner", "left", "right", "outer"):
            raise CommandError(f"Unknown join type {how}.")
        return self._derive("join", [left, right], {"on": on, "how": how,
                                                    "suffixes": suffixes or ["_left", "_right"]}, name)

    def cmd_concat(self, cards: list[str], name: str | None = None) -> dict:
        if len(cards) < 2:
            raise CommandError("Choose at least two tables to stack.")
        return self._derive("concat", cards, {}, name)

    def cmd_transpose(self, card: str, header: str | None = None, name: str | None = None) -> dict:
        return self._derive("transpose", [card], {"header": header}, name)

    def cmd_dedupe(self, card: str, subset: list[str] | None = None, keep: str = "first",
                   name: str | None = None) -> dict:
        return self._derive("dedupe", [card], {"subset": subset or [], "keep": keep}, name)

    def cmd_summary_stats(self, card: str, name: str | None = None) -> dict:
        return self._derive("summary", [card], {}, name)

    def _key_filter(self, src: TableCard, cid: str, value: Any, bin_spec: dict | None) -> dict:
        """The column filter selecting the source rows behind one key value of a group-by or
        pivot (a bin: its range, the upper end left out)."""
        if value is None or CT.is_missing(value):
            return {"kind": "null"}
        if not bin_spec:
            return {"kind": "values", "values": [E.jsonable(value)]}
        if bin_spec.get("period"):
            from .helpers import PERIODS
            start = pd.Timestamp(value)
            end = (pd.Period(start, PERIODS[bin_spec["period"]]) + 1).start_time
            return {"kind": "range", "min": start.isoformat(), "max": end.isoformat(), "below": True}
        from .helpers import nice_width
        w = float(bin_spec["width"]) if bin_spec.get("width") else \
            nice_width(src.df[src.cols.name(cid)].dropna(), int(bin_spec.get("count") or 10))
        start = float(value)
        return {"kind": "range", "min": start, "max": start + w, "below": True}

    def cmd_drill(self, card: str, row: int, col: str | None = None) -> dict:
        """Show the source rows behind one row of a group-by or pivot (and, for a pivot, one
        of its value columns) as column filters on the source table's view."""
        c = self.table(card)
        op = c.origin.get("recipe", {}).get("op") if c.derived else None
        if op not in ("group_by", "pivot"):
            raise CommandError("Only rows of a group-by or a pivot have source rows behind them.")
        r = c.origin["recipe"]
        src = self.table(r["inputs"][0])
        bins = r.get("bins") or {}
        keys = r["keys"] if op == "group_by" else r.get("index", [])
        if row not in c.df.index:
            raise CommandError("That row no longer exists.")
        filters: dict[str, dict] = {}
        for k in keys:
            if k not in src.cols.ids():
                raise CommandError("A column this table was made from no longer exists.")
            name = src.cols.name(k)
            spec = bins.get(k)
            out_name = name if not spec else (f"{name} ({spec['period']})" if spec.get("period") else f"{name} from")
            filters[k] = self._key_filter(src, k, c.df.at[row, out_name], spec)
        if op == "pivot" and col and col in c.cols.ids() and len(r.get("columns", [])) == 1:
            k = r["columns"][0]
            label = c.cols.name(col)
            spec = bins.get(k)
            values = src.df[src.cols.name(k)].dropna().unique()
            from .helpers import flat_columns
            match = [v for v in values if flat_columns(pd.DataFrame(columns=[v])).columns[0] == label]
            if spec and not spec.get("period"):
                try:
                    filters[k] = self._key_filter(src, k, float(label), spec)
                except ValueError:
                    pass
            elif match:
                filters[k] = {"kind": "values", "values": [E.jsonable(v) for v in match]}
        s = self._view_change(src.id)
        # the source rows behind this row, and no others: earlier column filters go
        s.view["filters"] = filters
        s.view.pop("linked", None)
        s._pos_cache = None
        s._mask_cache = None
        return {"card": src.id, "rows": self.view_count(s)}

    def cmd_linked_filter(self, plot: str, select: dict | None) -> dict:
        """Filter the views of a plot's table, and of the tables derived from it that have the
        same columns, to what is selected in the plot (no selection: remove the filters this
        plot set). select: {col id: {"range": [lo, hi]} | {"values": [...]}}."""
        p = self.card(plot)
        if not isinstance(p, PlotCard) or not p.input:
            raise CommandError("That is not a plot of a table.")
        src = self.table(p.input)
        targets = [src] + [self.cards[d] for d in self.dependents(src.id) if isinstance(self.cards[d], TableCard)]
        names = {cid: src.cols.name(cid) for cid in (select or {}) if cid in src.cols.ids()}
        changed = []
        for t in targets:
            linked = t.view.get("linked") or {}
            if not select and linked.get("plot") != plot:
                continue
            self.touch(t.id)
            for cid in linked.get("cols", []) if linked.get("plot") == plot else []:
                t.view.get("filters", {}).pop(cid, None)
            t.view.pop("linked", None)
            if select:
                cols = []
                for cid, sel in select.items():
                    tid = t.cols.id(names[cid]) if cid in names else None
                    if tid is None:
                        continue
                    if "range" in sel:
                        lo, hi = sel["range"]
                        dates = E.kind_of(t.df[names[cid]]) == "date"
                        if dates:
                            lo, hi = pd.Timestamp(lo, unit="ms").isoformat(), pd.Timestamp(hi, unit="ms").isoformat()
                        spec = {"kind": "range", "min": min(lo, hi), "max": max(lo, hi)}
                    else:
                        spec = {"kind": "values", "values": list(sel["values"])}
                    t.view.setdefault("filters", {})[tid] = spec
                    cols.append(tid)
                if cols:
                    t.view["linked"] = {"plot": plot, "name": p.name, "cols": cols}
            t._pos_cache = None
            t._mask_cache = None
            changed.append(t.id)
        return {"cards": changed}

    def cmd_fit_distributions(self, card: str, cols: list[str], families: list[str], by: str | None = None,
                              name: str | None = None, plots: bool = True) -> dict:
        """Fit the chosen number columns to the chosen families (SPEC 17.8): a fit table, and
        a plot of the fitted densities over the histogram and a Q–Q plot of the best family."""
        from .helpers import FIT_FAMILIES
        c = self.table(card)
        bad = [f for f in families if f not in FIT_FAMILIES]
        if bad:
            raise CommandError(f"Cannot fit {', '.join(bad)}; choose among {', '.join(FIT_FAMILIES)}.")
        for x in cols:
            if x not in c.cols.ids() or E.kind_of(c.df[c.cols.name(x)]) not in ("int", "float", "bool"):
                raise CommandError("Fit number columns only.")
        out = self._derive("fit", [card], {"cols": cols, "families": families, "by": by},
                           name or f"{c.name} fits")
        made = [out["card"]]
        if plots:
            ft = self.cards[out["card"]]
            for mark, label in (("fit", "fitted densities"), ("qq", "Q–Q plot")):
                p = self.cmd_new_plot(ft.id, spec={"mark": mark, "x": ft.cols.ids()[0], "y": [], "bins": 30},
                                      name=N.unique(f"{c.name} {label}", self.board_names()))
                made.append(p["card"])
        return {"card": out["card"], "cards": made}

    def cmd_pca(self, card: str, cols: list[str], name: str | None = None, **params) -> dict:
        """Principal components of the chosen number columns: a table with the components as new
        columns, and a pairs plot of them with the loadings as arrows. `params`: see pca_table."""
        c = self.table(card)
        for x in cols:
            if x not in c.cols.ids() or c.kind_of(x) not in ("int", "float"):
                raise CommandError("PCA uses number columns only.")
        bad = set(params) - set(R.PCA_PARAMS)
        if bad:
            raise CommandError(f"Unknown PCA setting {', '.join(sorted(bad))}.")
        out = self._derive("pca", [card], {"cols": cols, **params}, name)
        t = self.cards[out["card"]]
        color = t.colids.get("outlier") if params.get("method") == "rows" else None
        p = self.cmd_new_plot(t.id, spec={"mark": "pca", "x": None, "y": [], "color": color}, name=f"{t.name} plot")
        self.cards[p["card"]].w, self.cards[p["card"]].h = PCA_PLOT_SIZE
        return {"card": t.id, "plot": p["card"]}

    def cmd_use_fit(self, card: str, row: int, sample: str | None = None, n: int = 1000) -> dict:
        """Copy one fitted distribution into a Sample table as a new column of draws (into a
        new Sample table when none is given). The numbers are copied, not linked."""
        c = self.table(card)
        if not (c.derived and c.origin["recipe"].get("op") == "fit"):
            raise CommandError("That is not a fit table.")
        if row not in c.df.index or not c.df.at[row, "draw"]:
            raise CommandError("That row has no fitted distribution.")
        draw = "=" + str(c.df.at[row, "draw"])
        name = f"{c.df.at[row, 'column']} {str(c.df.at[row, 'family'])}"
        if sample is None:
            return self.cmd_new_sample_table(n=n, columns=[{"name": name, "text": draw}],
                                             name=N.unique(f"{c.name} draws", self.board_names()))
        s = self._sample_table(sample)
        cols = [{"name": x["name"], "text": x["text"]} for x in s.sample_columns()]
        taken = [x["name"] for x in cols] + (list(self.cards[s.origin["recipe"]["inputs"][0]].cols.names())
                                             if s.origin["recipe"]["inputs"] else [])
        cols.append({"name": N.unique(name, taken), "text": draw})
        self.cmd_edit_sample(sample, columns=cols)
        return {"card": sample}

    def cmd_apply_view_as_table(self, card: str, name: str | None = None) -> dict:
        c = self.table(card)
        params = {"filters": copy.deepcopy(c.view.get("filters", {})), "sort": copy.deepcopy(c.view.get("sort", []))}
        if c.view.get("rows"):
            self._view_mask(c)
            if c.row_filter_error:
                raise CommandError(f"The row filter has an error: {c.row_filter_error}")
            params["rows"] = copy.deepcopy(c.view["rows"])
        return self._derive("view", [card], params, name)

    def cmd_edit_recipe(self, card: str, params: dict) -> dict:
        c = self.table(card)
        if not c.derived:
            raise CommandError("This table has no recipe.")
        self.touch(card)
        recipe = c.origin["recipe"]
        for k, v in params.items():
            if k not in ("op", "inputs"):
                recipe[k] = v
        c.edited = None
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        if c.error:
            raise CommandError(c.error)
        return {}

    # -- formulas

    def _parse_formula(self, text: str, scope: F.Scope) -> dict:
        ast = F.parse(text, self.custom_specs())
        return F.resolve(ast, scope)

    def cmd_add_formula_column(self, card: str, name: str, text: str, after: str | None = None) -> dict:
        c = self.table(card)
        name = N.validate(name, c.cols.names(), what="column name")
        self.touch(card)
        cid = c.new_col_id()
        ast = self._parse_formula(text, self.scope(c, own=(name, cid)))
        if c.calc and len(c.df) * (len(c.cols.pairs) + 1) > CT.MAX_CELLS:
            raise CommandError(f"A calc table holds at most {CT.MAX_CELLS:,} cells.")
        f = {"col": cid, "name": name, "ast": ast, "text": text}
        if after is not None:
            if after not in c.cols.ids():
                raise CommandError("The column to place it after no longer exists.")
            f["after"] = after
        c.formulas.append(f)
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        if f.get("error"):
            raise CommandError(f["error"])
        return {"col": cid}

    def cmd_edit_formula_column(self, card: str, col: str, text: str | None = None, name: str | None = None) -> dict:
        c = self.table(card)
        f = next((f for f in c.formulas if f["col"] == col), None)
        if f is None:
            raise CommandError("That column is not a formula column.")
        self.touch(card)
        if name is not None and name != f["name"]:
            f["name"] = N.validate(name, [n for i, n in c.cols.pairs if i != col], what="column name")
        if text is not None:
            f["ast"] = self._parse_formula(text, self.scope(c, upto_col=col, own=(f["name"], col)))
            f["text"] = text
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        if f.get("error"):
            raise CommandError(f["error"])
        return {}

    def _check_loops(self) -> None:
        self.node_order()

    def cmd_new_calc_card(self, name: str = "", x=None, y=None) -> dict:
        cid = self.new_id()
        name = N.unique(N.validate(name, what="card name") if name else "calc", self.board_names())
        w, h = DEFAULT_CALC_SIZE
        if x is None or y is None:
            x, y = self._place(None, w, h)
        self.touch(cid)
        self.cards[cid] = CalcCard(cid, name, x=x, y=y, w=w, h=h)
        self.mark_dirty(cid)
        return {"card": cid}

    def _calc(self, card: str) -> CalcCard:
        c = self.card(card)
        if not isinstance(c, CalcCard):
            raise CommandError("That is not a calc card.")
        return c

    def cmd_add_calc_value(self, card: str, name: str, text: str) -> dict:
        c = self._calc(card)
        name = N.validate(name, self.board_names(), what="name")
        if not N.is_bare(name, F.FUNCTION_NAMES) and N.fold(name) in {N.fold(f) for f in F.FUNCTION_NAMES}:
            pass
        self.touch(card)
        c.next_value += 1
        vid = f"v{c.next_value}"
        v = {"id": vid, "name": name, "ast": None, "text": text}
        c.values.append(v)  # visible to its own scope for self-reference errors
        try:
            v["ast"] = self._parse_formula(text, self.scope(None))
        except F.FormulaError:
            c.values.pop()
            raise
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        return {"value": vid, "error": v.get("error")}

    def cmd_edit_calc_value(self, card: str, value: str, text: str | None = None, name: str | None = None) -> dict:
        c = self._calc(card)
        v = c.value(value)
        self.touch(card)
        if name is not None and name != v["name"]:
            v["name"] = N.validate(name, self.board_names(exclude=(card, value)), what="name")
            for d in self.dependents(card):
                self.dirty.add(d)
        if text is not None:
            v["ast"] = self._parse_formula(text, self.scope(None))
            v["text"] = text
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        return {"error": v.get("error")}

    def cmd_delete_calc_value(self, card: str, value: str) -> dict:
        c = self._calc(card)
        users = [self.cards[d].name for d in self.dependents(card)]
        self.touch(card)
        c.values = [v for v in c.values if v["id"] != value]
        self.mark_dirty(card)
        return {"warning": f"Used by {', '.join(users)}" if users else None}

    # -- cleaning (SPEC 17.3, docs/adr/0004)

    def cleaned_of(self, card: str) -> TableCard | None:
        """The first Cleaned table made from this table."""
        for c in self.cards.values():
            if isinstance(c, TableCard) and c.derived and c.origin["recipe"].get("op") == "clean" \
                    and c.origin["recipe"]["inputs"] == [card]:
                return c
        return None

    def _clean_target(self, card: str, dest: str, name: str | None = None) -> tuple[str, TableCard | None]:
        """("this", None) or ("cleaned", the Cleaned table to add steps to)."""
        c = self.table(card)
        is_clean = c.derived and c.origin["recipe"].get("op") == "clean"
        if dest == "auto":
            dest = "cleaned" if is_clean or self.cleaned_of(card) else "this"
        if dest == "this" and not is_clean:
            return "this", None
        if is_clean and dest in ("this", "cleaned"):
            return "cleaned", c
        if dest == "cleaned" and self.cleaned_of(card):
            return "cleaned", self.cleaned_of(card)
        out = self._derive("clean", [card], {"steps": []}, name)
        return "cleaned", self.cards[out["card"]]

    def _add_step(self, t: TableCard, step: dict) -> None:
        self.touch(t.id)
        steps = t.clean_steps()
        if step["kind"] == "column":
            names = list(t.df.columns) if t.df is not None else []
            step["ast"] = CL.parse_step(self, step["text"], names + [step["name"]],
                                        step["name"] if step.get("replace") else None)
        steps.append(step)
        t.edited = None
        self._check_loops()
        self.mark_dirty(t.id)
        self.recompute(only_upto=t.id)

    def cmd_clean_column(self, card: str, col: str, text: str, name: str | None = None, dest: str = "auto",
                         replace: bool = True) -> dict:
        """A cleaned version of a column, never changing the column itself: a formula column
        right after it ("this"), or a step of a Cleaned table ("cleaned": the existing one,
        or "new"), which replaces the column there unless `replace` is false."""
        c = self.table(card)
        if col not in c.cols.ids():
            raise CommandError("That column no longer exists.")
        cname = c.cols.name(col)
        where, t = self._clean_target(card, dest)
        if where == "this":
            new = name or N.unique(f"{cname} clean", c.cols.names())
            return {"card": card, **self.cmd_add_formula_column(card, new, text, after=col)}
        if t is not c:
            # the formula was written against this table; the Cleaned table has the same columns
            pass
        step = {"kind": "column", "name": cname if replace and not name else (name or f"{cname} clean"),
                "text": text, "replace": bool(replace and (not name or name == cname)), "after": cname,
                "enabled": True}
        self._add_step(t, step)
        return {"card": t.id}

    def cmd_clean_rows(self, card: str, what: str, cols: list[str] | None = None, keep: str = "good",
                       dest: str = "auto") -> dict:
        """Remove near-duplicate rows, or rows breaking a validation rule (keep "bad": only
        those), as a step of a Cleaned table."""
        c = self.table(card)
        if what not in ("near_duplicates", "invalid"):
            raise CommandError(f"Unknown row step {what}.")
        if dest == "this":
            dest = "auto"
        where, t = self._clean_target(card, "new" if keep == "bad" else ("cleaned" if dest == "auto" else dest),
                                      N.unique(f"{c.name} rule breaks", self.board_names()) if keep == "bad" else None)
        names = [c.cols.name(x) for x in (cols or [])]
        step = {"kind": "rows", "what": what, "cols": names, "keep": keep, "enabled": True}
        self._add_step(t, step)
        return {"card": t.id}

    def _clean_table(self, card: str) -> TableCard:
        c = self.table(card)
        if not (c.derived and c.origin["recipe"].get("op") == "clean"):
            raise CommandError(f"“{c.name}” is not a Cleaned table.")
        return c

    def cmd_edit_clean_step(self, card: str, index: int, text: str | None = None, name: str | None = None,
                            enabled: bool | None = None, replace: bool | None = None) -> dict:
        t = self._clean_table(card)
        steps = t.clean_steps()
        if not 0 <= index < len(steps):
            raise CommandError("That step no longer exists.")
        self.touch(card)
        st = steps[index]
        if enabled is not None:
            st["enabled"] = bool(enabled)
        if name is not None and st["kind"] == "column":
            st["name"] = name
        if replace is not None and st["kind"] == "column":
            st["replace"] = bool(replace)
        if text is not None and st["kind"] == "column":
            src = self.cards[t.origin["recipe"]["inputs"][0]]
            st["ast"] = CL.parse_step(self, text, list(src.df.columns) + [s.get("name") for s in steps
                                                                          if s["kind"] == "column"],
                                      st["name"] if st.get("replace") else None)
            st["text"] = text
        t.edited = None
        self._check_loops()
        self.mark_dirty(card)
        return {}

    def cmd_move_clean_step(self, card: str, index: int, to: int) -> dict:
        t = self._clean_table(card)
        steps = t.clean_steps()
        if not (0 <= index < len(steps) and 0 <= to < len(steps)):
            raise CommandError("That step no longer exists.")
        self.touch(card)
        steps.insert(to, steps.pop(index))
        t.edited = None
        self.mark_dirty(card)
        return {}

    def cmd_delete_clean_step(self, card: str, index: int) -> dict:
        t = self._clean_table(card)
        steps = t.clean_steps()
        if not 0 <= index < len(steps):
            raise CommandError("That step no longer exists.")
        self.touch(card)
        steps.pop(index)
        t.edited = None
        self.mark_dirty(card)
        return {}

    def cmd_map_values(self, card: str, col: str, groups: list[dict], dest: str = "auto",
                       map_name: str | None = None) -> dict:
        """Give the values of each group one spelling (Similar values, or chosen categories
        merged): a Mapping table (from, to) and a cleaned column that looks values up in it."""
        c = self.table(card)
        if col not in c.cols.ids():
            raise CommandError("That column no longer exists.")
        cname = c.cols.name(col)
        pairs: dict[str, str] = {}
        for g in groups:
            to = str(g["to"])
            for v in g["values"]:
                v = str(v["value"] if isinstance(v, dict) else v)
                if v != to:
                    pairs[v] = to
        if not pairs:
            raise CommandError("Choose at least one value to change.")
        # every value of the column, the unchanged ones mapped to themselves, so values the
        # mapping does not cover are the new ones (after a Reload, say)
        distinct = [str(v) for v in c.df[cname].dropna().astype(str).value_counts().index]
        if len(distinct) <= 100_000:
            pairs = {v: pairs.get(v, v) for v in distinct} | pairs
        mname = N.unique(map_name or f"{cname} map", self.board_names())
        # an ordinary table, not a calc table: keys may differ only by case ("gentoo", "Gentoo")
        m = self.cmd_new_table(name=mname, rows=len(pairs),
                               columns=[{"name": "from", "kind": "text"}, {"name": "to", "kind": "text"}],
                               data={"from": list(pairs), "to": list(pairs.values())})["card"]
        mt = self.cards[m]
        mt.x, mt.y = c.x - 0, c.y + c.h + 60
        self.recompute(only_upto=m)
        ref = N.quote_board(mname, F.FUNCTION_NAMES)
        text = f"=LOOKUP({N.quote_column(cname)}, {ref}[from], {ref}[to]) ?? {N.quote_column(cname)}"
        out = self.cmd_clean_column(card, col, text, dest=dest)
        return {**out, "map": m}

    def cmd_add_to_mapping(self, card: str, values: list[str]) -> dict:
        """Add values to a Mapping table, each mapped to itself until changed."""
        t = self._source(card)
        names = t.edited_cols.names()
        have = {str(v) for v in t.edited[names[0]].dropna()}
        new = [str(v) for v in values if str(v) not in have]
        if not new:
            return {"added": 0}
        n = len(t.edited)
        labels = self.cmd_insert_rows(card, pos=n, count=len(new))["labels"]
        ids = t.edited_cols.ids()
        self.cmd_paste_block(card, rows=labels, cols=ids[:2], values=[[v, v] for v in new])
        return {"added": len(new)}

    # -- calc tables (SPEC 8.3)

    def _calc_table(self, card: str) -> TableCard:
        c = self._source(card)
        if not c.calc:
            raise CommandError(f"“{c.name}” is not a calc table.")
        return c

    def _check_calc_shape(self, c: TableCard) -> None:
        n = len(c.edited) * (len(c.edited_cols.pairs) + len(c.formulas))
        if n > CT.MAX_CELLS:
            raise CommandError(f"A calc table holds at most {CT.MAX_CELLS:,} cells; this would make {n:,}.")
        rn = c.calc["rownames"]
        if rn not in c.edited_cols.ids():
            raise CommandError("The row-name column of this calc table is missing.")
        seen: dict = {}
        for v in c.edited[c.edited_cols.name(rn)].tolist():
            if CT.is_missing(v):
                continue
            key = float(v) if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool) \
                else N.fold(str(v))
            if key in seen:
                raise CommandError(f"Row names must be unique: “{E.jsonable(v)}” is used twice.")
            seen[key] = True

    def _row_users(self, card: str, labels: set[int]) -> str | None:
        """A message naming the formulas that refer to these rows of a calc table by name."""
        users: list[str] = []
        for c in self.cards.values():
            for where, ast in self._named_asts(c):
                if any(cid == card and lab in labels for cid, lab in F.row_refs(ast)):
                    users.append(where)
        if not users:
            return None
        c = self.cards[card]
        names = sorted({str(self._row_name(card, lab)) for lab in labels
                        if any(cid == card and x == lab for o in self.cards.values()
                               for _w, a in self._named_asts(o) for cid, x in F.row_refs(a))})
        rows = ", ".join(f"“{n}”" for n in names)
        return (f"Row{'s' if len(names) > 1 else ''} {rows} of {c.name} {'are' if len(names) > 1 else 'is'} used by "
                f"{', '.join(dict.fromkeys(users))}. Change those formulas first.")

    def _named_asts(self, c: Card) -> list[tuple[str, dict]]:
        out: list[tuple[str, dict]] = []
        if isinstance(c, TableCard):
            out += [(f"{c.name}[{f['name']}]", f["ast"]) for f in c.formulas if f.get("ast")]
            out += [(f"a format of {c.name}", r["ast"]) for r in c.view.get("formats", []) if r.get("ast")]
            if c.view.get("rows", {}).get("ast"):
                out.append((f"the row filter of {c.name}", c.view["rows"]["ast"]))
            for o in c.overrides():
                if o.get("ast"):
                    rn = self._row_name(c.id, o["row"])
                    row = F._render_key(rn, F.FUNCTION_NAMES) if rn is not None else "?"
                    col = c.cols.name(o["col"]) if o["col"] in c.cols.ids() else o["col"]
                    out.append((f"{c.name}{N.quote_column(col)}@{row}", o["ast"]))
        elif isinstance(c, CalcCard):
            out += [(v["name"], v["ast"]) for v in c.values if v.get("ast")]
        return out

    def _calc_edit(self, c: TableCard, row: int, col: str, text: Any) -> dict:
        """Typing into a calc table: “=…” is a formula for that cell; a value in a formula
        column overrides the column's formula; a value elsewhere is an ordinary edit."""
        if isinstance(text, str) and text.strip().startswith("=") and text.strip() != "=":
            return self.cmd_set_cell_formula(c.id, row, col, text)
        if row not in c.edited.index:
            raise CommandError("That row no longer exists.")
        if c.is_formula(col):
            self.touch(c.id)
            c.calc["cells"] = [o for o in c.overrides() if not (o["row"] == row and o["col"] == col)]
            if not (text is None or (isinstance(text, str) and not text.strip())):
                kind = E.kind_of(c.df[c.cols.name(col)]) if c.df is not None else "text"
                value = E.parse_value(text, kind if kind in E.KINDS else "text")
                c.calc["cells"].append({"row": row, "col": col, "value": value})
            self.mark_dirty(c.id)
            return {"changed": True}
        if c.override(row, col):
            self.touch(c.id)
            c.calc["cells"] = [o for o in c.overrides() if not (o["row"] == row and o["col"] == col)]
            self.mark_dirty(c.id)
            name = c.edited_cols.name(col)
            value = E.parse_value(text, E.kind_of(c.edited[name]))
            self._check_rule(c, col, value)
            prev = E.jsonable(c.edited.at[row, name])
            if value != prev:
                self._add_edit(c, {"op": "at", "row": row, "col": col, "value": value, "prev": prev})
            return {"changed": True}
        name = c.edited_cols.name(col)
        value = E.parse_value(text, E.kind_of(c.edited[name]))
        self._check_rule(c, col, value)
        prev = E.jsonable(c.edited.at[row, name])
        if value == prev:
            return {"changed": False}
        self._add_edit(c, {"op": "at", "row": row, "col": col, "value": value, "prev": prev})
        return {"changed": True}

    def cmd_set_cell_formula(self, card: str, row: int, col: str, text: str | None) -> dict:
        """Give one cell of a calc table its own formula (no text: remove it)."""
        c = self._calc_table(card)
        row = int(row)
        if row not in c.edited.index:
            raise CommandError("That row no longer exists.")
        if col not in c.cols.ids():
            raise CommandError("That column no longer exists.")
        if col == c.calc["rownames"]:
            raise CommandError("Row names are typed in, not computed: they are how formulas find the rows.")
        self.touch(card)
        c.calc["cells"] = [o for o in c.overrides() if not (o["row"] == row and o["col"] == col)]
        if text and text.strip().lstrip("=").strip():
            ast = self._parse_formula(text, self.scope(c, own=(c.cols.name(col), col)))
            c.calc["cells"].append({"row": row, "col": col, "ast": ast, "text": text})
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        return {"error": c.cell_errors.get((row, col))}

    def cmd_new_calc_table(self, name: str = "", rows: int = 5, columns: list[dict] | None = None,
                           data: dict | None = None, x=None, y=None) -> dict:
        """A blank calc table; its first column holds the row names."""
        if columns is None:
            columns = [{"name": "item", "kind": "text"}, {"name": "value", "kind": "float"}]
        if int(rows) * len(columns) > CT.MAX_CELLS:
            raise CommandError(f"A calc table holds at most {CT.MAX_CELLS:,} cells.")
        out = self.cmd_new_table(name=name or "calc table", rows=rows, columns=columns, data=data, x=x, y=y)
        c = self.cards[out["card"]]
        c.calc = {"rownames": c.base_cols.ids()[0], "cells": []}
        self._bring_edits_up_to_date(c)
        self._check_calc_shape(c)
        return out

    def cmd_copy_as_calc_table(self, card: str, rownames: str | None = None, name: str | None = None) -> dict:
        """Copy a table's current values into a new calc table (no link to the original)."""
        src = self.table(card)
        ids = src.cols.ids()
        rn = rownames or ids[0]
        if rn not in ids:
            raise CommandError("That column no longer exists.")
        if len(src.df) * len(ids) > CT.MAX_CELLS:
            raise CommandError(f"“{src.name}” has {len(src.df) * len(ids):,} cells; a calc table holds at most "
                               f"{CT.MAX_CELLS:,}.")
        df = src.df.copy()
        df.columns = [src.cols.name(i) for i in ids]
        c = self.add_table(df, name or f"{src.name} calc", near=card,
                           origin={"type": "source", "file": None, "blank": True})
        c.calc = {"rownames": c.base_cols.ids()[ids.index(rn)], "cells": []}
        self._bring_edits_up_to_date(c)
        self._check_calc_shape(c)
        return {"card": c.id}

    def cmd_promote_cell_formulas(self, card: str, col: str, text: str) -> dict:
        """Turn the cells of a column that share one formula into the column's formula. The
        other cells keep what they show: their values and formulas become overrides."""
        c = self._calc_table(card)
        if c.is_formula(col):
            raise CommandError("This column already has a formula.")
        if col == c.calc["rownames"]:
            raise CommandError("Row names are typed in, not computed.")
        namer = self.namer(c)
        same = [o for o in c.overrides() if o["col"] == col and o.get("ast") and F.render(o["ast"], namer) == text]
        if not same:
            raise CommandError("No cell of this column has that formula.")
        self.touch(card)
        name = c.edited_cols.name(col)
        keep = {o["row"] for o in c.overrides() if o["col"] == col}
        values = c.edited[name]
        cells = [o for o in c.overrides() if o not in same]
        for r in c.edited.index:
            if r not in keep and not CT.is_missing(values.at[r]):
                cells.append({"row": int(r), "col": col, "value": E.jsonable(values.at[r])})
        c.calc["cells"] = cells
        self._add_edit(c, {"op": "delete_columns", "cols": [col]})
        c.formulas.append({"col": col, "name": name, "ast": same[0]["ast"], "text": text})
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        return {}

    def calc_meta(self, c: TableCard) -> dict:
        namer = self.namer(c)
        cells = []
        groups: dict[tuple[str, str], int] = {}
        for o in c.overrides():
            if o.get("ast"):
                try:
                    text = F.render(o["ast"], namer)
                except Exception:  # noqa: BLE001 - a deleted reference: keep what was typed
                    text = o.get("text", "")
                if o["col"] not in {f["col"] for f in c.formulas} and o["col"] in c.cols.ids():
                    groups[(o["col"], text)] = groups.get((o["col"], text), 0) + 1
            else:
                text = None
            cells.append({"row": o["row"], "col": o["col"], "text": text, "value": E.jsonable(o.get("value")),
                          "error": c.cell_errors.get((o["row"], o["col"])), "rowname": self._row_name(c.id, o["row"])})
        keys = {(o["row"], o["col"]) for o in c.overrides()}
        errors = [{"row": r, "col": col, "error": msg, "rowname": self._row_name(c.id, r)}
                  for (r, col), msg in c.cell_errors.items() if (r, col) not in keys][:500]
        suggest = [{"col": col, "text": text, "count": n} for (col, text), n in groups.items()
                   if n >= 2 and "@" not in text]
        return {"rownames": c.calc["rownames"], "cells": cells, "errors": errors, "suggest": suggest,
                "max_cells": CT.MAX_CELLS}

    # -- custom functions

    def custom_specs(self) -> dict:
        """NAME -> {"id", "params"} for the parser."""
        return {f["name"]: {"id": fid, "params": f["params"]} for fid, f in self.functions.items()}

    def _function_closure(self, fids: set[str]) -> set[str]:
        """`fids` and every function that calls one of them, directly or not."""
        out = set(fids)
        grew = True
        while grew:
            grew = False
            for fid, f in self.functions.items():
                if fid not in out and F.function_refs(f.get("ast")) & out:
                    out.add(fid)
                    grew = True
        return out

    def _card_asts(self, c: Card) -> list[dict]:
        if isinstance(c, TableCard):
            return [f["ast"] for f in c.formulas if f.get("ast")] + \
                   [r["ast"] for r in c.view.get("formats", []) if r.get("ast")] + \
                   [o["ast"] for o in c.overrides() if o.get("ast")]
        if isinstance(c, CalcCard):
            return [v["ast"] for v in c.values if v.get("ast")]
        return []

    def function_users(self, fids: set[str]) -> set[str]:
        """Cards whose formulas call one of `fids` (or a function that does)."""
        if not fids:
            return set()
        closure = self._function_closure(set(fids))
        return {c.id for c in self.cards.values() if any(F.function_refs(a) & closure for a in self._card_asts(c))}

    def _check_function_name(self, name: str, exclude: str | None = None) -> str:
        s = N.normalize(name)
        if not s:
            raise CommandError("The function needs a name.")
        if not _FUNC_NAME_RE.match(s):
            raise CommandError("A function name is one word: letters, digits and _, starting with a letter.")
        up = s.upper()
        if up in F.FUNCTIONS:
            raise CommandError(f"{up} is a built-in function; choose another name.")
        if s.lower() in N.KEYWORDS:
            raise CommandError(f"“{s}” is a keyword; choose another name.")
        for fid, f in self.functions.items():
            if fid != exclude and N.fold(f["name"]) == N.fold(up):
                raise CommandError(f"There is already a function called {f['name']}.")
        return up

    def _check_params(self, params: list[dict], fdef: dict) -> list[dict]:
        out: list[dict] = []
        names: list[str] = []
        old = {p["id"] for p in fdef.get("params", [])}
        used: set[str] = set()
        for p in params:
            pname = N.validate(p.get("name", ""), names, what="variable name")
            kind = p.get("kind") or "any"
            if kind not in F.PARAM_KINDS:
                raise CommandError(f"Unknown variable type {kind}.")
            pid = p.get("id")
            if pid not in old or pid in used:
                fdef["next_param"] = fdef.get("next_param", 0) + 1
                pid = f"p{fdef['next_param']}"
            used.add(pid)
            names.append(pname)
            out.append({"id": pid, "name": pname, "kind": kind})
        return out

    def _function_namer(self, params: list[dict]) -> F.Namer:
        nm = self.namer(None)
        pnames = {p["id"]: p["name"] for p in params}
        nm.col = lambda pid: pnames.get(pid, pid)
        return nm

    def parse_function_body(self, text: str, params: list[dict], fid: str, name: str) -> dict:
        scope = F.Scope(cols={p["name"]: p["id"] for p in params}, board=lambda n: None,
                        table_cols=lambda c: {}, function_body=True)
        custom = self.custom_specs()
        custom = {k: v for k, v in custom.items() if v["id"] != fid}
        custom[name] = {"id": fid, "params": params}
        ast = F.resolve(F.parse(text, custom), scope)
        calls = F.function_refs(ast)
        seen: set[str] = set()
        while calls - seen:
            x = (calls - seen).pop()
            seen.add(x)
            if x == fid:
                raise F.FormulaError(f"{name} would call itself.")
            calls |= F.function_refs(self.functions.get(x, {}).get("ast"))
        saved = self.functions.get(fid)
        self.functions[fid] = {"id": fid, "name": name, "params": params, "ast": ast}
        try:
            F.compile_function_body(ast, params, self._function_namer(params))
        finally:
            if saved is None:
                del self.functions[fid]
            else:
                self.functions[fid] = saved
        return ast

    def cmd_define_function(self, name: str, params: list[dict], text: str, doc: str = "", notes: str = "") -> dict:
        self.touch("@functions")
        self.next_func += 1
        fid = f"u{self.next_func}"
        fdef: dict = {"id": fid, "next_param": 0}
        fname = self._check_function_name(name)
        ps = self._check_params(params, fdef)
        ast = self.parse_function_body(text, ps, fid, fname)
        fdef.update(name=fname, params=ps, ast=ast, text=text, doc=doc or "", notes=notes or "")
        self.functions[fid] = fdef
        return {"function": fid, "name": fname}

    def cmd_edit_function(self, function: str, name: str | None = None, params: list[dict] | None = None,
                          text: str | None = None, doc: str | None = None, notes: str | None = None) -> dict:
        if function not in self.functions:
            raise CommandError("That function no longer exists.")
        self.touch("@functions")
        users_before = self.function_users({function})
        f = copy.deepcopy(self.functions[function])
        if name is not None:
            f["name"] = self._check_function_name(name, exclude=function)
        if params is not None:
            f["params"] = self._check_params(params, f)
        if text is not None or params is not None or name is not None:
            body = text if text is not None else F.render(f["ast"], self._function_namer(self.functions[function]["params"]))
            f["ast"] = self.parse_function_body(body, f["params"], function, f["name"])
            f["text"] = body
        if doc is not None:
            f["doc"] = doc
        if notes is not None:
            f["notes"] = notes
        self.functions[function] = f
        for u in users_before | self.function_users({function}):
            self.mark_dirty(u)
        return {"name": f["name"]}

    def cmd_delete_function(self, function: str) -> dict:
        if function not in self.functions:
            raise CommandError("That function no longer exists.")
        users = self.function_users({function})
        callers = [g["name"] for gid, g in self.functions.items()
                   if gid != function and function in F.function_refs(g.get("ast"))]
        if users or callers:
            names = sorted(self.cards[u].name for u in users) + callers
            raise CommandError(f"{self.functions[function]['name']} is used by {', '.join(names)}. "
                               "Change those formulas first.")
        self.touch("@functions")
        del self.functions[function]
        return {}

    def functions_meta(self) -> list[dict]:
        out = []
        for fid, f in self.functions.items():
            try:
                text = F.render(f["ast"], self._function_namer(f["params"]))
            except Exception:  # noqa: BLE001
                text = f.get("text", "")
            out.append({"id": fid, "name": f["name"], "params": f["params"], "text": text, "doc": f.get("doc", ""),
                        "notes": f.get("notes", ""), "users": sorted(self.cards[u].name for u in self.function_users({fid}))})
        return out

    # -- solver

    def node_ancestors(self, n: tuple) -> set[tuple]:
        seen: set[tuple] = set()
        stack = [n]
        while stack:
            for d in self.node_deps(stack.pop()):
                if d not in seen:
                    seen.add(d)
                    stack.append(d)
        return seen

    def solver_candidates(self, card: str, value: str) -> list[dict]:
        """Tables the objective depends on whose cells the solver could change."""
        c = self._calc(card)
        c.value(value)
        self.recompute()
        anc = self.node_ancestors(("v", card, value))
        out = []
        for t in self.cards.values():
            if not isinstance(t, TableCard) or t.derived or ("b", t.id) not in anc or t.edited is None:
                continue
            cols = []
            for i, n in t.edited_cols.pairs:
                k = E.kind_of(t.edited[n])
                if k in ("float", "int"):
                    cols.append({"id": i, "name": n, "kind": k,
                                 "preview": [E.jsonable(x) for x in t.edited[n].head(3)]})
            out.append({"card": t.id, "name": t.name, "blank": bool(t.origin.get("blank")),
                        "rows": len(t.edited), "columns": cols})
        out.sort(key=lambda x: (not x["blank"], x["rows"]))
        return out

    def cmd_save_solver(self, setup: dict, solver: str | None = None) -> dict:
        from . import solver as SV
        setup = SV.clean_setup(self, setup)
        self.touch("@solvers")
        if solver is None or solver not in self.solvers:
            self.next_solver += 1
            solver = f"s{self.next_solver}"
        setup["id"] = solver
        setup["last"] = self.solvers.get(solver, {}).get("last")
        self.solvers[solver] = setup
        return {"solver": solver}

    def cmd_delete_solver(self, solver: str) -> dict:
        self.touch("@solvers")
        self.solvers.pop(solver, None)
        return {}

    def cmd_run_solver(self, setup: dict | None = None, solver: str | None = None) -> dict:
        """Optimise the variable cells for the objective; the new values are one undoable step."""
        from . import solver as SV
        if setup is None:
            if solver not in self.solvers:
                raise CommandError("That solver setup no longer exists.")
            setup = self.solvers[solver]
        result = SV.run(self, SV.clean_setup(self, setup))
        if solver in self.solvers:
            self.touch("@solvers")
            self.solvers[solver]["last"] = {k: result[k] for k in ("status", "message", "before", "after",
                                                                   "evaluations", "seconds")}
        return result

    # -- analysis

    def cmd_count_duplicates(self, card: str, cols: list[str] | None = None) -> dict:
        c = self.table(card)
        names = [c.cols.name(x) for x in cols] if cols else None
        dup = c.df.duplicated(subset=names, keep=False)
        extra = c.df.duplicated(subset=names, keep="first")
        return {"rows_in_groups": int(dup.sum()), "extra_copies": int(extra.sum()), "rows": len(c.df)}

    def cmd_add_conditional_format(self, card: str, rule: dict) -> dict:
        c = self._view_change(card)
        rule = dict(rule)
        if rule.get("kind") == "formula":
            ast = self._parse_formula(rule.get("text", ""), self.scope(self.table(card)))
            rule["ast"] = ast
        c.view.setdefault("formats", [])
        n = 1 + max([int(r["id"][1:]) for r in c.view["formats"]] or [0])
        rule["id"] = f"f{n}"
        c.view["formats"].append(rule)
        c.fmt_cache = {}
        self._check_loops()
        return {"rule": rule["id"]}

    def cmd_remove_conditional_format(self, card: str, rule: str) -> dict:
        c = self._view_change(card)
        c.view["formats"] = [r for r in c.view.get("formats", []) if r["id"] != rule]
        c.fmt_cache = {}
        return {}

    # -- Sample tables (SPEC 17.6, docs/adr/0002)

    def _sample_columns(self, columns: list[dict], start: list[str]) -> list[dict]:
        """Columns with their formulas parsed in order (each may use the ones before it)."""
        out: list[dict] = []
        names = list(start)
        for col in columns:
            name = N.validate(col.get("name", ""), names, what="column name")
            text = str(col.get("text", "")).strip()
            if not text.lstrip("=").strip():
                raise CommandError(f"Column {N.quote_column(name)} needs a formula, such as =NORMAL(0, 1).")
            ast = CL.parse_step(self, text, names, None)
            out.append({"name": name, "text": text, "ast": ast})
            names.append(name)
        return out

    def _check_sample(self, n: int, resample: dict | None, source: str | None) -> dict | None:
        if not 1 <= int(n) <= SA.MAX_ROWS:
            raise CommandError(f"A Sample table has from 1 to {SA.MAX_ROWS:,} rows.")
        if resample is None:
            return None
        mode = resample.get("mode", "plain")
        if mode not in ("plain", "strata", "block"):
            raise CommandError(f"Unknown resampling {mode}.")
        out = {"mode": mode}
        if mode == "strata":
            src = self.table(source)
            by = resample.get("by")
            if by in src.cols.ids():
                by = src.cols.name(by)
            if by not in src.cols.names():
                raise CommandError("Choose the column whose groups each keep their size.")
            out["by"] = by
        if mode == "block":
            out["block"] = max(1, int(resample.get("block") or 10))
        return out

    def cmd_new_sample_table(self, n: int = 1000, columns: list[dict] | None = None, source: str | None = None,
                             resample: dict | None = None, seed: int | None = None, name: str | None = None,
                             x=None, y=None) -> dict:
        """A table of random draws: N rows, or a bootstrap resample of `source` (resample:
        {"mode": "plain" | "strata" | "block", "by": column, "block": rows}), plus columns
        whose formulas may draw (NORMAL, CHOICE, RESAMPLE…)."""
        if source is not None:
            src = self.table(source)
            resample = resample or {"mode": "plain"}
            start = list(src.cols.names())
            n = n if n else len(src.df)
        else:
            resample, start = None, []
        rs = self._check_sample(n, resample, source)
        cols = self._sample_columns(columns or [], start)
        if source is None and not cols:
            raise CommandError("Give the Sample table at least one column, such as x =NORMAL(0, 1).")
        recipe = {"op": "sample", "inputs": [source] if source else [], "n": int(n),
                  "seed": int(seed) if seed is not None else int(np.random.default_rng().integers(1, 2**31 - 1)),
                  "columns": cols, "resample": rs, "corr": None}
        nm = name or (f"{self.cards[source].name} resample" if source else "sample")
        c = self.add_table(None, nm, origin={"type": "derived", "recipe": recipe}, near=source, x=x, y=y)
        self._check_loops()
        self.recompute(only_upto=c.id)
        if c.error:
            raise CommandError(c.error)
        return {"card": c.id}

    def _sample_table(self, card: str) -> TableCard:
        c = self.card(card)
        if not (isinstance(c, TableCard) and c.derived and c.origin["recipe"].get("op") == "sample"):
            raise CommandError("That is not a Sample table.")
        return c

    def cmd_edit_sample(self, card: str, n: int | None = None, columns: list[dict] | None = None,
                        resample: dict | None = None, corr: dict | None = None, seed: int | None = None,
                        no_corr: bool = False) -> dict:
        """Change a Sample table: rows, columns, resampling, seed, rank correlation
        (corr: {"cols": [column names], "matrix": [[…]]}; no_corr: remove it)."""
        c = self._sample_table(card)
        r = c.origin["recipe"]
        self.touch(card)
        src = self.cards.get(r["inputs"][0]) if r["inputs"] else None
        if n is not None:
            self._check_sample(n, None, None)
            r["n"] = int(n)
        if resample is not None and src is not None:
            r["resample"] = self._check_sample(r["n"], resample, src.id)
        if seed is not None:
            r["seed"] = int(seed)
        if columns is not None:
            r["columns"] = self._sample_columns(columns, list(src.cols.names()) if src else [])
        if no_corr:
            r["corr"] = None
        elif corr is not None:
            names = [x["name"] for x in r["columns"]] + (list(src.cols.names()) if src else [])
            missing = [x for x in corr.get("cols", []) if x not in names]
            if missing:
                raise CommandError(f"No column {', '.join(N.quote_column(x) for x in missing)} in this table.")
            try:
                SA.check_corr(corr["cols"], corr["matrix"])
            except SA.SampleError as e:
                raise CommandError(str(e)) from None
            r["corr"] = {"cols": list(corr["cols"]), "matrix": [[float(v) for v in row] for row in corr["matrix"]]}
        c.edited = None
        self._check_loops()
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        if c.error:
            raise CommandError(c.error)
        return {}

    def cmd_redraw(self, card: str) -> dict:
        """Draw a Sample table again with a new seed."""
        self._sample_table(card)
        seed = int(np.random.default_rng().integers(1, 2**31 - 1))
        return {**self.cmd_edit_sample(card, seed=seed), "seed": seed}

    # -- Simulations (SPEC 17.7, docs/adr/0003)

    def _check_simulation(self, driver: str, sets: list[dict], record: list[dict], solver: str | None) -> tuple:
        d = self.table(driver)
        clean_sets = []
        for i in sets:
            kind = i.get("kind")
            t = self.table(i.get("card"))
            if t.derived:
                raise CommandError(f"“{t.name}” is computed from other tables; a Simulation changes tables you "
                                   "type into.")
            if kind == "cell":
                if i.get("col") not in t.edited_cols.ids():
                    raise CommandError(f"Choose a column of “{t.name}” to set on each run.")
                if i.get("from") not in d.df.columns:
                    raise CommandError(f"Choose the column of “{d.name}” its values come from.")
                clean_sets.append({"kind": "cell", "card": t.id, "col": i["col"], "row": i.get("row"),
                                   "from": i["from"]})
            elif kind == "resample":
                mode = i.get("mode", "plain")
                by = t.cols.name(i["by"]) if mode == "strata" and i.get("by") in t.cols.ids() else None
                if mode == "strata" and by is None:
                    raise CommandError("Choose the column whose groups each keep their size.")
                clean_sets.append({"kind": "resample", "card": t.id, "from": i.get("from") or None,
                                   "seed": int(i.get("seed") or 1), "by": by,
                                   "block": int(i["block"]) if mode == "block" else None})
            else:
                raise CommandError(f"Unknown input {kind}.")
        clean_rec = []
        for o in record:
            c = self._calc(o.get("card"))
            v = c.value(o.get("value"))
            clean_rec.append({"card": c.id, "value": v["id"], "name": v["name"]})
        if solver is not None and solver not in self.solvers:
            raise CommandError("That solver setup no longer exists.")
        return clean_sets, clean_rec

    def cmd_new_simulation(self, driver: str, set: list[dict], record: list[dict], solver: str | None = None,
                           name: str | None = None) -> dict:
        """A Simulation over the rows of `driver`. set: inputs changed on each run,
        {"kind": "cell", "card", "col", "row"?, "from": driver column} or {"kind": "resample",
        "card", "from"?: replicate column, "seed", "by"?, "block"?}; record: [{"card", "value"}]
        calc values kept from each run; solver: a saved solver setup run before recording."""
        sets, rec = self._check_simulation(driver, set, record, solver)
        recipe = {"op": "simulate", "inputs": [driver], "set": sets, "record": rec, "solver": solver}
        c = self.add_table(None, name or f"{self.cards[driver].name} simulation",
                           origin={"type": "derived", "recipe": recipe}, near=driver)
        self._check_loops()
        self.recompute(only_upto=c.id)
        return {"card": c.id}

    def _simulation(self, card: str) -> TableCard:
        c = self.card(card)
        if not (isinstance(c, TableCard) and c.derived and c.origin["recipe"].get("op") == "simulate"):
            raise CommandError("That is not a Simulation.")
        return c

    def cmd_edit_simulation(self, card: str, set: list[dict] | None = None, record: list[dict] | None = None,
                            solver: str | None = None, no_solver: bool = False) -> dict:
        c = self._simulation(card)
        r = c.origin["recipe"]
        sets, rec = self._check_simulation(r["inputs"][0], set if set is not None else r["set"],
                                           record if record is not None else r["record"],
                                           None if no_solver else (solver or r.get("solver")))
        self.touch(card)
        r["set"], r["record"] = sets, rec
        r["solver"] = None if no_solver else (solver or r.get("solver"))
        c.sim = None
        c.edited = None
        self._check_loops()
        self.mark_dirty(card)
        return {}

    def cmd_run_simulation(self, card: str) -> dict:
        """Run every row of the driver table (a stop request keeps the runs done, marked partial)."""
        c = self._simulation(card)
        self.recompute()
        self.touch(card)
        self.stop_flag = False
        try:
            out = SIM.run(self, c, lambda: getattr(self, "stop_flag", False),
                          lambda label: self.on_progress(card, label))
        except SIM.SimulationError as e:
            raise CommandError(str(e)) from None
        finally:
            self.stop_flag = False
        self.recompute()
        c.sim = out
        c.edited = None
        self.mark_dirty(card)
        self.recompute(only_upto=card)
        # versions now, after recomputing what the runs changed: later changes make it out of date
        c.sim["versions"] = {x: self.cards[x].version for x in SIM.watched(c.origin["recipe"]) if x in self.cards}
        return {k: v for k, v in out.items() if k not in ("result", "versions")}

    # -- number tiles and text cards (SPEC 17.5)


    def cmd_pin_value(self, card: str, value: str, x=None, y=None) -> dict:
        """Show a calc value on the board as a large number."""
        c = self._calc(card)
        v = c.value(value)
        cid = self.new_id()
        name = N.unique(f"{v['name']} tile", self.board_names())
        t = TileCard(cid, name, x=x if x is not None else c.x + c.w + 60, y=y if y is not None else c.y, w=240, h=140)
        t.calc, t.value = card, value
        self.touch(cid)
        self.cards[cid] = t
        return {"card": cid}

    def cmd_set_tile_format(self, card: str, fmt: dict | None) -> dict:
        t = self.card(card)
        if not isinstance(t, TileCard):
            raise CommandError("That is not a number tile.")
        self.touch(card)
        t.fmt = {k: v for k, v in (fmt or {}).items() if k in ("decimals", "percent", "thousands", "sci", "unit")}
        return {}

    def cmd_new_text_card(self, text: str = "", name: str = "", x=None, y=None) -> dict:
        cid = self.new_id()
        name = N.unique(N.validate(name, what="card name") if name else "notes", self.board_names())
        w, h = DEFAULT_TEXT_SIZE
        if x is None or y is None:
            x, y = self._place(None, w, h)
        t = TextCard(cid, name, x=x, y=y, w=w, h=h)
        t.text = self._card_text(text)
        self.touch(cid)
        self.cards[cid] = t
        return {"card": cid}

    def cmd_edit_text(self, card: str, text: str) -> dict:
        t = self.card(card)
        if not isinstance(t, TextCard):
            raise CommandError("That is not a text card.")
        text = self._card_text(text)
        if text != t.text:
            self.touch(card)
            t.text = text
            t.version += 1
        return {}

    @staticmethod
    def _card_text(text) -> str:
        text = "" if text is None else str(text)
        if len(text) > MAX_TEXT_CHARS:
            raise CommandError(f"A text card holds at most {MAX_TEXT_CHARS:,} characters.")
        return text

    # -- plots

    def cmd_new_plot(self, card: str, spec: dict | None = None, name: str | None = None) -> dict:
        src = self.table(card)
        cid = self.new_id()
        nm = N.unique(N.validate(name, what="card name") if name else f"{src.name} plot", self.board_names())
        w, h = DEFAULT_PLOT_SIZE
        x, y = self._place(card, w, h)
        p = PlotCard(cid, nm, x=x, y=y, w=w, h=h)
        p.input = card
        if spec:
            p.spec.update(spec)
        else:
            num = [i for i, n in src.cols.pairs if src.kind_of(i) in ("int", "float")]
            p.spec.update(x=num[0] if num else src.cols.ids()[0], y=num[1:2] if len(num) > 1 else [])
        self.touch(cid)
        self.cards[cid] = p
        self.mark_dirty(cid)
        return {"card": cid}

    def cmd_edit_plot(self, card: str, spec: dict) -> dict:
        p = self.card(card)
        if not isinstance(p, PlotCard):
            raise CommandError("That is not a plot.")
        self.touch(card)
        p.spec.update(spec)
        self.mark_dirty(card)
        return {}

    def cmd_set_plot_input(self, card: str, input: str) -> dict:
        """Point a plot at another table, keeping columns that exist there by name."""
        p = self.card(card)
        new = self.table(input)
        old = self.cards.get(p.input) if p.input else None
        self.touch(card)

        def remap(cid):
            if cid is None or not isinstance(old, TableCard) or cid not in old.cols.ids():
                return None
            return new.cols.id(old.cols.name(cid))

        spec = dict(p.spec)
        spec["x"] = remap(spec.get("x"))
        spec["y"] = [m for m in (remap(c) for c in spec.get("y", [])) if m]
        spec["color"] = remap(spec.get("color"))
        spec["size"] = remap(spec.get("size"))
        for k in ("points", "vars", "logs"):
            spec[k] = [m for m in (remap(c) for c in spec.get(k) or []) if m]
        for k in ("facet_col", "facet_row", "facet_wrap"):
            spec[k] = remap(spec.get(k))
        if spec["x"] is None:
            num = [i for i, _ in new.cols.pairs if new.kind_of(i) in ("int", "float")]
            spec["x"] = num[0] if num else new.cols.ids()[0]
            if not spec["y"] and spec.get("mark") not in ("histogram",):
                spec["y"] = [i for i in num if i != spec["x"]][:1]
        p.spec = spec
        p.input = input
        self.mark_dirty(card)
        return {}

    # ---- meta for the UI --------------------------------------------------------------

    def meta(self) -> dict:
        out = []
        edges = self.edges()
        for c in self.cards.values():
            d: dict = {"id": c.id, "kind": c.kind, "name": c.name, "x": c.x, "y": c.y, "w": c.w, "h": c.h,
                       "version": c.version, "error": c.error, "dirty": c.id in self.dirty, "epoch": self.epoch}
            if isinstance(c, TableCard):
                formulas = {f["col"]: f for f in c.formulas}
                cols = []
                if c.df is not None:
                    for i, n in c.cols.pairs:
                        f = formulas.get(i)
                        cols.append({"id": i, "name": n, "kind": E.kind_of(c.df[n]), "rule": c.rules.get(i),
                                     "formula": f.get("text") if f else None,
                                     "formula_error": f.get("error") if f else None,
                                     "width": c.view.get("widths", {}).get(i)})
                if c.calc:
                    d["calc"] = self.calc_meta(c)
                if c.derived and c.origin["recipe"].get("op") == "simulate":
                    r = c.origin["recipe"]
                    info = {k: v for k, v in (c.sim or {}).items() if k not in ("result", "versions")}
                    watched = [x for x in SIM.watched(r) if x in self.cards]
                    if c.sim and c.sim.get("versions") is None and not any(x in self.dirty for x in watched):
                        c.sim["versions"] = {x: self.cards[x].version for x in watched}   # results saved with the board
                    stale = bool(c.sim) and any(self.cards[x].version != v
                                                for x, v in (c.sim.get("versions") or {}).items() if x in self.cards)
                    d["simulation"] = {"set": r.get("set", []), "record": r.get("record", []),
                                       "outputs": SIM.output_columns(self, r), "solver": r.get("solver"),
                                       "last": info or None, "stale": stale}
                if c.derived and c.origin["recipe"].get("op") == "sample":
                    r = c.origin["recipe"]
                    reports = getattr(c, "sample_report", [])
                    d["sample"] = {"n": r.get("n"), "seed": r.get("seed"), "resample": r.get("resample"),
                                   "corr": r.get("corr"),
                                   "columns": [{"name": col["name"], "text": col["text"],
                                                "error": (reports[i] if i < len(reports) else {}).get("error")}
                                               for i, col in enumerate(r.get("columns", []))]}
                if c.clean_steps() or (c.derived and c.origin["recipe"].get("op") == "clean"):
                    reports = getattr(c, "clean_report", [])
                    d["clean"] = [{**{k: v for k, v in st.items() if k != "ast"},
                                   **(reports[i] if i < len(reports) else {})}
                                  for i, st in enumerate(c.clean_steps())]
                d.update(origin={k: v for k, v in c.origin.items() if k != "detached_from"},
                         derived=c.derived, frozen=c.frozen, blank=self.is_blank(c),
                         nrows=0 if c.df is None else len(c.df),
                         nview=0 if c.df is None else self.view_count(c),
                         columns=cols, view=copy.deepcopy(c.view),   # copied: the ASTs are stripped below
                         edits=len(c.edits), import_changes=c.import_changes,
                         uses=({k: sorted(v) for k, v in R.input_columns_used(c.origin["recipe"]).items()}
                               if c.derived else {}))
                for r in d["view"].get("formats", []):
                    r.pop("ast", None)
                if c.view.get("rows"):
                    if c.df is not None:
                        self._view_mask(c)
                    try:
                        text = F.render(c.view["rows"]["ast"], self.namer(c))
                    except Exception:  # noqa: BLE001 - a deleted column: keep the stored text
                        text = c.view["rows"]["text"]
                    d["view"]["rows"] = {"text": text, "error": getattr(c, "row_filter_error", None)}
                d["view"] = json.loads(json.dumps(d["view"], default=str))
            elif isinstance(c, PlotCard):
                d.update(input=c.input, spec=c.spec)
            elif isinstance(c, CalcCard):
                d.update(values=[{k: v.get(k) for k in ("id", "name", "text", "value", "error")} for v in c.values])
            elif isinstance(c, TileCard):
                d.update(calc=c.calc, value=c.value, fmt=c.fmt)
            elif isinstance(c, TextCard):
                d.update(text=c.text)
            out.append(d)
        return {"cards": out, "edges": edges, "functions": self.functions_meta(),
                "solvers": list(copy.deepcopy(list(self.solvers.values()))),
                "can_undo": bool(self.undo_stack), "can_redo": bool(self.redo_stack),
                "undo_label": self.undo_stack[-1][0] if self.undo_stack else None,
                "redo_label": self.redo_stack[-1][0] if self.redo_stack else None,
                "path": self.path, "modified": self.modified, "epoch": self.epoch}

    def changes(self, card: str) -> list[dict]:
        c = self.card(card)
        if not isinstance(c, TableCard) or c.derived:
            return []
        cols = c.base_cols.copy()
        out = []
        for e in c.edits:
            try:
                code = E.code(e, cols, f"block_{e['n']}")
                desc = E.describe(e, cols)
                df_dummy = None
                _advance_cols(cols, e)
            except E.EditError as ex:
                code, desc = f"# {ex}", str(ex)
            out.append({"n": e["n"], "op": e["op"], "description": desc, "code": code,
                        "revertable": E.invert(e) is not None, "t": e.get("t")})
            del df_dummy
        return out


def _place_formulas(pairs: list[tuple[str, str]], formulas: list[dict]) -> list[tuple[str, str]]:
    """Columns in display order: formula columns placed after the column they name in
    "after" (another formula column too), the rest at the end in the order they were made."""
    out = list(pairs)
    todo = list(formulas)
    while todo:
        placed = False
        for f in list(todo):
            ids = [i for i, _ in out]
            if f.get("after") in ids:
                k = ids.index(f["after"]) + 1
                while k < len(out) and any(g["col"] == out[k][0] and g.get("after") == f["after"] for g in formulas
                                           if g is not f and formulas.index(g) < formulas.index(f)):
                    k += 1   # several placed after one column keep the order they were made in
                out.insert(k, (f["col"], f["name"]))
                todo.remove(f)
                placed = True
        if not placed:
            out += [(f["col"], f["name"]) for f in todo]
            break
    return out


def _advance_cols(cols: Columns, e: dict) -> None:
    """Update column names/ids as `e` would, without data."""
    op = e["op"]
    if op == "insert_column":
        cols.pairs.insert(e["pos"], (e["col"], e["name"]))
    elif op == "delete_columns":
        cols.pairs = [p for p in cols.pairs if p[0] not in e["cols"]]
    elif op == "rename_column":
        cols.pairs = [(i, e["new"] if i == e["col"] else n) for i, n in cols.pairs]
    elif op == "reorder_columns":
        cols.pairs = [(i, cols.name(i)) for i in e["order"]]


def _strip_ids(ast: dict) -> dict:
    return ast
