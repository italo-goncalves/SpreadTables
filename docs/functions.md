# Formula functions

Generated from `kernel/spreadtables_kernel/function_docs.py`; edit that file, then run
`python -m spreadtables_kernel.function_docs > ../docs/functions.md` from `kernel/`.

Columns are written in brackets (`[price]`), other tables and calc values by name
(`sales[price]`, `tax_rate`), and cells of a calc table by row name (`[amount]@Revenue`).

## Math

| Function | What it gives | Example |
|---|---|---|
| `ABS(x)` | The absolute value of x. | `=ABS([change])` |
| `ROUND(x, digits)` | x rounded to `digits` decimal places (0 when left out). | `=ROUND([price] * 1.1, 2)` |
| `FLOOR(x)` | The largest whole number not above x. | `=FLOOR([hours])` |
| `CEIL(x)` | The smallest whole number not below x. | `=CEIL([boxes needed])` |
| `SQRT(x)` | The square root of x. | `=SQRT([area])` |
| `LOG(x, base)` | The logarithm of x in `base` (10 when left out). | `=LOG([concentration])` |
| `LN(x)` | The natural logarithm of x. | `=LN([ratio])` |
| `EXP(x)` | e raised to the power x. | `=EXP(-[k] * [t])` |
| `POWER(x, y)` | x raised to the power y; the same as x ^ y. | `=POWER([radius], 2)` |
| `MOD(x, y)` | The remainder of x divided by y. | `=MOD([day], 7)` |
| `SIGN(x)` | 1 for a positive x, -1 for a negative one, 0 for zero. | `=SIGN([balance])` |
| `CLIP(x, low, high)` | x limited to the range from `low` to `high`. | `=CLIP([grade], 0, 100)` |

## Logic

| Function | What it gives | Example |
|---|---|---|
| `IF(condition, then, else)` | `then` where the condition is true, `else` where it is false or missing. | `=IF([margin] < 0, "loss", "profit")` |
| `IFS(condition1, value1, condition2, value2, …, default)` | The value of the first condition that is true; the optional last argument is used when none is. | `=IFS([score] >= 90, "A", [score] >= 75, "B", "C")` |
| `ISNA(x)` | True where x is missing. | `=ISNA([email])` |
| `COALESCE(x, fallback, …)` | x, with missing values taken from the next argument that has one. | `=COALESCE([mobile], [phone], "none")` |
| `BETWEEN(x, low, high)` | True where x is from `low` to `high`, both included. | `=BETWEEN([age], 18, 65)` |

## Text

| Function | What it gives | Example |
|---|---|---|
| `LEN(text)` | The number of characters. | `=LEN([code])` |
| `UPPER(text)` | The text in capitals. | `=UPPER([state])` |
| `LOWER(text)` | The text in lower case. | `=LOWER([email])` |
| `TRIM(text)` | The text without spaces at the start and end. | `=TRIM([name])` |
| `LEFT(text, n)` | The first n characters. | `=LEFT([postcode], 3)` |
| `RIGHT(text, n)` | The last n characters. | `=RIGHT([account], 4)` |
| `MID(text, start, length)` | `length` characters from position `start` (the first is 1). | `=MID([sku], 4, 2)` |
| `CONCAT(a, b, …)` | The arguments joined as text; the same as a & b. | `=CONCAT([first], " ", [last])` |
| `CONTAINS(text, part)` | True where the text contains `part` (case matters). | `=CONTAINS([notes], "urgent")` |
| `REPLACE(text, old, new)` | The text with every `old` replaced by `new`. | `=REPLACE([phone], "-", "")` |
| `SPLIT(text, separator, n)` | Piece number n (the first is 1) of the text cut at each separator. | `=SPLIT([full name], " ", 1)` |
| `TEXT(x)` | x as text, for example a number to join with words. | `=TEXT([year]) & "-Q1"` |
| `SQUISH(text)` | The text without spaces at the start and end, and with every run of spaces inside made one space. | `=SQUISH([address])` |
| `PROPER(text)` | The text with each word capitalised. | `=PROPER(LOWER([name]))` |
| `UNACCENT(text)` | The text without accents (é becomes e); other characters are kept. | `=UNACCENT([city])` |
| `NUMBER(text)` | The text read as a number; missing where it is not one. | `=NUMBER(REPLACE([length], ",", "."))` |
| `REGEXREPLACE(text, pattern, replacement)` | The text with every match of a regular expression replaced; `\1` in the replacement is the first group. | `=REGEXREPLACE([phone], "[^0-9]", "")` |

