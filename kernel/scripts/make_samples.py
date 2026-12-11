"""Build the sample boards that show the features of SPEC section 17.

Run from the repository root:  kernel/.venv/bin/python kernel/scripts/make_samples.py [board ...]
Each board is built from the CSV files in samples/ (sources in samples/README.md).
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "kernel"))

from spreadtables_kernel import fileio, persist  # noqa: E402
from spreadtables_kernel.board import Board  # noqa: E402


def imp(b: Board, name: str, x: float, y: float, card_name: str | None = None) -> str:
    path = os.path.join(ROOT, "samples", name)
    df, changes, code = fileio.read(path)
    b.begin("import_file")
    # file name only, so the shared board holds no local paths (scripts read it next to themselves)
    code = [line.replace(repr(path), f"os.path.join(HERE, {name!r})") for line in code]
    c = b.add_table(df, card_name or os.path.splitext(name)[0],
                    origin={"type": "source", "file": name, "read_code": code}, changes=changes, x=x, y=y)
    b.commit()
    b.recompute()
    return c.id


def col(b: Board, card: str, name: str) -> str:
    return b.cards[card].cols.id(name)


def save(b: Board, name: str) -> None:
    b.recompute()
    b.undo_stack.clear()
    path = os.path.join(ROOT, "samples", name)
    persist.save(b, path)
    print("wrote", path)


def penguins() -> None:
    """Phase 1: number formats and validation rules on the Palmer penguins."""
    b = Board()
    p = imp(b, "penguins.csv", 40, 40)
    fmt = lambda c, f: b.command("set_number_format", {"card": p, "cols": [col(b, p, c)], "fmt": f})  # noqa: E731
    fmt("bill_length_mm", {"decimals": 1, "unit": "mm"})
    fmt("bill_depth_mm", {"decimals": 1, "unit": "mm"})
    fmt("flipper_length_mm", {"decimals": 0, "unit": "mm"})
    fmt("body_mass_g", {"thousands": True, "unit": "g"})
    rule = lambda c, r: b.command("set_validation", {"card": p, "cols": [col(b, p, c)], "rule": r})  # noqa: E731
    rule("species", {"values": ["Adelie", "Chinstrap", "Gentoo"], "required": True})
    rule("island", {"values": ["Biscoe", "Dream", "Torgersen"], "required": True})
    rule("sex", {"values": ["female", "male"]})
    rule("year", {"min": "2007", "max": "2009", "required": True})
    rule("body_mass_g", {"min": "2000", "max": "7000"})
    save(b, "penguins.stb")


def cleaning() -> None:
    """Phase 3: the messy penguins cleaned step by step, and auto-mpg's car makes."""
    from spreadtables_kernel import cleaning as CL
    b = Board()
    p = imp(b, "penguins_messy.csv", 40, 40)
    c = lambda n: col(b, p, n)  # noqa: E731
    species = CL.similar_groups(b, p, c("species"))["groups"]
    ct = b.command("map_values", {"card": p, "col": c("species"), "groups": species, "dest": "new"})["card"]
    b.recompute()
    island = CL.similar_groups(b, p, c("island"))["groups"]
    b.command("map_values", {"card": p, "col": c("island"), "groups": island, "dest": "cleaned"})
    b.command("map_values", {"card": p, "col": c("sex"), "dest": "cleaned",
                             "groups": [{"to": "male", "values": ["Male", "M", "MALE"]},
                                        {"to": "female", "values": ["Female", "F", "FEMALE"]}]})
    b.command("clean_column", {"card": p, "col": c("sex"), "dest": "cleaned",
                               "text": '=IF([sex] = ".", na, [sex])'})
    b.command("clean_column", {"card": p, "col": c("bill_length_mm"), "dest": "cleaned",
                               "text": '=NUMBER(REPLACE([bill_length_mm], ",", "."))'})
    b.command("clean_rows", {"card": p, "what": "near_duplicates", "dest": "cleaned"})
    b.recompute()
    b.cards[ct].x, b.cards[ct].y = 680, 40
    m = imp(b, "mpg.csv", 40, 900)
    b.command("clean_column", {"card": m, "col": col(b, m, "name"), "text": '=SPLIT([name], " ", 1)',
                               "name": "make", "dest": "this"})
    b.recompute()
    make = col(b, m, "make")
    groups = CL.similar_groups(b, m, make)["groups"] + [{"to": "chevrolet", "values": ["chevy"]},
                                                        {"to": "volkswagen", "values": ["vw"]},
                                                        {"to": "mercedes-benz", "values": ["mercedes"]}]
    mc = b.command("map_values", {"card": m, "col": make, "groups": groups, "dest": "new"})["card"]
    b.command("clean_column", {"card": m, "col": make, "text": "=LUMP([make], 12)", "dest": "cleaned"})
    b.recompute()
    b.cards[mc].x, b.cards[mc].y = 680, 900
    from spreadtables_kernel import board as B
    for cid, card in b.cards.items():
        if card.name.endswith(" map"):
            card.x, card.y = 1320, card.y
    save(b, "cleaning.stb")


