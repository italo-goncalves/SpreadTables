"""Help for every built-in formula function: syntax, what it does, an example.

This is the one place function help is written. The interface shows it on hover and in the
function help page, and `docs/functions.md` is generated from it
(`python -m spreadtables_kernel.function_docs > ../docs/functions.md`). A test checks that
every function in formula.FUNCTIONS has an entry and that the Markdown file is current.
"""

from __future__ import annotations

# category -> heading, in the order the help page shows them
CATEGORIES = {
    "math": "Math",
    "logic": "Logic",
    "text": "Text",
    "date": "Dates",
    "aggregate": "Aggregates",
    "window": "Window (row order)",
    "lookup": "Lookup",
    "distribution": "Distributions",
    "random": "Random draws (Sample tables only)",
}

# name -> (syntax, description, example)
DOCS: dict[str, tuple[str, str, str]] = {
    # math
    "ABS": ("ABS(x)", "The absolute value of x.", "=ABS([change])"),
    "ROUND": ("ROUND(x, digits)", "x rounded to `digits` decimal places (0 when left out).", "=ROUND([price] * 1.1, 2)"),
    "FLOOR": ("FLOOR(x)", "The largest whole number not above x.", "=FLOOR([hours])"),
    "CEIL": ("CEIL(x)", "The smallest whole number not below x.", "=CEIL([boxes needed])"),
    "SQRT": ("SQRT(x)", "The square root of x.", "=SQRT([area])"),
    "LOG": ("LOG(x, base)", "The logarithm of x in `base` (10 when left out).", "=LOG([concentration])"),
    "LN": ("LN(x)", "The natural logarithm of x.", "=LN([ratio])"),
    "EXP": ("EXP(x)", "e raised to the power x.", "=EXP(-[k] * [t])"),
    "POWER": ("POWER(x, y)", "x raised to the power y; the same as x ^ y.", "=POWER([radius], 2)"),
    "MOD": ("MOD(x, y)", "The remainder of x divided by y.", "=MOD([day], 7)"),
    "SIGN": ("SIGN(x)", "1 for a positive x, -1 for a negative one, 0 for zero.", "=SIGN([balance])"),
    "CLIP": ("CLIP(x, low, high)", "x limited to the range from `low` to `high`.", "=CLIP([grade], 0, 100)"),
    # logic
    "IF": ("IF(condition, then, else)", "`then` where the condition is true, `else` where it is false or missing.",
           '=IF([margin] < 0, "loss", "profit")'),
    "IFS": ("IFS(condition1, value1, condition2, value2, …, default)",
            "The value of the first condition that is true; the optional last argument is used when none is.",
            '=IFS([score] >= 90, "A", [score] >= 75, "B", "C")'),
    "ISNA": ("ISNA(x)", "True where x is missing.", "=ISNA([email])"),
    "COALESCE": ("COALESCE(x, fallback, …)", "x, with missing values taken from the next argument that has one.",
                 "=COALESCE([mobile], [phone], \"none\")"),
    "BETWEEN": ("BETWEEN(x, low, high)", "True where x is from `low` to `high`, both included.",
                "=BETWEEN([age], 18, 65)"),
    # text
    "LEN": ("LEN(text)", "The number of characters.", "=LEN([code])"),
    "UPPER": ("UPPER(text)", "The text in capitals.", "=UPPER([state])"),
    "LOWER": ("LOWER(text)", "The text in lower case.", "=LOWER([email])"),
    "TRIM": ("TRIM(text)", "The text without spaces at the start and end.", "=TRIM([name])"),
    "LEFT": ("LEFT(text, n)", "The first n characters.", "=LEFT([postcode], 3)"),
    "RIGHT": ("RIGHT(text, n)", "The last n characters.", "=RIGHT([account], 4)"),
    "MID": ("MID(text, start, length)", "`length` characters from position `start` (the first is 1).",
            "=MID([sku], 4, 2)"),
    "CONCAT": ("CONCAT(a, b, …)", "The arguments joined as text; the same as a & b.", '=CONCAT([first], " ", [last])'),
    "CONTAINS": ("CONTAINS(text, part)", "True where the text contains `part` (case matters).",
                 '=CONTAINS([notes], "urgent")'),
    "REPLACE": ("REPLACE(text, old, new)", "The text with every `old` replaced by `new`.", '=REPLACE([phone], "-", "")'),
    "SPLIT": ("SPLIT(text, separator, n)", "Piece number n (the first is 1) of the text cut at each separator.",
              '=SPLIT([full name], " ", 1)'),
    "SQUISH": ("SQUISH(text)", "The text without spaces at the start and end, and with every run of spaces inside "
               "made one space.", "=SQUISH([address])"),
    "PROPER": ("PROPER(text)", "The text with each word capitalised.", "=PROPER(LOWER([name]))"),
    "UNACCENT": ("UNACCENT(text)", "The text without accents (é becomes e); other characters are kept.",
                 "=UNACCENT([city])"),
    "REGEXREPLACE": ("REGEXREPLACE(text, pattern, replacement)",
                     "The text with every match of a regular expression replaced; `\\1` in the replacement "
                     "is the first group.", '=REGEXREPLACE([phone], "[^0-9]", "")'),
    "NUMBER": ("NUMBER(text)", "The text read as a number; missing where it is not one.",
               '=NUMBER(REPLACE([length], ",", "."))'),
    "TEXT": ("TEXT(x)", "x as text, for example a number to join with words.", '=TEXT([year]) & "-Q1"'),
    # dates
    "DATE": ("DATE(year, month, day)", "A date.", "=[date] >= DATE(2026, 1, 1)"),
    "YEAR": ("YEAR(date)", "The year of a date.", "=YEAR([order date])"),
    "MONTH": ("MONTH(date)", "The month of a date, 1 to 12.", "=MONTH([order date])"),
    "DAY": ("DAY(date)", "The day of the month, 1 to 31.", "=DAY([order date])"),
    "WEEKDAY": ("WEEKDAY(date)", "The day of the week, 1 for Monday to 7 for Sunday.", "=WEEKDAY([date]) >= 6"),
    "TODAY": ("TODAY()", "Today's date.", "=DATEDIFF([due], TODAY())"),
    "DATEDIFF": ("DATEDIFF(start, end)", "The number of days from `start` to `end`.",
                 "=DATEDIFF([ordered], [shipped])"),
    "EOMONTH": ("EOMONTH(date)", "The last day of the date's month.", "=EOMONTH([invoice date])"),
    # aggregates
    "SUM": ("SUM(column, by=[group])", "The total of a column; with by=, the total of each group, on every row.",
            "=[revenue] / SUM([revenue])"),
    "MEAN": ("MEAN(column, by=[group])", "The average, ignoring missing values; with by=, per group.",
             "=[mpg] - MEAN([mpg], by=[cylinders])"),
    "MEDIAN": ("MEDIAN(column, by=[group])", "The middle value; with by=, per group.", "=MEDIAN(sales[price])"),
    "MIN": ("MIN(column, by=[group])  ·  MIN(a, b, …)",
            "The smallest value of a column (with by=, per group); with several arguments, the smallest of "
            "them on each row.", "=MIN([stock], [ordered])"),
    "MAX": ("MAX(column, by=[group])  ·  MAX(a, b, …)",
            "The largest value of a column (with by=, per group); with several arguments, the largest of them "
            "on each row.", "=MAX([balance], 0)"),
    "COUNT": ("COUNT(column, by=[group])", "The number of values that are not missing.", "=COUNT([email])"),
    "COUNTA": ("COUNTA(column, by=[group])", "The number of rows, missing values included; with by=, rows per group.",
               "=COUNTA([id], by=[region])"),
    "COUNTUNIQUE": ("COUNTUNIQUE(column, by=[group])", "The number of different values.",
                    "=COUNTUNIQUE(orders[customer])"),
    "STD": ("STD(column, by=[group])", "The sample standard deviation.", "=([x] - MEAN([x])) / STD([x])"),
    "VAR": ("VAR(column, by=[group])", "The sample variance.", "=VAR([residual])"),
    "QUANTILE": ("QUANTILE(column, q, by=[group])", "The value below which a fraction q of the values lie (0.5: the median).",
                 "=[price] > QUANTILE([price], 0.9)"),
    "FIRST": ("FIRST(column)", "The value in the first row.", "=FIRST(params[k])"),
    "LAST": ("LAST(column)", "The value in the last row.", "=LAST(prices[close])"),
    "SUMIF": ("SUMIF(values, condition)", "The total of the values on rows where the condition is true.",
              '=SUMIF(sales[amount], sales[region] = "N")'),
    "COUNTIF": ("COUNTIF(condition)  ·  COUNTIF(values, condition)",
                "The number of rows where the condition is true; with values first, those rows whose value is "
                "not missing.", "=COUNTIF(orders[status] = \"late\")"),
    "MEANIF": ("MEANIF(values, condition)", "The average of the values on rows where the condition is true.",
               '=MEANIF(sales[amount], sales[region] = "N")'),
    # window
    "RANK": ("RANK(column, by=[group])", "The rank of each value, 1 for the largest; ties share the best rank.",
             "=RANK([sales], by=[region])"),
    "CUMSUM": ("CUMSUM(column, by=[group])", "The running total down the rows (restarting in each group with by=).",
               "=CUMSUM([amount])"),
    "LAG": ("LAG(column, n, by=[group])", "The value n rows earlier (1 when left out); missing for the first rows.",
            "=[price] - LAG([price])"),
    "LEAD": ("LEAD(column, n, by=[group])", "The value n rows later (1 when left out); missing for the last rows.",
             "=LEAD([date]) - [date]"),
    "ROWNUM": ("ROWNUM(by=[group])", "The row's position, 1 for the first row (counted within each group with by=).",
               "=ROWNUM() <= 10"),
    "PREV": ("PREV(own column, start, by=[group])",
             "Inside a formula column, that same column's value in the row before; the first row (of each group) "
             "gets `start`. For running balances and other recurrences.", "=PREV([balance], 0) + [in] - [out]"),
    "LUMP": ("LUMP(column, keep, other)",
             "The categories outside the `keep` most frequent (or, with `keep` under 1, under that share of "
             "the rows) replaced by `other` (\"Other\" when left out); missing values stay missing.",
             "=LUMP([manufacturer], 10)"),
    "LUMPMIN": ("LUMPMIN(column, n, other)",
                "The categories with fewer than n rows replaced by `other` (\"Other\" when left out).",
                '=LUMPMIN([deck], 20, "rare")'),
    # lookup
    "LOOKUP": ("LOOKUP(key, table[key column], table[value column])",
               "For each key, the value from the first row of the other table whose key column matches; missing "
               "when none does.", "=LOOKUP([sku], products[sku], products[name])"),
}