## Dates

| Function | What it gives | Example |
|---|---|---|
| `DATE(year, month, day)` | A date. | `=[date] >= DATE(2026, 1, 1)` |
| `YEAR(date)` | The year of a date. | `=YEAR([order date])` |
| `MONTH(date)` | The month of a date, 1 to 12. | `=MONTH([order date])` |
| `DAY(date)` | The day of the month, 1 to 31. | `=DAY([order date])` |
| `WEEKDAY(date)` | The day of the week, 1 for Monday to 7 for Sunday. | `=WEEKDAY([date]) >= 6` |
| `TODAY()` | Today's date. | `=DATEDIFF([due], TODAY())` |
| `DATEDIFF(start, end)` | The number of days from `start` to `end`. | `=DATEDIFF([ordered], [shipped])` |
| `EOMONTH(date)` | The last day of the date's month. | `=EOMONTH([invoice date])` |

## Aggregates

| Function | What it gives | Example |
|---|---|---|
| `SUM(column, by=[group])` | The total of a column; with by=, the total of each group, on every row. | `=[revenue] / SUM([revenue])` |
| `MEAN(column, by=[group])` | The average, ignoring missing values; with by=, per group. | `=[mpg] - MEAN([mpg], by=[cylinders])` |
| `MEDIAN(column, by=[group])` | The middle value; with by=, per group. | `=MEDIAN(sales[price])` |
| `MIN(column, by=[group])  ·  MIN(a, b, …)` | The smallest value of a column (with by=, per group); with several arguments, the smallest of them on each row. | `=MIN([stock], [ordered])` |
| `MAX(column, by=[group])  ·  MAX(a, b, …)` | The largest value of a column (with by=, per group); with several arguments, the largest of them on each row. | `=MAX([balance], 0)` |
| `COUNT(column, by=[group])` | The number of values that are not missing. | `=COUNT([email])` |
| `COUNTUNIQUE(column, by=[group])` | The number of different values. | `=COUNTUNIQUE(orders[customer])` |
| `STD(column, by=[group])` | The sample standard deviation. | `=([x] - MEAN([x])) / STD([x])` |
| `VAR(column, by=[group])` | The sample variance. | `=VAR([residual])` |
| `COUNTA(column, by=[group])` | The number of rows, missing values included; with by=, rows per group. | `=COUNTA([id], by=[region])` |
| `FIRST(column)` | The value in the first row. | `=FIRST(params[k])` |
| `LAST(column)` | The value in the last row. | `=LAST(prices[close])` |
| `QUANTILE(column, q, by=[group])` | The value below which a fraction q of the values lie (0.5: the median). | `=[price] > QUANTILE([price], 0.9)` |
| `SUMIF(values, condition)` | The total of the values on rows where the condition is true. | `=SUMIF(sales[amount], sales[region] = "N")` |
| `COUNTIF(condition)  ·  COUNTIF(values, condition)` | The number of rows where the condition is true; with values first, those rows whose value is not missing. | `=COUNTIF(orders[status] = "late")` |
| `MEANIF(values, condition)` | The average of the values on rows where the condition is true. | `=MEANIF(sales[amount], sales[region] = "N")` |

## Window (row order)

| Function | What it gives | Example |
|---|---|---|
| `RANK(column, by=[group])` | The rank of each value, 1 for the largest; ties share the best rank. | `=RANK([sales], by=[region])` |
| `CUMSUM(column, by=[group])` | The running total down the rows (restarting in each group with by=). | `=CUMSUM([amount])` |
| `LAG(column, n, by=[group])` | The value n rows earlier (1 when left out); missing for the first rows. | `=[price] - LAG([price])` |
| `LEAD(column, n, by=[group])` | The value n rows later (1 when left out); missing for the last rows. | `=LEAD([date]) - [date]` |
| `ROWNUM(by=[group])` | The row's position, 1 for the first row (counted within each group with by=). | `=ROWNUM() <= 10` |
| `PREV(own column, start, by=[group])` | Inside a formula column, that same column's value in the row before; the first row (of each group) gets `start`. For running balances and other recurrences. | `=PREV([balance], 0) + [in] - [out]` |
| `LUMP(column, keep, other)` | The categories outside the `keep` most frequent (or, with `keep` under 1, under that share of the rows) replaced by `other` ("Other" when left out); missing values stay missing. | `=LUMP([manufacturer], 10)` |
| `LUMPMIN(column, n, other)` | The categories with fewer than n rows replaced by `other` ("Other" when left out). | `=LUMPMIN([deck], 20, "rare")` |

