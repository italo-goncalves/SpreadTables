"""Calc tables (SPEC section 8.3): small tables whose cells may each have their own formula.

The board evaluates a calc table one cell at a time, on demand and remembering each result,
so a cell can use any other cell (`[amount]@Revenue`, `[balance]@([year] - 1)`) as long as
no cell ends up depending on itself. Tables are capped at MAX_CELLS cells, which keeps this
fast enough to run on every change.
"""

from __future__ import annotations

import sys
from typing import Any

import numpy as np
import pandas as pd

from . import edits as E
from . import formula as F
from . import helpers as H

MAX_CELLS = 10_000

_NUMBER_WORD = {"int": "whole numbers", "float": "numbers", "text": "text", "bool": "true/false values",
                "date": "dates"}


class CellError(Exception):
    """A cell this one uses has an error."""

    def __init__(self, key: tuple):
        super().__init__(key)
        self.key = key


class LoopError(Exception):
    def __init__(self, start: tuple, message: str):
        super().__init__(message)
        self.start = start
        self.message = message


def is_missing(v: Any) -> bool:
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def value_kind(v: Any) -> str | None:
    if is_missing(v):
        return None
    if isinstance(v, (bool, np.bool_)):
        return "bool"
    if isinstance(v, (int, np.integer)):
        return "int"
    if isinstance(v, (float, np.floating)):
        return "float"
    if isinstance(v, str):
        return "text"
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        return "date"
    return "other"


def fits(kind: str, v: Any) -> bool:
    k = value_kind(v)
    if k is None:
        return True
    if kind in ("int", "float"):
        return k in ("int", "float")
    return k == kind


def as_kind(values: list, index, kind: str) -> pd.Series:
    """Values (already checked with `fits`) as a column of `kind`."""
    s = pd.Series(values, index=index, dtype=object)
    s = s.where(~s.map(is_missing), None)
    if kind == "int":
        nums = [v for v in values if not is_missing(v)]
        if all(float(v).is_integer() for v in nums):
            return s.astype("Int64")
        kind = "float"
    if kind == "float":
        return pd.to_numeric(s).astype("float64")
    if kind == "bool":
        return s.astype("boolean")
    if kind == "date":
        return pd.to_datetime(s)
    if kind == "text":
        return s.astype("str")
    return s