def exploration() -> None:
    """Phase 4: drill-down, bins and linked filters on the Titanic passengers."""
    b = Board()
    t = imp(b, "titanic.csv", 40, 40)
    c = lambda n: col(b, t, n)  # noqa: E731
    g = b.command("group_by", {"card": t, "keys": [c("class"), c("sex")], "name": "survival by class and sex",
                               "aggs": [{"col": c("survived"), "fn": "mean", "name": "survival rate"},
                                        {"col": c("survived"), "fn": "size", "name": "passengers"}]})["card"]
    a = b.command("group_by", {"card": t, "keys": [c("age")], "name": "survival by age",
                               "bins": {c("age"): {"width": 10}},
                               "aggs": [{"col": c("survived"), "fn": "mean", "name": "survival rate"},
                                        {"col": c("survived"), "fn": "size", "name": "passengers"}]})["card"]
    b.command("pivot", {"card": t, "index": [c("class")], "columns": [c("sex")], "values": [c("survived")],
                        "agg": "mean", "name": "survival pivot"})
    b.recompute()
    b.command("new_plot", {"card": t, "name": "age and fare",
                           "spec": {"mark": "point", "x": c("age"), "y": [c("fare")], "color": c("class")}})
    b.command("new_plot", {"card": a, "name": "survival by age plot",
                           "spec": {"mark": "bar", "x": col(b, a, "age from"), "y": [col(b, a, "survival rate")]}})
    b.recompute()
    # phase 5: key numbers as tiles, and notes explaining the board
    k = b.command("new_calc_card", {"name": "figures", "x": 1960, "y": 40})["card"]
    rate = b.command("add_calc_value", {"card": k, "name": "survival_rate", "text": "=MEAN(titanic[survived])"})["value"]
    n = b.command("add_calc_value", {"card": k, "name": "passengers", "text": "=COUNTA(titanic[survived])"})["value"]
    b.recompute()
    t1 = b.command("pin_value", {"card": k, "value": rate, "x": 1960, "y": 320})["card"]
    b.command("set_tile_format", {"card": t1, "fmt": {"percent": True, "decimals": 1}})
    b.command("pin_value", {"card": k, "value": n, "x": 2220, "y": 320})
    notes = b.command("new_text_card", {"name": "how to explore", "x": 1960, "y": 500, "text": (
        "# Exploring the Titanic passengers\n"
        "- **Drill down:** right-click a row of *survival by class and sex* or *survival pivot* and "
        "choose **Show source rows**.\n"
        "- **Ranges:** *survival by age* groups ages in ranges of 10 years (group-by › ranges of a width).\n"
        "- **Linked filter:** drag a box over *age and fare*, or click a bar of *survival by age plot*; the "
        "chip on the table clears it.\n\n"
        "Data: [seaborn-data](https://github.com/mwaskom/seaborn-data), from Encyclopedia Titanica.")})["card"]
    b.cards[notes].w, b.cards[notes].h = 460, 300
    names = {c.name: c for c in b.cards.values()}
    for name, x, y in (("titanic", 40, 40), ("survival by class and sex", 680, 40), ("survival pivot", 1320, 40),
                       ("age and fare", 40, 480), ("survival by age", 680, 480), ("survival by age plot", 1320, 480)):
        names[name].x, names[name].y = x, y
    save(b, "exploration.stb")


