"""Cleaning (SPEC 17.3): functions, Cleaned tables, Similar values, profile, row steps.

Uses samples/mpg.csv (real misspellings of car makes) and samples/penguins_messy.csv
(made by kernel/scripts/make_messy.py)."""

import os
import runpy

import pandas as pd
import pytest

from spreadtables_kernel import cleaning as CL
from spreadtables_kernel import fileio, script
from spreadtables_kernel.board import Board, CommandError

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "samples")


def cmd(b, _c, **p):
    out = b.command(_c, p)
    b.recompute()
    return out


def imp(b: Board, name: str) -> str:
    path = os.path.join(SAMPLES, name)
    df, changes, code = fileio.read(path)
    b.begin("import_file")
    c = b.add_table(df, os.path.splitext(name)[0], origin={"type": "source", "file": path, "read_code": code},
                    changes=changes)
    b.commit()
    b.recompute()
    return c.id


def col(b, t, name):
    return b.cards[t].cols.id(name)


def test_text_and_regroup_functions():
    b = Board()
    t = cmd(b, "new_table", rows=6, columns=[{"name": "c", "kind": "text"}],
            data={"c": ["  São  Paulo ", "a", "a", "b", "c", None]})["card"]
    for name, f in [("sq", "=SQUISH([c])"), ("un", "=UNACCENT(SQUISH([c]))"), ("pr", "=PROPER([c])"),
                    ("rx", '=REGEXREPLACE([c], "[ab]", "x")'), ("top", "=LUMP([c], 1)"),
                    ("share", '=LUMP([c], 0.3, "rare")'), ("min", "=LUMPMIN([c], 2)")]:
        cmd(b, "add_formula_column", card=t, name=name, text=f)
    df = b.cards[t].df
    assert df["sq"][0] == "São Paulo" and df["un"][0] == "Sao Paulo"
    assert df["pr"][1] == "A" and df["rx"][3] == "x"
    assert df["top"].tolist()[:5] == ["Other", "a", "a", "Other", "Other"] and pd.isna(df["top"][5])
    assert df["share"].tolist()[:5] == ["rare", "a", "a", "rare", "rare"]
    assert df["min"].tolist()[:5] == ["Other", "a", "a", "Other", "Other"]


def test_formula_columns_can_sit_anywhere_and_use_any_column():
    b = Board()
    t = cmd(b, "new_table", rows=2, columns=[{"name": "a", "kind": "float"}, {"name": "b", "kind": "float"}],
            data={"a": [1, 2], "b": [10, 20]})["card"]
    cmd(b, "add_formula_column", card=t, name="a2", text="=[a] + [b]", after=col(b, t, "a"))
    assert b.cards[t].cols.names() == ["a", "a2", "b"]
    assert b.cards[t].df["a2"].tolist() == [11, 22]
    cmd(b, "add_formula_column", card=t, name="a3", text="=[a2] * 2", after=col(b, t, "a"))
    assert b.cards[t].cols.names() == ["a", "a2", "a3", "b"]
    with pytest.raises(CommandError, match="loop"):
        cmd(b, "edit_formula_column", card=t, col=col(b, t, "a2"), text="=[a3]")


@pytest.fixture
def mpg():
    b = Board()
    t = imp(b, "mpg.csv")
    cmd(b, "clean_column", card=t, col=col(b, t, "name"), text='=SPLIT([name], " ", 1)', name="make", dest="this")
    return b, t


def test_similar_values_find_the_misspelled_makes(mpg):
    b, t = mpg
    groups = CL.similar_groups(b, t, col(b, t, "make"))["groups"]
    found = {g["to"]: sorted(v["value"] for v in g["values"]) for g in groups}
    assert found == {"chevrolet": ["chevroelt", "chevrolet"], "toyota": ["toyota", "toyouta"],
                     "volkswagen": ["vokswagen", "volkswagen"], "mazda": ["maxda", "mazda"]}
    assert CL.similar_groups(b, t, col(b, t, "make"), "fold")["groups"] == []


