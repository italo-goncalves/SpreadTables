"""Build samples/demo.stb from the MPG and Iris samples.

Run from the repository root:  kernel/.venv/bin/python kernel/scripts/make_demo.py
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "kernel"))

from spreadtables_kernel import fileio, persist  # noqa: E402
from spreadtables_kernel.board import Board  # noqa: E402


def imp(b: Board, name: str, x: float, y: float) -> str:
    path = os.path.join(ROOT, "samples", name)
    df, changes, code = fileio.read(path)
    b.begin("import_file")
    # file name only, so the shared board holds no local paths (scripts read it next to themselves)
    code = [line.replace(repr(path), f"os.path.join(HERE, {name!r})") for line in code]
    c = b.add_table(df, os.path.splitext(name)[0], origin={"type": "source", "file": name, "read_code": code},
                    changes=changes, x=x, y=y)
    b.commit()
    b.recompute()
    return c.id


def main() -> None:
    b = Board()
    mpg = imp(b, "mpg.csv", 40, 40)
    iris = imp(b, "iris.csv", 40, 560)
    col = lambda card, name: b.cards[card].cols.id(name)  # noqa: E731

    b.command("add_formula_column", {"card": mpg, "name": "km per litre", "text": "=ROUND([mpg] * 0.425144, 2)"})
    b.command("add_conditional_format", {"card": mpg, "rule": {"kind": "scale", "col": col(mpg, "mpg")}})
    b.command("add_conditional_format", {"card": mpg, "rule": {"kind": "bars", "col": col(mpg, "weight"), "color": "#4e9be6"}})

    calc = b.command("new_calc_card", {"name": "kpis", "x": 700, "y": 1080})["card"]
    b.command("add_calc_value", {"card": calc, "name": "mean mpg", "text": "=MEAN(mpg[mpg])"})
    b.command("add_calc_value", {"card": calc, "name": "cars", "text": "=COUNTA(mpg[name])"})
    b.command("add_calc_value", {"card": calc, "name": "share japan", "text": '=COUNTIF(mpg[origin] = "japan") / cars'})
    b.command("add_formula_column", {"card": mpg, "name": "vs mean", "text": '=IF([mpg] > {mean mpg}, "above", "below")'})

    piv = b.command("pivot", {"card": mpg, "index": [col(mpg, "model_year")], "columns": [col(mpg, "origin")],
                              "values": [col(mpg, "mpg")], "agg": "mean", "name": "mpg by year"})["card"]
    grp = b.command("group_by", {"card": mpg, "keys": [col(mpg, "origin"), col(mpg, "cylinders")],
                                 "aggs": [{"col": col(mpg, "mpg"), "fn": "mean"},
                                          {"col": col(mpg, "horsepower"), "fn": "max"},
                                          {"col": col(mpg, "name"), "fn": "size", "name": "cars"}],
                                 "name": "by origin"})["card"]
    b.command("melt", {"card": iris, "id_vars": [col(iris, "species")], "name": "iris long"})
    b.command("group_by", {"card": iris, "keys": [col(iris, "species")],
                           "aggs": [{"col": col(iris, "petal_length"), "fn": "mean"},
                                    {"col": col(iris, "petal_width"), "fn": "mean"}], "name": "iris means"})
    b.command("new_plot", {"card": mpg, "name": "weight vs mpg",
                           "spec": {"mark": "point", "x": col(mpg, "weight"), "y": [col(mpg, "mpg")],
                                    "color": col(mpg, "origin")}})
    b.command("new_plot", {"card": piv, "name": "mpg trend",
                           "spec": {"mark": "line", "x": b.cards[piv].cols.id("model_year"),
                                    "y": [b.cards[piv].cols.id(n) for n in ("europe", "japan", "usa")]}})
    b.command("new_plot", {"card": iris, "name": "petal length",
                           "spec": {"mark": "histogram", "x": col(iris, "petal_length"), "y": [],
                                    "color": col(iris, "species"), "bins": 24}})
    _ = grp
    b.recompute()
    # tidy layout: sources left, derived to the right
    layout = {mpg: (40, 40), iris: (40, 560), piv: (720, 40), grp: (720, 470)}
    for cid, c in b.cards.items():
        if cid in layout:
            c.x, c.y = layout[cid]
    names = {c.name: c for c in b.cards.values()}
    for name, (x, y) in {"iris long": (720, 900), "iris means": (720, 1330), "weight vs mpg": (1380, 40),
                         "mpg trend": (1380, 470), "petal length": (1380, 900), "kpis": (40, 1080)}.items():
        names[name].x, names[name].y = x, y
    names["kpis"].h = 200
    out = os.path.join(ROOT, "samples", "demo.stb")
    persist.save(b, out)
    print("wrote", out, "with", len(b.cards), "cards")


if __name__ == "__main__":
    main()
