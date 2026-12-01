"""Build the sample boards that show the features of SPEC section 17.

Run from the repository root:  kernel/.venv/bin/python kernel/scripts/make_samples.py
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


if __name__ == "__main__":
    penguins()
    cleaning()