def simulation() -> None:
    """Phases 6–8 on Old Faithful: draws, a bootstrap resample, a Simulation, fitted distributions."""
    b = Board()
    f = imp(b, "faithful.csv", 40, 40)
    c = lambda n: col(b, f, n)  # noqa: E731
    # phase 6: a bootstrap resample, and draws with a rank correlation
    r = b.command("new_sample_table", {"source": f, "n": 0, "seed": 20261201, "name": "faithful resample"})["card"]
    s = b.command("new_sample_table", {"n": 2000, "seed": 7, "name": "draws", "columns": [
        {"name": "duration", "text": "=TRIANGULAR(1.5, 4.5, 5.2)"},
        {"name": "wait", "text": "=NORMAL(MEAN(faithful[waiting]), STD(faithful[waiting]))"},
        {"name": "next eruption", "text": "=[wait] + [duration]"}]})["card"]
    b.command("edit_sample", {"card": s, "corr": {"cols": ["duration", "wait"], "matrix": [[1, 0.9], [0.9, 1]]}})
    b.recompute()
    b.command("new_plot", {"card": r, "name": "resampled waits", "spec": {"mark": "histogram", "x": col(b, r, "waiting"),
                                                                         "bins": 25}})
    b.recompute()
    # phase 7: a bootstrap of two statistics, 500 resamples, run and kept with the board
    k = b.command("new_calc_card", {"name": "statistics"})["card"]
    mw = b.command("add_calc_value", {"card": k, "name": "mean_wait", "text": "=MEAN(faithful[waiting])"})["value"]
    me = b.command("add_calc_value", {"card": k, "name": "median_eruption",
                                      "text": "=MEDIAN(faithful[eruptions])"})["value"]
    reps = b.command("new_sample_table", {"n": 500, "seed": 1, "name": "replicates",
                                          "columns": [{"name": "rep", "text": "=ROWNUM()"}]})["card"]
    sim = b.command("new_simulation", {"driver": reps, "name": "bootstrap",
                                       "set": [{"kind": "resample", "card": f, "from": "rep", "seed": 2026}],
                                       "record": [{"card": k, "value": mw}, {"card": k, "value": me}]})["card"]
    b.command("run_simulation", {"card": sim})
    b.recompute()
    b.command("new_plot", {"card": sim, "name": "bootstrap of the mean wait",
                           "spec": {"mark": "histogram", "x": col(b, sim, "mean_wait"), "bins": 30}})
    b.recompute()
    # phase 8: fitted distributions, one fit per kind of eruption, and draws from the best one
    b.command("add_formula_column", {"card": f, "name": "kind", "text": '=IF([eruptions] > 3, "long", "short")'})
    b.recompute()
    fits = b.command("fit_distributions", {"card": f, "cols": [c("eruptions"), c("waiting")], "by": c("kind"),
                                           "families": ["normal", "lognormal", "gamma", "weibull"]})
    b.recompute()
    ft = b.cards[fits["card"]]
    best = int(ft.df.index[ft.df["best"] & (ft.df["kind"] == "long") & (ft.df["column"] == "eruptions")][0])
    fd = b.command("use_fit", {"card": ft.id, "row": best, "n": 2000})["card"]
    b.recompute()
    names = {cc.name: cc for cc in b.cards.values()}
    for name, x, y in (("faithful", 40, 40), ("faithful resample", 680, 40), ("draws", 680, 480),
                       ("resampled waits", 1320, 40), ("statistics", 40, 920), ("replicates", 680, 920),
                       ("bootstrap", 1320, 920), ("bootstrap of the mean wait", 1960, 920),
                       (ft.name, 40, 1400), ("faithful fitted densities", 680, 1400), ("faithful Q–Q plot", 1320, 1400),
                       (b.cards[fd].name, 1960, 1400)):
        names[name].x, names[name].y = x, y
    save(b, "simulation.stb")


BOARDS = {"penguins": penguins, "cleaning": cleaning, "exploration": exploration, "simulation": simulation}

if __name__ == "__main__":
    # make_samples.py [board ...]: only those boards (default: all)
    for name in sys.argv[1:] or list(BOARDS):
        BOARDS[name]()
