"""Build the particle size distribution board from the laser granulometer spreadsheet.

The assignment ("Distribuição granulométrica 1"): five clay samples, cumulative passing
fraction Q(x) at 100 particle sizes x (µm). Fit each sample with the Rosin-Rammler curve

    Q(x) = 1 - exp(-(x / λ)^k)

and, where one curve fits poorly, with a mixture of up to three such curves,
Q(x) = Σ p_i Q_i(x) with Σ p_i = 1 and every parameter positive, minimising the RMSE.

The board:

  notes                 a text card in Markdown: the problem, how the board solves it, the results
  measurements          the data, plus one model column per sample and model
  RR, RR_MIX3           board functions: the Rosin-Rammler curve and the three-curve mixture
  single_fit            calc table: λ and k per sample (solver variables) and each fit's RMSE
  mixture_fit           calc table: weights, λ and k of three curves per sample, the shares p
                        and each fit's RMSE
  fit_quality           calc table comparing the two models per sample
  objectives            calc card: the two totals the solver minimises, the RMSE limit
  sample 1 … 5          plots of data and both models, with a log x axis
  solver setups         "fit single curves" and "fit mixtures"

Run from the repository root:
  kernel/.venv/bin/python kernel/scripts/make_particle_size.py path/to/dados.xlsx [out.stb] [--solve]
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "kernel"))

from python_calamine import CalamineWorkbook  # noqa: E402

from spreadtables_kernel import persist  # noqa: E402
from spreadtables_kernel.board import Board  # noqa: E402

N_SAMPLES = 5
NUMS = list(range(1, N_SAMPLES + 1))
SAMPLES = [f"sample {n}" for n in NUMS]
X = "x (µm)"
MIX_PARAMS = ["w1", "lambda1", "k1", "w2", "lambda2", "k2", "w3", "lambda3", "k3"]
# starting values: three curves spread over the size range, so they do not start on top
# of each other (identical curves give the weights no gradient)
MIX_START = {"w1": 1.0, "lambda1": 1.0, "k1": 1.0, "w2": 1.0, "lambda2": 10.0, "k2": 1.0,
             "w3": 1.0, "lambda3": 100.0, "k3": 1.0}
POSITIVE = 1e-6     # lower bound for λ and k: both must be positive, and λ divides
ACCEPTABLE_RMSE = 0.02

NOTES = """# Particle size distribution of five clays

Five clay samples were measured with a laser granulometer: the cumulative fraction passing
**Q(x)**, from 0 to 1, at 100 particle sizes **x** in µm (table `measurements`). Each sample
is modelled with the **Rosin-Rammler** curve

    Q(x) = 1 − exp(−(x / λ)^k)

where λ is the scale factor (µm) and k the shape factor. Where one curve fits poorly, the
sample is modelled as a **mixture of up to three curves**,
Q(x) = p1·Q1(x) + p2·Q2(x) + p3·Q3(x), with p1 + p2 + p3 = 1 and every parameter positive.
Each fit minimises the root mean square error, RMSE = √mean((measured − model)²).

## How the board solves it

1. **Functions** (toolbar › Functions): `RR(x, lambda, k)` is the curve; `RR_MIX3` adds three
   `RR` curves weighted by w1, w2, w3, divided by their sum.
2. **Parameters**: `single_fit` and `mixture_fit` are calc tables with one row per sample.
   Their typed cells are the solver's variables; formulas read one cell by row name, as in
   `single_fit[lambda]@{sample 1}`.
3. **Shares**: the solver changes weights w between 0 and 1, and the shares are the
   column formulas p_i = w_i / (w1 + w2 + w3). They are positive and add up to 1 by
   construction, so the fit needs no constraint.
4. **Models**: `measurements` has a column per sample and model: `single N` and `mixture N`.
5. **RMSE**: the `RMSE` column of each calc table has one cell formula per row, comparing
   that sample's data with its model. Parameters and fit error live in the same table.
6. **Solver** (toolbar › Solver): *fit single curves* minimises `total single`,
   *fit mixtures* minimises `total mixture` (both `SUM` of an RMSE column). Each sample's
   row only moves its own RMSE, so the solver fits the samples one at a time. Bounds keep
   every parameter positive; each run is one undoable edit.
7. **Comparison**: `fit_quality` looks up both RMSEs per sample with `@([sample])` and
   keeps a single curve when its RMSE is at most `acceptable RMSE` (in `objectives`).
8. **Plots**: data as points, both models as lines, on a log x axis (sizes span four
   orders of magnitude).

## Results