def _distribution_docs() -> dict[str, tuple[str, str, str]]:
    """Help for the distribution and draw functions, written from formula.FAMILIES."""
    from .formula import DISCRETE, FAMILIES
    example = {"normal": "100, 15", "lognormal": "0, 0.5", "uniform": "0, 1", "triangular": "2, 5, 9",
               "pert": "2, 5, 9", "truncnormal": "0, 1, -1, 2", "beta": "2, 5", "gamma": "2, 1.5",
               "exponential": "0.5", "weibull": "1.5, 3", "student_t": "5", "chisq": "3", "poisson": "4",
               "binomial": "10, 0.3", "negbinomial": "3, 0.4", "geometric": "0.25", "bernoulli": "0.1"}
    out: dict[str, tuple[str, str, str]] = {}
    for fam, (name, params, what) in FAMILIES.items():
        ps = ", ".join(params)
        ex = example[fam]
        out[name] = (f"{name}({ps})", f"A random draw from {what}, one per row of the Sample table.",
                     f"={name}({ex})")
        dens = "probability of exactly x" if fam in DISCRETE else "density at x"
        out[f"PDF_{name}"] = (f"PDF_{name}(x, {ps})", f"The {dens} for {what}.", f"=PDF_{name}([x], {ex})")
        out[f"CDF_{name}"] = (f"CDF_{name}(x, {ps})", f"The probability of a value at most x for {what}.",
                              f"=1 - CDF_{name}([x], {ex})")
        out[f"QUANTILE_{name}"] = (f"QUANTILE_{name}(p, {ps})",
                                   f"The value below which a fraction p of {what} lies.",
                                   f"=QUANTILE_{name}(0.95, {ex})")
    out["CHOICE"] = ("CHOICE(value, weight, value, weight, …)  ·  CHOICE(values, weights)",
                     "A random value, each with the chance its weight gives (equal chances without weights); the "
                     "values and weights can be two columns of a table.", '=CHOICE("low", 3, "high", 1)')
    out["RESAMPLE"] = ("RESAMPLE(column)", "A random value from the column, drawn with replacement (an empirical "
                       "distribution).", "=RESAMPLE(faithful[waiting])")
    return out


DOCS.update(_distribution_docs())


def as_json() -> dict[str, dict]:
    return {name: {"syntax": s, "description": d, "example": e} for name, (s, d, e) in DOCS.items()}


def markdown(functions: dict) -> str:
    """The function reference as Markdown, grouped by category."""
    out = ["# Formula functions", "",
           "Generated from `kernel/spreadtables_kernel/function_docs.py`; edit that file, then run",
           "`python -m spreadtables_kernel.function_docs > ../docs/functions.md` from `kernel/`.", "",
           "Columns are written in brackets (`[price]`), other tables and calc values by name",
           "(`sales[price]`, `tax_rate`), and cells of a calc table by row name (`[amount]@Revenue`).", ""]
    for cat, title in CATEGORIES.items():
        names = [n for n, spec in functions.items() if spec[4] == cat]
        if not names:
            continue
        out += [f"## {title}", "", "| Function | What it gives | Example |", "|---|---|---|"]
        for n in names:
            s, d, e = DOCS[n]
            out.append(f"| `{s}` | {d} | `{e}` |")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    from .formula import FUNCTIONS
    print(markdown(FUNCTIONS), end="")
