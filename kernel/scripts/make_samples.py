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


if __name__ == "__main__":
    penguins()