## Lookup

| Function | What it gives | Example |
|---|---|---|
| `LOOKUP(key, table[key column], table[value column])` | For each key, the value from the first row of the other table whose key column matches; missing when none does. | `=LOOKUP([sku], products[sku], products[name])` |

## Distributions

| Function | What it gives | Example |
|---|---|---|
| `PDF_NORMAL(x, mean, sd)` | The density at x for the normal distribution. | `=PDF_NORMAL([x], 100, 15)` |
| `CDF_NORMAL(x, mean, sd)` | The probability of a value at most x for the normal distribution. | `=1 - CDF_NORMAL([x], 100, 15)` |
| `QUANTILE_NORMAL(p, mean, sd)` | The value below which a fraction p of the normal distribution lies. | `=QUANTILE_NORMAL(0.95, 100, 15)` |
| `PDF_LOGNORMAL(x, meanlog, sdlog)` | The density at x for the lognormal distribution (mean and standard deviation of the logarithm). | `=PDF_LOGNORMAL([x], 0, 0.5)` |
| `CDF_LOGNORMAL(x, meanlog, sdlog)` | The probability of a value at most x for the lognormal distribution (mean and standard deviation of the logarithm). | `=1 - CDF_LOGNORMAL([x], 0, 0.5)` |
| `QUANTILE_LOGNORMAL(p, meanlog, sdlog)` | The value below which a fraction p of the lognormal distribution (mean and standard deviation of the logarithm) lies. | `=QUANTILE_LOGNORMAL(0.95, 0, 0.5)` |
| `PDF_UNIFORM(x, low, high)` | The density at x for the uniform distribution. | `=PDF_UNIFORM([x], 0, 1)` |
| `CDF_UNIFORM(x, low, high)` | The probability of a value at most x for the uniform distribution. | `=1 - CDF_UNIFORM([x], 0, 1)` |
| `QUANTILE_UNIFORM(p, low, high)` | The value below which a fraction p of the uniform distribution lies. | `=QUANTILE_UNIFORM(0.95, 0, 1)` |
| `PDF_TRIANGULAR(x, low, mode, high)` | The density at x for the triangular distribution. | `=PDF_TRIANGULAR([x], 2, 5, 9)` |
| `CDF_TRIANGULAR(x, low, mode, high)` | The probability of a value at most x for the triangular distribution. | `=1 - CDF_TRIANGULAR([x], 2, 5, 9)` |
| `QUANTILE_TRIANGULAR(p, low, mode, high)` | The value below which a fraction p of the triangular distribution lies. | `=QUANTILE_TRIANGULAR(0.95, 2, 5, 9)` |
| `PDF_PERT(x, low, mode, high)` | The density at x for the PERT (beta) distribution, smoother than the triangular. | `=PDF_PERT([x], 2, 5, 9)` |
| `CDF_PERT(x, low, mode, high)` | The probability of a value at most x for the PERT (beta) distribution, smoother than the triangular. | `=1 - CDF_PERT([x], 2, 5, 9)` |
| `QUANTILE_PERT(p, low, mode, high)` | The value below which a fraction p of the PERT (beta) distribution, smoother than the triangular lies. | `=QUANTILE_PERT(0.95, 2, 5, 9)` |
| `PDF_TRUNCNORMAL(x, mean, sd, low, high)` | The density at x for the normal distribution cut to [low, high]. | `=PDF_TRUNCNORMAL([x], 0, 1, -1, 2)` |
| `CDF_TRUNCNORMAL(x, mean, sd, low, high)` | The probability of a value at most x for the normal distribution cut to [low, high]. | `=1 - CDF_TRUNCNORMAL([x], 0, 1, -1, 2)` |
| `QUANTILE_TRUNCNORMAL(p, mean, sd, low, high)` | The value below which a fraction p of the normal distribution cut to [low, high] lies. | `=QUANTILE_TRUNCNORMAL(0.95, 0, 1, -1, 2)` |
| `PDF_BETA(x, a, b)` | The density at x for the beta distribution on 0 to 1. | `=PDF_BETA([x], 2, 5)` |
| `CDF_BETA(x, a, b)` | The probability of a value at most x for the beta distribution on 0 to 1. | `=1 - CDF_BETA([x], 2, 5)` |
| `QUANTILE_BETA(p, a, b)` | The value below which a fraction p of the beta distribution on 0 to 1 lies. | `=QUANTILE_BETA(0.95, 2, 5)` |
| `PDF_GAMMA(x, shape, scale)` | The density at x for the gamma distribution. | `=PDF_GAMMA([x], 2, 1.5)` |
| `CDF_GAMMA(x, shape, scale)` | The probability of a value at most x for the gamma distribution. | `=1 - CDF_GAMMA([x], 2, 1.5)` |
| `QUANTILE_GAMMA(p, shape, scale)` | The value below which a fraction p of the gamma distribution lies. | `=QUANTILE_GAMMA(0.95, 2, 1.5)` |
| `PDF_EXPONENTIAL(x, rate)` | The density at x for the exponential distribution (mean 1/rate). | `=PDF_EXPONENTIAL([x], 0.5)` |
| `CDF_EXPONENTIAL(x, rate)` | The probability of a value at most x for the exponential distribution (mean 1/rate). | `=1 - CDF_EXPONENTIAL([x], 0.5)` |
| `QUANTILE_EXPONENTIAL(p, rate)` | The value below which a fraction p of the exponential distribution (mean 1/rate) lies. | `=QUANTILE_EXPONENTIAL(0.95, 0.5)` |
| `PDF_WEIBULL(x, shape, scale)` | The density at x for the Weibull distribution. | `=PDF_WEIBULL([x], 1.5, 3)` |
| `CDF_WEIBULL(x, shape, scale)` | The probability of a value at most x for the Weibull distribution. | `=1 - CDF_WEIBULL([x], 1.5, 3)` |
| `QUANTILE_WEIBULL(p, shape, scale)` | The value below which a fraction p of the Weibull distribution lies. | `=QUANTILE_WEIBULL(0.95, 1.5, 3)` |
| `PDF_STUDENT_T(x, df)` | The density at x for Student's t distribution. | `=PDF_STUDENT_T([x], 5)` |
| `CDF_STUDENT_T(x, df)` | The probability of a value at most x for Student's t distribution. | `=1 - CDF_STUDENT_T([x], 5)` |
| `QUANTILE_STUDENT_T(p, df)` | The value below which a fraction p of Student's t distribution lies. | `=QUANTILE_STUDENT_T(0.95, 5)` |
| `PDF_CHISQ(x, df)` | The density at x for the chi-squared distribution. | `=PDF_CHISQ([x], 3)` |
| `CDF_CHISQ(x, df)` | The probability of a value at most x for the chi-squared distribution. | `=1 - CDF_CHISQ([x], 3)` |
| `QUANTILE_CHISQ(p, df)` | The value below which a fraction p of the chi-squared distribution lies. | `=QUANTILE_CHISQ(0.95, 3)` |
| `PDF_POISSON(x, rate)` | The probability of exactly x for the Poisson distribution of counts. | `=PDF_POISSON([x], 4)` |
| `CDF_POISSON(x, rate)` | The probability of a value at most x for the Poisson distribution of counts. | `=1 - CDF_POISSON([x], 4)` |
| `QUANTILE_POISSON(p, rate)` | The value below which a fraction p of the Poisson distribution of counts lies. | `=QUANTILE_POISSON(0.95, 4)` |
| `PDF_BINOMIAL(x, trials, p)` | The probability of exactly x for the binomial distribution: successes in that many trials. | `=PDF_BINOMIAL([x], 10, 0.3)` |
| `CDF_BINOMIAL(x, trials, p)` | The probability of a value at most x for the binomial distribution: successes in that many trials. | `=1 - CDF_BINOMIAL([x], 10, 0.3)` |
| `QUANTILE_BINOMIAL(p, trials, p)` | The value below which a fraction p of the binomial distribution: successes in that many trials lies. | `=QUANTILE_BINOMIAL(0.95, 10, 0.3)` |
| `PDF_NEGBINOMIAL(x, successes, p)` | The probability of exactly x for the negative binomial distribution: failures before that many successes. | `=PDF_NEGBINOMIAL([x], 3, 0.4)` |
| `CDF_NEGBINOMIAL(x, successes, p)` | The probability of a value at most x for the negative binomial distribution: failures before that many successes. | `=1 - CDF_NEGBINOMIAL([x], 3, 0.4)` |
| `QUANTILE_NEGBINOMIAL(p, successes, p)` | The value below which a fraction p of the negative binomial distribution: failures before that many successes lies. | `=QUANTILE_NEGBINOMIAL(0.95, 3, 0.4)` |
| `PDF_GEOMETRIC(x, p)` | The probability of exactly x for the geometric distribution: trials up to the first success. | `=PDF_GEOMETRIC([x], 0.25)` |
| `CDF_GEOMETRIC(x, p)` | The probability of a value at most x for the geometric distribution: trials up to the first success. | `=1 - CDF_GEOMETRIC([x], 0.25)` |
| `QUANTILE_GEOMETRIC(p, p)` | The value below which a fraction p of the geometric distribution: trials up to the first success lies. | `=QUANTILE_GEOMETRIC(0.95, 0.25)` |
| `PDF_BERNOULLI(x, p)` | The probability of exactly x for the Bernoulli distribution: 1 with probability p, else 0. | `=PDF_BERNOULLI([x], 0.1)` |
| `CDF_BERNOULLI(x, p)` | The probability of a value at most x for the Bernoulli distribution: 1 with probability p, else 0. | `=1 - CDF_BERNOULLI([x], 0.1)` |
| `QUANTILE_BERNOULLI(p, p)` | The value below which a fraction p of the Bernoulli distribution: 1 with probability p, else 0 lies. | `=QUANTILE_BERNOULLI(0.95, 0.1)` |