{results}
"""


def read_data(path: str) -> tuple[list[float], list[list[float]]]:
    """x (µm) in column A and Q(x) of the five samples in B:F, from row 3 on."""
    ws = CalamineWorkbook.from_path(path).get_sheet_by_index(0)
    rows = ws.to_python(skip_empty_area=False)
    x, q = [], [[] for _ in NUMS]
    for row in rows[2:]:
        if not row or not isinstance(row[0], (int, float)) or isinstance(row[0], bool):
            continue
        x.append(float(row[0]))
        for j in range(N_SAMPLES):
            q[j].append(float(row[j + 1]))
    return x, q


def build(xlsx: str) -> Board:
    x, q = read_data(xlsx)
    b = Board()

    def cmd(_command, **params):
        out = b.command(_command, params)
        b.recompute()
        return out

    def place(cid, px, py, w, h):
        c = b.cards[cid]
        c.x, c.y, c.w, c.h = px, py, w, h

    notes = cmd("new_text_card", name="notes",
                text=NOTES.replace("{results}", "Run the two solver setups (toolbar › Solver), then compare "
                                          "the models in `fit_quality` and in the plots."))["card"]

    meas = cmd("new_table", name="measurements", rows=len(x),
               columns=[{"name": X, "kind": "float"}] + [{"name": s, "kind": "float"} for s in SAMPLES],
               data={X: x, **{s: q[n - 1] for n, s in zip(NUMS, SAMPLES)}})["card"]
    b.cards[meas].origin["file"] = os.path.basename(xlsx)   # no local paths in shared boards
    b.cards[meas].origin["blank"] = False

    cmd("define_function", name="RR",
        doc="Rosin-Rammler cumulative passing fraction: Q(x) = 1 − exp(−(x/λ)^k); x and λ in µm",
        params=[{"name": "x", "kind": "number"}, {"name": "lambda", "kind": "number"},
                {"name": "k", "kind": "number"}],
        text="=1 - EXP(-([x] / [lambda]) ^ [k])")
    cmd("define_function", name="RR_MIX3",
        doc="Mixture of three Rosin-Rammler curves: Q(x) = Σ p_i RR(x, λ_i, k_i), with shares "
            "p_i = w_i / (w1 + w2 + w3)",
        params=[{"name": "x", "kind": "number"}]
        + [{"name": n, "kind": "number"} for i in (1, 2, 3) for n in (f"w{i}", f"lambda{i}", f"k{i}")],
        text="=([w1] * RR([x], [lambda1], [k1]) + [w2] * RR([x], [lambda2], [k2])"
             " + [w3] * RR([x], [lambda3], [k3])) / ([w1] + [w2] + [w3])")

    # parameters and fit error per sample, one calc table per model
    single = cmd("new_calc_table", name="single_fit", rows=N_SAMPLES,
                 columns=[{"name": "sample", "kind": "text"}, {"name": "lambda", "kind": "float"},
                          {"name": "k", "kind": "float"}, {"name": "RMSE", "kind": "float"}],
                 data={"sample": SAMPLES, "lambda": [10.0] * N_SAMPLES, "k": [1.0] * N_SAMPLES,
                       "RMSE": [None] * N_SAMPLES})["card"]
    mix = cmd("new_calc_table", name="mixture_fit", rows=N_SAMPLES,
              columns=[{"name": "sample", "kind": "text"}] + [{"name": p, "kind": "float"} for p in MIX_PARAMS]
              + [{"name": "RMSE", "kind": "float"}],
              data={"sample": SAMPLES, **{p: [MIX_START[p]] * N_SAMPLES for p in MIX_PARAMS},
                    "RMSE": [None] * N_SAMPLES})["card"]
    for i in (1, 2, 3):
        cmd("add_formula_column", card=mix, name=f"p{i}", text=f"=[w{i}] / ([w1] + [w2] + [w3])")

    # model columns
    for n, s in zip(NUMS, SAMPLES):
        cmd("add_formula_column", card=meas, name=f"single {n}",
            text=f"=RR([{X}], single_fit[lambda]@{{{s}}}, single_fit[k]@{{{s}}})")
    for n, s in zip(NUMS, SAMPLES):
        args = ", ".join(f"mixture_fit[{p}]@{{{s}}}" for p in MIX_PARAMS)
        cmd("add_formula_column", card=meas, name=f"mixture {n}", text=f"=RR_MIX3([{X}], {args})")

    # RMSE: one cell formula per row, next to the parameters it measures
    for card, model in ((single, "single"), (mix, "mixture")):
        c = b.cards[card]
        col = c.cols.id("RMSE")
        for row, n, s in zip(c.edited.index, NUMS, SAMPLES):
            out = cmd("set_cell_formula", card=card, row=int(row), col=col,
                      text=f"=SQRT(MEAN((measurements[{s}] - measurements[{model} {n}]) ^ 2))")
            if out["error"]:
                raise RuntimeError(out["error"])

    obj = cmd("new_calc_card", name="objectives")["card"]
    tot_single = cmd("add_calc_value", card=obj, name="total single", text="=SUM(single_fit[RMSE])")["value"]
    tot_mix = cmd("add_calc_value", card=obj, name="total mixture", text="=SUM(mixture_fit[RMSE])")["value"]
    cmd("add_calc_value", card=obj, name="acceptable RMSE", text=f"={ACCEPTABLE_RMSE}")

    # comparison: every column is a formula that finds the sample's row by value
    qual = cmd("new_calc_table", name="fit_quality", rows=N_SAMPLES,
               columns=[{"name": "sample", "kind": "text"}], data={"sample": SAMPLES})["card"]
    cmd("add_formula_column", card=qual, name="RMSE single", text="=single_fit[RMSE]@([sample])")
    cmd("add_formula_column", card=qual, name="RMSE mixture", text="=mixture_fit[RMSE]@([sample])")
    cmd("add_formula_column", card=qual, name="RMSE ratio", text="=[RMSE single] / [RMSE mixture]")
    cmd("add_formula_column", card=qual, name="model to use",
        text='=IF([RMSE single] <= {acceptable RMSE}, "single", "mixture")')
    cmd("add_calc_value", card=obj, name="samples needing a mixture",
        text='=COUNTIF(fit_quality[model to use] = "mixture")')

    # solver setups: bounds keep every parameter positive, weights at most 1
    sc, mc = b.cards[single], b.cards[mix]
    single_vars = [{"card": single, "col": sc.cols.id(p), "lo": POSITIVE, "hi": None} for p in ("lambda", "k")]
    mix_vars = [{"card": mix, "col": mc.cols.id(p), "lo": 0 if p.startswith("w") else POSITIVE,
                 "hi": 1 if p.startswith("w") else None} for p in MIX_PARAMS]
    cmd("save_solver", setup={"name": "fit single curves", "objective": {"card": obj, "value": tot_single},
                              "goal": "min", "variables": single_vars, "method": "auto"})
    cmd("save_solver", setup={"name": "fit mixtures", "objective": {"card": obj, "value": tot_mix},
                              "goal": "min", "variables": mix_vars, "method": "auto", "max_seconds": 300})

    # one plot per sample: data as points, both models as lines, log x axis
    cols = b.cards[meas].cols
    plots = []
    for n, s in zip(NUMS, SAMPLES):
        plots.append(cmd("new_plot", card=meas, name=s,
                         spec={"mark": "line", "x": cols.id(X), "xlog": True,
                               "y": [cols.id(s), cols.id(f"single {n}"), cols.id(f"mixture {n}")],
                               "points": [cols.id(s)]})["card"])

    place(notes, 40, 40, 620, 900)
    place(meas, 700, 40, 1000, 420)
    place(obj, 1740, 40, 420, 230)
    place(single, 700, 500, 480, 230)
    place(qual, 1220, 500, 640, 230)
    place(mix, 700, 770, 1300, 230)
    for i, p in enumerate(plots):
        place(p, 40 + (i % 3) * 640, 1060 + (i // 3) * 440, 600, 400)
    b.undo_stack.clear()
    b.redo_stack.clear()
    return b


def results_markdown(b: Board) -> str:
    """The fitted RMSEs and shares as a Markdown table, for the notes."""
    card = {c.name: c for c in b.cards.values()}
    qual, mix = card["fit_quality"].df, card["mixture_fit"].df
    lines = ["| sample | RMSE single | RMSE mixture | p1 | p2 | p3 | model to use |",
             "|---|---:|---:|---:|---:|---:|---|"]
    for s in SAMPLES:
        q = qual[qual["sample"] == s].iloc[0]
        m = mix[mix["sample"] == s].iloc[0]
        lines.append(f"| {s} | {q['RMSE single']:.4f} | {q['RMSE mixture']:.4f} | {m['p1']:.2f} | "
                     f"{m['p2']:.2f} | {m['p3']:.2f} | {q['model to use']} |")
    worst = qual.sort_values("RMSE single", ascending=False)
    lines += ["", f"A single curve is acceptable (RMSE ≤ {ACCEPTABLE_RMSE}) for "
              + ", ".join(worst[worst["model to use"] == "single"]["sample"].sort_values())
              + "; " + " and ".join(worst[worst["model to use"] == "mixture"]["sample"].sort_values())
              + " are bimodal and need the mixture, as their plots show. Shares near zero show "
              "how many curves a sample really needs. Mixture fits have several local minima, so "
              "other starting values (cells of mixture_fit) can end in a different, sometimes better, fit."]
    return "\n".join(lines)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    xlsx = args[0]
    out = args[1] if len(args) > 1 else os.path.join(ROOT, "samples", "particle size distribution.stb")
    b = build(xlsx)
    if "--solve" in sys.argv:
        for sid, setup in list(b.solvers.items()):
            res = b.command("run_solver", {"solver": sid})
            b.recompute()
            print(f"{setup['name']}: {res['before']:.6g} -> {res['after']:.6g} in {res['evaluations']} tries, "
                  f"{res['seconds']} s ({res['status']})")
        note = next(c for c in b.cards.values() if c.name == "notes")
        b.command("edit_text", {"card": note.id, "text": NOTES.replace("{results}", results_markdown(b))})
        print(results_markdown(b))
        b.undo_stack.clear()
        b.redo_stack.clear()
    persist.save(b, out)
    print("wrote", out, "with", len(b.cards), "cards and", len(b.functions), "functions")


if __name__ == "__main__":
    main()