class Evaluator:
    def __init__(self, board, c):
        self.board = board
        self.c = c
        self.df: pd.DataFrame = c.df
        self.labels = list(self.df.index)
        self.pos = {lab: i for i, lab in enumerate(self.labels)}
        self.names = dict(c.cols.pairs)
        namer = board.namer(c, board.pynames())
        self.formula: dict[str, Any] = {}
        for f in c.formulas:
            self.formula[f["col"]] = self._compile(f.get("ast"), namer)
        self.over: dict[tuple, tuple] = {}
        for ov in c.calc["cells"]:
            key = (ov["row"], ov["col"])
            if "ast" in ov:
                self.over[key] = ("code", self._compile(ov["ast"], namer))
            else:
                self.over[key] = ("value", ov.get("value"))
        rn = self.names.get(c.calc["rownames"])
        self.keys = [] if rn is None else [(lab, v) for lab, v in zip(self.labels, self.df[rn].tolist())
                                           if not is_missing(v)]
        self.env = {"__builtins__": F._SAFE_BUILTINS, "pd": pd, "np": np, **H.HELPERS, **board.namespace(),
                    "_df": self.df, "_cell": self.cell, "_column": self.column, "_at": self.at,
                    "_prev": self.prev, "_pick": self.pick, "_r": None}
        self.vals: dict[tuple, Any] = {}
        self.errs: dict[tuple, str] = {}
        self.state: dict[tuple, int] = {}
        self.stack: list[tuple] = []
        self.order: list[tuple] = []     # formula cells in the order they were computed

    def _compile(self, ast, namer):
        if not ast:
            return F.FormulaError("Empty formula.")
        try:
            return compile(F.compile_cell(ast, namer, self.c.id), "<cell>", "eval")
        except F.FormulaError as e:
            return e

    # ---- naming cells in messages -----------------------------------------------------

    def cell_name(self, key: tuple) -> str:
        r, col = key
        rn = dict(self.keys).get(r)
        row = F._render_key(rn, F.FUNCTION_NAMES) if rn is not None else f"row {self.pos.get(r, 0) + 1}"
        return f"{F.N.quote_column(self.names.get(col, col))}@{row}"

    # ---- what formulas call ------------------------------------------------------------

    def is_formula_cell(self, key: tuple) -> bool:
        return key in self.over or key[1] in self.formula

    def cell(self, r, col):
        key = (r, col)
        if key in self.vals:
            return self.vals[key]
        if key in self.errs:
            raise CellError(key)
        if r not in self.pos:
            raise F.FormulaError("A row this formula uses was deleted.")
        if col not in self.names:
            raise F.FormulaError("A column this formula uses was deleted.")
        if not self.is_formula_cell(key):
            return self.df.at[r, self.names[col]]
        if self.state.get(key) == 1:
            i = self.stack.index(key)
            names = [self.cell_name(k) for k in self.stack[i:]] + [self.cell_name(key)]
            raise LoopError(key, "That would create a loop: " + " → ".join(names) + ".")
        self.state[key] = 1
        self.stack.append(key)
        old = self.env["_r"]
        self.env["_r"] = r
        try:
            kind, obj = self.over.get(key) or ("code", self.formula[col])
            if kind == "value":
                v = obj
            else:
                if isinstance(obj, F.FormulaError):
                    raise obj
                v = eval(obj, self.env)  # noqa: S307 - code from our own compiler
            if isinstance(v, (pd.Series, pd.DataFrame, np.ndarray, list)):
                raise F.FormulaError("This gives a whole column; a cell needs one value (use an aggregate "
                                     "such as SUM).")
            if isinstance(v, np.generic):
                v = v.item()
            self.vals[key] = v
            self.order.append(key)
            return v
        except LoopError as e:
            self.errs[key] = e.message
            if e.start != key:
                raise
            raise CellError(key) from None
        except CellError as e:
            self.errs[key] = f"Uses {self.cell_name(e.key)}, which has an error."
            raise CellError(key) from None
        except F.FormulaError as e:
            self.errs[key] = e.message
            raise CellError(key) from None
        except Exception as e:  # noqa: BLE001 - pandas errors show on the cell
            self.errs[key] = F.friendly(e)
            raise CellError(key) from None
        finally:
            self.env["_r"] = old
            self.state[key] = 2
            self.stack.pop()

    def column(self, col):
        if col not in self.names:
            raise F.FormulaError("A column this formula uses was deleted.")
        name = self.names[col]
        if col not in self.formula and not any(k[1] == col for k in self.over):
            return self.df[name]
        return H.tidy([self.cell(r, col) for r in self.labels], self.df.index).rename(name)

    def at(self, col, key):
        if is_missing(key):
            return pd.NA
        label = F.find_row(self.keys, key)
        return pd.NA if label is None else self.cell(label, col)

    def prev(self, r, col, start, bycol):
        p = self.pos[r]
        if bycol is None:
            return start() if p == 0 else self.cell(self.labels[p - 1], col)
        g = self.cell(r, bycol)
        for q in range(p - 1, -1, -1):
            other = self.cell(self.labels[q], bycol)
            if (is_missing(g) and is_missing(other)) or (not is_missing(g) and not is_missing(other) and other == g):
                return self.cell(self.labels[q], col)
        return start()

    @staticmethod
    def pick(series, r):
        return series.loc[r]

    # ---- the whole table -----------------------------------------------------------------

    def run(self, cols: list[str] | None = None) -> None:
        """Compute the formula cells of `cols` (default: every column). Formula cells of
        other columns are read as they are, computed earlier by their own group."""
        if cols is not None:
            only = set(cols)
            self.formula = {k: v for k, v in self.formula.items() if k in only}
            self.over = {k: v for k, v in self.over.items() if k[1] in only}
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(max(limit, 20_000))
        try:
            for col in self.names:
                for r in self.labels:
                    if self.is_formula_cell((r, col)):
                        try:
                            self.cell(r, col)
                        except (CellError, LoopError):
                            pass
        finally:
            sys.setrecursionlimit(limit)
        self._write()

    def _write(self) -> None:
        c, df = self.c, self.df
        for col, name in self.names.items():
            overs = [k for k in self.over if k[1] == col]
            is_f = col in self.formula
            if not is_f and not overs:
                continue
            if is_f:
                plain = [self.vals.get((r, col)) for r in self.labels if (r, col) not in self.over]
                kind = E.kind_of(H.tidy(plain)) if plain else "float"
                base = df[name]
            else:
                kind = E.kind_of(c.edited[name])
                base = c.edited[name]
            values = []
            for r in self.labels:
                key = (r, col)
                if key in self.errs:
                    values.append(None)
                elif key in self.vals:
                    v = self.vals[key]
                    if not fits(kind, v):
                        self.errs[key] = (f"This column holds {_NUMBER_WORD.get(kind, kind)}, but this gives "
                                          f"{_NUMBER_WORD.get(value_kind(v) or '', 'something else')}.")
                        v = None
                    values.append(v)
                else:
                    values.append(base.at[r])
            df[name] = as_kind(values, df.index, kind)
            if is_f:
                f = next(f for f in c.formulas if f["col"] == col)
                code = self.formula[col]
                if isinstance(code, F.FormulaError):
                    f["error"] = code.message
                else:
                    # the same error in every row the formula fills: an error of the formula itself
                    rows = [r for r in self.labels if (r, col) not in self.over]
                    msgs = {self.errs.get((r, col)) for r in rows}
                    f["error"] = msgs.pop() if rows and len(msgs) == 1 and None not in msgs else None
        mine = {col for col in self.formula} | {k[1] for k in self.over}
        c.cell_errors = {k: v for k, v in c.cell_errors.items() if k[1] not in mine and k[1] in self.names}
        c.cell_errors.update(self.errs)
        c.calc_order = [k for k in c.calc_order if k[1] not in mine and k[1] in self.names] + list(self.order)