def test_mapping_table_and_a_cleaned_table_of_steps(mpg, tmp_path):
    b, t = mpg
    make = col(b, t, "make")
    groups = CL.similar_groups(b, t, make)["groups"]
    groups.append({"to": "chevrolet", "values": ["chevy"]})                 # merged by hand
    groups.append({"to": "volkswagen", "values": ["vw"]})
    out = cmd(b, "map_values", card=t, col=make, groups=groups, dest="new")
    ct, m = b.cards[out["card"]], b.cards[out["map"]]
    assert ct.name == "mpg cleaned" and len(m.df) == 37   # every make, the kept ones to themselves
    assert b.cards[t].df["make"].nunique() == 37                     # the source is unchanged
    assert ct.df["make"].value_counts()["chevrolet"] == 43 + 1 + 3
    steps = b.meta()["cards"][-1]["clean"] if b.meta()["cards"][-1]["id"] == ct.id else \
        next(c for c in b.meta()["cards"] if c["id"] == ct.id)["clean"]
    assert steps[0]["changed"] == 1 + 1 + 1 + 2 + 3 + 6
    # more steps collect in the same Cleaned table
    cmd(b, "clean_column", card=t, col=make, text="=LUMP([make], 10)", dest="auto")
    assert ct.df["make"].nunique() == 11
    cmd(b, "edit_clean_step", card=ct.id, index=1, enabled=False)
    assert ct.df["make"].nunique() == 37 - 6
    cmd(b, "move_clean_step", card=ct.id, index=1, to=0)
    cmd(b, "edit_clean_step", card=ct.id, index=0, enabled=True)
    assert ct.df["make"].nunique() == 11                               # LUMP first, then the mapping
    cmd(b, "delete_clean_step", card=ct.id, index=0)
    assert ct.df["make"].nunique() == 31
    # the exported script makes the same Cleaned table
    path = str(tmp_path / "b.py")
    script.export(b, path)
    ns = runpy.run_path(path)
    assert ns["mpg_cleaned"]["make"].tolist() == ct.df["make"].tolist()


def test_profile_points_at_problems_and_new_values():
    b = Board()
    t = imp(b, "penguins_messy.csv")
    p = CL.profile(b, t, col(b, t, "bill_length_mm"))
    assert p["kind"] == "text" and p["numbers"]["share"] > 0.95 and p["numbers"]["comma"] > 10
    s = CL.profile(b, t, col(b, t, "species"))
    assert s["spaces"] > 10 and s["similar_groups"] == 3 and s["rare"]["once"] >= 2
    n = CL.profile(b, t, col(b, t, "body_mass_g"))
    assert n["kind"] == "float" and n["outliers"]["low"] + n["outliers"]["high"] == 0
    out = cmd(b, "map_values", card=t, col=col(b, t, "species"),
              groups=CL.similar_groups(b, t, col(b, t, "species"))["groups"], dest="this")
    clean = b.cards[t].cols.id("species clean")
    assert sorted(b.cards[t].df["species clean"].unique()) == ["Adelie", "Chinstrap", "Gentoo"]
    assert CL.profile(b, t, clean)["uncovered"]["values"] == []
    cmd(b, "edit_cell", card=t, row=0, col=col(b, t, "species"), text="Emperor")
    assert CL.profile(b, t, clean)["uncovered"]["values"] == ["Emperor"]
    cmd(b, "add_to_mapping", card=out["map"], values=["Emperor"])
    assert CL.profile(b, t, clean)["uncovered"]["values"] == []


def test_row_steps_near_duplicates_and_rule_breaks():
    b = Board()
    t = imp(b, "penguins_messy.csv")
    out = cmd(b, "clean_rows", card=t, what="near_duplicates")
    ct = b.cards[out["card"]]
    assert len(b.cards[t].df) - len(ct.df) == 12
    cmd(b, "set_validation", card=t, cols=[col(b, t, "sex")], rule={"values": ["female", "male"]})
    bad = cmd(b, "clean_rows", card=t, what="invalid", keep="bad")
    bt = b.cards[bad["card"]]
    assert bt.name == "penguins_messy rule breaks" and bt.id != ct.id
    assert set(bt.df["sex"].str.lower()) <= {".", "m", "f"}
    # a step that names a column the source no longer has warns instead of failing
    cmd(b, "clean_column", card=t, col=col(b, t, "island"), text="=SQUISH([island])", dest="cleaned")
    cmd(b, "rename_column", card=t, col=col(b, t, "island"), name="isle")
    steps = next(c for c in b.meta()["cards"] if c["id"] == ct.id)["clean"]
    assert steps[1]["error"] and "island" in steps[1]["error"]
    assert ct.df is not None
