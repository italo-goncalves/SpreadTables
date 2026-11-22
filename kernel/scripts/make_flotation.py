"""Convert the flotation kinetics spreadsheet ("cinética de flotação.xlsx") into a board.

The spreadsheet is a fitting template: flotation data (t, R), five kinetic models whose
equations are pictures, parameter cells set to 0.5, an RMSE per model, a cost cell for
Excel's Solver and a comparison grid for t = 0…30 min. The board makes each of those an
explicit, linked piece:

  dados          the measured data, with one model column per model
  clássico, …    one-row parameter tables (the solver changes them)
  CLÁSSICO(…)    board functions holding the model equations
  custo          RMSE of each model and the cost function (their sum)
  comparação     the models for t = 0…30 min, next to the data, and its plot
  solver setup   "ajuste dos modelos": minimise the cost by changing the parameters

Run from the repository root:
  kernel/.venv/bin/python kernel/scripts/make_flotation.py "path/to/cinética de flotação.xlsx" [out.stb] [--solve]
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "kernel"))

from python_calamine import CalamineWorkbook  # noqa: E402

from spreadtables_kernel import persist  # noqa: E402
from spreadtables_kernel.board import Board  # noqa: E402

# name, description, parameters (name, start, lower bound, upper bound), body
MODELS = [
    ("clássico", "Primeira ordem clássico: R = R∞ (1 − e^(−k t))",
     [("Rinf", 0.5, 0, 1), ("k", 0.5, 1e-6, None)],
     "=[Rinf] * (1 - EXP(-[k] * [t]))"),
    ("klimpel", "Klimpel: R = R∞ [1 − (1 − e^(−k t)) / (k t)]",
     [("Rinf", 0.5, 0, 1), ("k", 0.5, 1e-6, None)],
     "=IF([t] = 0, 0, [Rinf] * (1 - (1 - EXP(-[k] * [t])) / ([k] * [t])))"),
    ("kelsall", "Kelsall: R = R∞ [(1 − φ)(1 − e^(−kf t)) + φ (1 − e^(−ks t))]",
     # kf and ks start apart: with kf = ks the fit sits on a symmetric saddle point
     # (no gradient in φ), where a gradient solver, Excel's included, never moves φ
     [("Rinf", 0.5, 0, 1), ("f", 0.5, 0, 1), ("kf", 1.0, 0, None), ("ks", 0.1, 0, None)],
     "=[Rinf] * ((1 - [f]) * (1 - EXP(-[kf] * [t])) + [f] * (1 - EXP(-[ks] * [t])))"),
    ("gama", "Gama: R = R∞ [1 − (λ / (λ + t))^P]",
     [("Rinf", 0.5, 0, 1), ("lambda", 0.5, 1e-6, None), ("P", 0.5, 0, None)],
     "=[Rinf] * (1 - ([lambda] / ([lambda] + [t])) ^ [P])"),
    ("misto", "Misto: R = R∞ [1 − 1 / (1 + t / k)]",
     [("Rinf", 0.5, 0, 1), ("k", 0.5, 1e-6, None)],
     "=[Rinf] * (1 - 1 / (1 + [t] / [k]))"),
]
TITLE = {"clássico": "Clássico", "klimpel": "Klimpel", "kelsall": "Kelsall", "gama": "Gama", "misto": "Misto"}


def read_data(path: str) -> tuple[list[float], list[float]]:
    """t (min) and R from the sheet: I11:J17 under the headers "t (min)" and "Dados"."""
    ws = CalamineWorkbook.from_path(path).get_sheet_by_index(0)
    rows = ws.to_python(skip_empty_area=False)
    head = next(i for i, r in enumerate(rows) if len(r) > 9 and str(r[8]).strip() == "t (min)")
    t, r = [], []
    for row in rows[head + 1:]:
        if len(row) < 10 or row[8] in ("", None) or not isinstance(row[8], (int, float)):
            break
        t.append(float(row[8]))
        r.append(float(row[9]))
    return t, r


def build(xlsx: str) -> Board:
    t, r = read_data(xlsx)
    b = Board()

    def cmd(_command, **params):
        out = b.command(_command, params)
        b.recompute()
        return out

    def place(cid, x, y, w, h):
        c = b.cards[cid]
        c.x, c.y, c.w, c.h = x, y, w, h

    dados = cmd("new_table", name="dados", rows=len(t),
                columns=[{"name": "t (min)", "kind": "float"}, {"name": "R", "kind": "float"}],
                data={"t (min)": t, "R": r})["card"]
    b.cards[dados].origin["file"] = os.path.basename(xlsx)   # no local paths in shared boards
    b.cards[dados].origin["blank"] = False

    variables = []
    params = {}
    for i, (name, doc, ps, body) in enumerate(MODELS):
        pc = cmd("new_table", name=name, rows=1,
                 columns=[{"name": p[0], "kind": "float"} for p in ps],
                 data={p[0]: [p[1]] for p in ps})["card"]
        params[name] = pc
        place(pc, 40, 40 + i * 150, 330 if len(ps) <= 2 else 420, 128)
        for p in ps:
            variables.append({"card": pc, "col": b.cards[pc].cols.id(p[0]), "lo": p[2], "hi": p[3]})
        cmd("define_function", name=name, doc=doc, text=body,
            params=[{"name": "t", "kind": "number"}] + [{"name": p[0], "kind": "number"} for p in ps])

    def call(name, t_expr):
        ps = next(m[2] for m in MODELS if m[0] == name)
        args = ", ".join([t_expr] + [f"{name}[{p[0]}]" for p in ps])
        return f"={name.upper()}({args})"

    for name, *_ in MODELS:
        cmd("add_formula_column", card=dados, name=TITLE[name], text=call(name, "[t (min)]"))

    custo = cmd("new_calc_card", name="custo")["card"]
    for name, *_ in MODELS:
        cmd("add_calc_value", card=custo, name=f"RMSE {name}",
            text=f"=SQRT(MEAN((dados[R] - dados[{TITLE[name]}]) ^ 2))")
    total = cmd("add_calc_value", card=custo, name="função custo",
                text="=" + " + ".join("{RMSE %s}" % name for name, *_ in MODELS))["value"]

    comp = cmd("new_table", name="comparação", rows=31, columns=[{"name": "t (min)", "kind": "float"}],
               data={"t (min)": list(range(31))})["card"]
    b.cards[comp].origin["blank"] = False
    cmd("add_formula_column", card=comp, name="dados", text="=LOOKUP([t (min)], dados[t (min)], dados[R])")
    for name, *_ in MODELS:
        cmd("add_formula_column", card=comp, name=TITLE[name], text=call(name, "[t (min)]"))

    cols = b.cards[comp].cols
    plot = cmd("new_plot", card=comp, name="comparação entre modelos",
               spec={"mark": "line", "x": cols.id("t (min)"),
                     "y": [cols.id("dados")] + [cols.id(TITLE[n]) for n, *_ in MODELS],
                     "points": [cols.id("dados")]})["card"]

    cmd("save_solver", setup={"name": "ajuste dos modelos", "objective": {"card": custo, "value": total},
                              "goal": "min", "variables": variables, "method": "auto"})

    place(dados, 560, 40, 640, 330)
    place(custo, 1300, 40, 470, 280)
    place(comp, 560, 450, 640, 420)
    place(plot, 1300, 450, 620, 420)
    b.undo_stack.clear()
    b.redo_stack.clear()
    return b


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    xlsx = args[0]
    out = args[1] if len(args) > 1 else os.path.join(ROOT, "samples", "cinética de flotação.stb")
    b = build(xlsx)
    if "--solve" in sys.argv:
        sid = next(iter(b.solvers))
        res = b.command("run_solver", {"solver": sid})
        b.recompute()
        print(f"solved: {res['before']:.6g} -> {res['after']:.6g} in {res['evaluations']} tries, {res['seconds']} s")
        for name, pc in [(n, c.id) for n, c in ((c.name, c) for c in b.cards.values()) if n in TITLE]:
            print(f"  {name}: " + ", ".join(f"{k} = {v:.5g}" for k, v in b.cards[pc].df.iloc[0].items()))
        for v in next(c for c in b.cards.values() if c.name == "custo").values:
            print(f"  {v['name']} = {v['value']:.5g}")
        b.undo_stack.clear()
        b.redo_stack.clear()
    persist.save(b, out)
    print("wrote", out, "with", len(b.cards), "cards and", len(b.functions), "functions")


if __name__ == "__main__":
    main()
