import json
import os

import numpy as np
import pandas as pd
import pytest

from spreadtables_kernel import formula as F
from spreadtables_kernel import names as N

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "formula_tokens.json")


# ---- names ---------------------------------------------------------------------------

def test_normalize_spaces_and_invisible():
    assert N.normalize("  a b​\tc\n ") == "a b c"
    assert N.normalize(("sales", 2024)) == "sales · 2024"
    assert N.normalize(2024.0) == "2024"
    assert N.normalize(pd.Timestamp("2026-01-31")) == "2026-01-31"


def test_validate_case_clash_and_limits():
    with pytest.raises(N.NameError_):
        N.validate("Price", ["price"])
    with pytest.raises(N.NameError_):
        N.validate("   ")
    with pytest.raises(N.NameError_):
        N.validate("x" * 256)
    assert N.validate("x" * 255) == "x" * 255
    # NFC vs NFD clash
    with pytest.raises(N.NameError_):
        N.validate("Preço", ["Preço"])


def test_dedupe_import_headers():
    names, changes = N.dedupe(["a", "", "a", "Unnamed: 3", "b\nc", 7, "A"])
    assert names == ["a", "column_2", "a (2)", "column_4", "b c", "7", "A (3)"]
    assert len(changes) >= 5


def test_quoting():
    assert N.quote_column("a[1]") == "[a[1]]]"
    assert N.quote_board("sales 2026") == "{sales 2026}"
    assert N.quote_board("a}b") == "{a}}b}"
    assert N.quote_board("preço") == "preço"
    assert N.quote_board("and") == "{and}"
    assert N.quote_board("sum", F.FUNCTION_NAMES) == "{sum}"
    assert N.quote_board("2024 data") == "{2024 data}"


def test_python_identifiers():
    taken = set()
    assert N.python_identifier("Vendas 2026", taken) == "vendas_2026"
    assert N.python_identifier("2024 data", taken) == "t_2024_data"
    assert N.python_identifier("class", taken) == "class_"
    assert N.python_identifier("Vendas-2026", taken) == "vendas_2026_2"
    assert N.python_identifier("Preço unitário (R$)", taken) == "preco_unitario_r"
    assert N.python_identifier("🚗", taken) == "table"


# ---- lexer: shared fixture with the TypeScript lexer -------------------------------------

def test_lexer_fixture():
    cases = json.load(open(FIX, encoding="utf-8"))
    for case in cases:
        toks = F.lex(case["formula"])
        got = [[t.kind, t.text] + (["error"] if t.error else []) for t in toks]
        assert got == case["tokens"], case["formula"]


# ---- parser / render -----------------------------------------------------------------------

def _scope(cols):
    vals = {"tax_rate": ("value", "c9", "v1"), "fx": ("table", "c8")}
    return F.Scope(cols={n: f"k{i}" for i, n in enumerate(cols)},
                   board=lambda n: vals.get(n),
                   table_cols=lambda c: {"usd": "k1", "code": "k2"})


def _namer(cols):
    byid = {f"k{i}": n for i, n in enumerate(cols)}
    return F.Namer(col=byid.__getitem__, card=lambda c: {"c8": "fx rates", "c9": "calc"}[c],
                   tcol=lambda c, k: {"k1": "usd", "k2": "code"}[k], value=lambda c, v: "tax_rate",
                   pyname=lambda c: {"c8": "fx_rates"}.get(c, c), pyvalue=lambda c, v: "tax_rate")


@pytest.mark.parametrize("src,canon", [
    ("=[a]+[b]*2", "=[a] + [b] * 2"),
    ("=([a]+[b])*2", "=([a] + [b]) * 2"),
    ("=-[a]^2", "=-[a] ^ 2"),
    ("=2^3^2", "=2 ^ 3 ^ 2"),
    ("=not [a] > 1 and [b] < 2", "=not [a] > 1 and [b] < 2"),
    ("=[a] in (1,2)", "=[a] in (1, 2)"),
    ("=round([a],2)", "=ROUND([a], 2)"),
    ("=SUM([a], by=[b])", "=SUM([a], by=[b])"),
    ("=[a] * tax_rate", "=[a] * tax_rate"),
    ("=SUM(fx[usd])", "=SUM({fx rates}[usd])"),
])
def test_parse_render(src, canon):
    cols = ["a", "b"]
    ast = F.resolve(F.parse(src), _scope(cols))
    assert F.render(ast, _namer(cols)) == canon


@pytest.mark.parametrize("src,msg", [
    ("=[a] +", "ends too early"),
    ("=FOO(1)", "Unknown function"),
    ("=[zzz]", "No column"),
    ("=[a] AND [b]", "lowercase"),
    ("=ROUND()", "takes 1 to 2"),
    ("=(1 2", "Expected"),
    ("=nothing_here", "Nothing called"),
    ("=fx", "is a table"),
])
def test_parse_errors(src, msg):
    with pytest.raises(F.FormulaError) as ei:
        F.resolve(F.parse(src), _scope(["a", "b"]))
    assert msg in ei.value.message