## Random draws (Sample tables only)

| Function | What it gives | Example |
|---|---|---|
| `NORMAL(mean, sd)` | A random draw from the normal distribution, one per row of the Sample table. | `=NORMAL(100, 15)` |
| `LOGNORMAL(meanlog, sdlog)` | A random draw from the lognormal distribution (mean and standard deviation of the logarithm), one per row of the Sample table. | `=LOGNORMAL(0, 0.5)` |
| `UNIFORM(low, high)` | A random draw from the uniform distribution, one per row of the Sample table. | `=UNIFORM(0, 1)` |
| `TRIANGULAR(low, mode, high)` | A random draw from the triangular distribution, one per row of the Sample table. | `=TRIANGULAR(2, 5, 9)` |
| `PERT(low, mode, high)` | A random draw from the PERT (beta) distribution, smoother than the triangular, one per row of the Sample table. | `=PERT(2, 5, 9)` |
| `TRUNCNORMAL(mean, sd, low, high)` | A random draw from the normal distribution cut to [low, high], one per row of the Sample table. | `=TRUNCNORMAL(0, 1, -1, 2)` |
| `BETA(a, b)` | A random draw from the beta distribution on 0 to 1, one per row of the Sample table. | `=BETA(2, 5)` |
| `GAMMA(shape, scale)` | A random draw from the gamma distribution, one per row of the Sample table. | `=GAMMA(2, 1.5)` |
| `EXPONENTIAL(rate)` | A random draw from the exponential distribution (mean 1/rate), one per row of the Sample table. | `=EXPONENTIAL(0.5)` |
| `WEIBULL(shape, scale)` | A random draw from the Weibull distribution, one per row of the Sample table. | `=WEIBULL(1.5, 3)` |
| `STUDENT_T(df)` | A random draw from Student's t distribution, one per row of the Sample table. | `=STUDENT_T(5)` |
| `CHISQ(df)` | A random draw from the chi-squared distribution, one per row of the Sample table. | `=CHISQ(3)` |
| `POISSON(rate)` | A random draw from the Poisson distribution of counts, one per row of the Sample table. | `=POISSON(4)` |
| `BINOMIAL(trials, p)` | A random draw from the binomial distribution: successes in that many trials, one per row of the Sample table. | `=BINOMIAL(10, 0.3)` |
| `NEGBINOMIAL(successes, p)` | A random draw from the negative binomial distribution: failures before that many successes, one per row of the Sample table. | `=NEGBINOMIAL(3, 0.4)` |
| `GEOMETRIC(p)` | A random draw from the geometric distribution: trials up to the first success, one per row of the Sample table. | `=GEOMETRIC(0.25)` |
| `BERNOULLI(p)` | A random draw from the Bernoulli distribution: 1 with probability p, else 0, one per row of the Sample table. | `=BERNOULLI(0.1)` |
| `CHOICE(value, weight, value, weight, …)  ·  CHOICE(values, weights)` | A random value, each with the chance its weight gives (equal chances without weights); the values and weights can be two columns of a table. | `=CHOICE("low", 3, "high", 1)` |
| `RESAMPLE(column)` | A random value from the column, drawn with replacement (an empirical distribution). | `=RESAMPLE(faithful[waiting])` |
