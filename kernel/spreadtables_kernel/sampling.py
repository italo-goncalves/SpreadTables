"""Sample tables (SPEC 17.6, docs/adr/0002): the only place random draws exist.

A Sample table is a derived table with its own seed. It starts from N empty rows, or from a
bootstrap resample of another table (plain, stratified by a column, or moving blocks), then
adds its columns in order: formulas that may use draw functions (NORMAL, CHOICE, RESAMPLE…),
earlier columns and anything else on the board. A rank correlation between some columns can
be imposed last (Iman–Conover). The board and the exported script run the same code with the
same generator, so they draw the same numbers.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import formula as F
from . import helpers as H
from .cleaning import parse_step, step_namer

MAX_ROWS = 1_000_000


class SampleError(Exception):
    pass


def check_corr(cols: list[str], matrix) -> np.ndarray:
    m = np.asarray(matrix, dtype="float64")
    k = len(cols)
    if m.shape != (k, k):
        raise SampleError("The correlation matrix must have one row and one column per chosen column.")
    if not np.allclose(m, m.T) or not np.allclose(np.diag(m), 1) or (np.abs(m) > 1).any():
        raise SampleError("A correlation matrix is symmetric, has 1 on its diagonal and values from -1 to 1.")
    try:
        np.linalg.cholesky(m)
    except np.linalg.LinAlgError:
        raise SampleError("These correlations cannot all hold at once (the matrix is not positive definite); "
                          "make some of them weaker.") from None
    return m


def run(board, recipe: dict, inputs: list[pd.DataFrame]) -> tuple[pd.DataFrame, list[str], set[str], list]:
    """(result, code lines with {in0} for a resampled source, helpers used, one report per column)."""
    seed = int(recipe["seed"])
    n = int(recipe.get("n") or 0)
    rng = np.random.default_rng(seed)
    used: set[str] = set()
    code = [f"rng = np.random.default_rng({seed})"]
    rs = recipe.get("resample")
    if inputs and rs is not None:
        src = inputs[0]
        by, block = rs.get("by"), rs.get("block") if rs.get("mode") == "block" else None
        if rs.get("mode") == "strata" and by not in src.columns:
            raise SampleError(f"The source has no column {F.N.quote_column(str(by))} to stratify by.")
        by = by if rs.get("mode") == "strata" else None
        out = H.resample_rows(src, n or len(src), rng, by=by, block=block)
        code.append(f"out = resample_rows({{in0}}, {n or 'len({in0})'}, rng, by={by!r}, block={block!r})")
        used.add("resample_rows")
    else:
        if n < 1:
            raise SampleError("A Sample table needs at least one row.")
        out = pd.DataFrame(index=pd.RangeIndex(n))
        code.append(f"out = pd.DataFrame(index=pd.RangeIndex({n}))")
    reports: list[dict] = []
    namer = step_namer(board)
    corr = recipe.get("corr") or {}
    want = list(corr.get("cols") or [])
    done = False

    def correlate():
        # as soon as every correlated column exists, so columns computed after them (a sum
        # of two correlated draws) use the reordered values
        nonlocal out, done
        if done or len(want) < 2 or not all(c in out.columns for c in want):
            return
        m = check_corr(want, corr["matrix"])
        out = H.iman_conover(out, want, m.tolist(), rng)
        code.append(f"out = iman_conover(out, {want!r}, {m.tolist()!r}, rng)")
        used.add("iman_conover")
        done = True
    correlate()
    for col in recipe.get("columns", []):
        rep = {"error": None}
        reports.append(rep)
        try:
            ast = parse_step(board, col["text"], list(out.columns), None)
            expr, kind = F.compile_(ast, namer, df="out", random=("rng", "len(out)"))
            val = F.evaluate(expr, {**board.namespace(), "out": out, "rng": rng})
            if not hasattr(val, "index"):
                val = pd.Series([val] * len(out), index=out.index)
            elif len(val) != len(out):
                raise SampleError("The result does not have one value per row.")
            out[col["name"]] = val.to_numpy() if not val.index.equals(out.index) else val
            code.append(f"out[{col['name']!r}] = {expr}")
        except (SampleError, F.FormulaError) as e:
            rep["error"] = getattr(e, "message", None) or str(e)
            out[col["name"]] = np.nan
            code.append(f"# {col['name']}: {rep['error']}")
        except Exception as e:  # noqa: BLE001 - shown on the column, the others still draw
            rep["error"] = F.friendly(e)
            out[col["name"]] = np.nan
            code.append(f"# {col['name']}: {rep['error']}")
        correlate()
    return out, code, used, reports