# ---- compile & evaluate ---------------------------------------------------------------------

DF = pd.DataFrame({"a": [1.0, 2.0, np.nan, 4.0], "b": [10, 20, 30, 40],
                   "g": ["x", "y", "x", "y"], "s": ["Ab ", "cd", None, "EF"],
                   "d": pd.to_datetime(["2026-01-15", "2026-02-10", "2026-03-01", None])})
FX = pd.DataFrame({"usd": [1.0, 2.0, 3.0], "code": ["x", "y", "z"]})


def ev(src):
    cols = list(DF.columns)
    ast = F.resolve(F.parse(src), F.Scope(cols={n: n for n in cols}, board=lambda n: {"fx": ("table", "c8"), "tax_rate": ("value", "c9", "v1")}.get(n),
                                          table_cols=lambda c: {"usd": "usd", "code": "code"}))
    namer = F.Namer(col=lambda c: c, card=lambda c: "fx", tcol=lambda c, k: k, value=lambda c, v: "tax_rate",
                    pyname=lambda c: "fx", pyvalue=lambda c, v: "tax_rate")
    code, kind = F.compile_(ast, namer)
    return F.evaluate(code, {"df": DF, "fx": FX, "tax_rate": 0.5}), code


def test_eval_arith_and_na():
    v, code = ev("=[a] * [b] ?? 0")
    assert code == "(df['a'] * df['b']).fillna(0)"
    assert v.tolist() == [10.0, 40.0, 0.0, 160.0]


def test_eval_if_and_in():
    v, _ = ev('=IF([g] in ("x"), "X!", [g])')
    assert v.tolist() == ["X!", "y", "X!", "y"]


def test_eval_aggregates_and_by():
    v, _ = ev("=[b] / SUM([b])")
    assert v.round(2).tolist() == [0.1, 0.2, 0.3, 0.4]
    v, _ = ev("=SUM([b], by=[g])")
    assert v.tolist() == [40, 60, 40, 60]
    v, _ = ev("=RANK([b], by=[g])")
    assert v.tolist() == [2.0, 2.0, 1.0, 1.0]
    v, _ = ev("=SUMIF([b], [g] = \"y\")")
    assert v == 60
    v, _ = ev("=COUNTIF([b] > 15)")
    assert v == 3


def test_eval_text_and_dates():
    v, _ = ev("=UPPER(TRIM([s]))")
    assert v.tolist()[:2] == ["AB", "CD"]
    v, _ = ev("=[g] & \"-\" & [b]")
    assert v.tolist() == ["x-10", "y-20", "x-30", "y-40"]
    v, _ = ev("=MONTH([d])")
    assert v.tolist()[:3] == [1, 2, 3]
    v, _ = ev("=DATEDIFF([d], DATE(2026, 3, 1))")
    assert v.tolist()[:3] == [45, 19, 0]
    v, _ = ev("=MID(\"abcdef\", 2, 3)")
    assert v == "bcd"


def test_eval_other_table_and_lookup():
    v, _ = ev("=SUM(fx[usd]) * tax_rate")
    assert v == 3.0
    v, _ = ev("=LOOKUP([g], fx[code], fx[usd])")
    assert v.tolist() == [1.0, 2.0, 1.0, 2.0]
    # a column of another table next to this table's columns stands for a single value:
    # fine for a one-row table, an error when the formula runs otherwise
    with pytest.raises(ValueError, match="single value"):
        ev("=[a] * fx[usd]")


def test_eval_window():
    v, _ = ev("=CUMSUM([b])")
    assert v.tolist() == [10, 30, 60, 100]
    v, _ = ev("=LAG([b])")
    assert v.isna().iloc[0] and v.iloc[1] == 10
    v, _ = ev("=ROWNUM()")
    assert v.tolist() == [1, 2, 3, 4]


# ---- function help ---------------------------------------------------------------------------

def test_every_function_is_documented_and_the_reference_is_current():
    from spreadtables_kernel import function_docs as D
    assert set(D.DOCS) == set(F.FUNCTIONS)
    for name, (syntax, description, example) in D.DOCS.items():
        assert syntax.startswith(name + "("), name
        assert description.endswith("."), name
        F.parse(example)   # every example is a valid formula
    assert {spec[4] for spec in F.FUNCTIONS.values()} <= set(D.CATEGORIES)
    ref = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "functions.md")
    with open(ref, encoding="utf-8") as fh:
        assert fh.read() == D.markdown(F.FUNCTIONS), \
            "docs/functions.md is out of date: run python -m spreadtables_kernel.function_docs > ../docs/functions.md"
