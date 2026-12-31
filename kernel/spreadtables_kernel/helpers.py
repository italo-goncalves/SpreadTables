"""Small helpers used both by the kernel and, copied verbatim, by exported scripts.

Each helper must be self-contained (only pandas/numpy), because script export embeds its
source with inspect.getsource.
"""

import numpy as np
import pandas as pd


def flat_columns(df):
    """Flatten multi-level column labels to text: ('sales', 2024) -> 'sales · 2024'."""
    def text(p):
        return str(int(p)) if isinstance(p, float) and p.is_integer() else str(p)

    def label(c):
        if isinstance(c, tuple):
            parts = [text(p) for p in c if str(p) != ""]
            return " · ".join(parts)
        return text(c)
    out = df.copy()
    out.columns = [label(c) for c in df.columns]
    return out


def summary(df):
    """One row per column: type, counts and the usual statistics."""
    rows = []
    for name in df.columns:
        s = df[name]
        num = pd.api.types.is_numeric_dtype(s.dtype) and not pd.api.types.is_bool_dtype(s.dtype)
        row = {
            "column": str(name),
            "type": str(s.dtype),
            "count": int(s.count()),
            "missing": int(s.isna().sum()),
            "unique": int(s.nunique(dropna=True)),
        }
        if num:
            q = s.quantile([0.25, 0.5, 0.75])
            row.update(mean=s.mean(), std=s.std(), min=s.min(), p25=q.iloc[0], median=q.iloc[1],
                       p75=q.iloc[2], max=s.max())
        else:
            vc = s.value_counts()
            row.update(top=str(vc.index[0]) if len(vc) else None, top_count=int(vc.iloc[0]) if len(vc) else None)
        rows.append(row)
    cols = ["column", "type", "count", "missing", "unique", "mean", "std", "min", "p25", "median",
            "p75", "max", "top", "top_count"]
    out = pd.DataFrame(rows)
    return out.reindex(columns=[c for c in cols if c in out.columns])


def to_bool(s):
    """Convert a column to true/false: numbers are true when not zero; text accepts
    true/false, yes/no, y/n, t/f, 1/0 (and Portuguese sim/não, verdadeiro/falso); anything
    else becomes missing."""
    if pd.api.types.is_bool_dtype(s.dtype):
        return s.astype("boolean")
    if pd.api.types.is_numeric_dtype(s.dtype):
        return (s != 0).astype("boolean").mask(s.isna())
    words = {"true": True, "false": False, "yes": True, "no": False, "y": True, "n": False, "t": True,
             "f": False, "1": True, "0": False, "sim": True, "não": False, "nao": False,
             "verdadeiro": True, "falso": False}
    return s.astype("str").str.strip().str.lower().map(words).astype("boolean").mask(s.isna())


def single_value(s):
    """The value of a column from a table with exactly one row (such as a table of
    parameters), used as a single number in a formula of another table."""
    if len(s) != 1:
        raise ValueError(f"Column “{s.name}” of another table is used as a single value, but that table has "
                         f"{len(s)} rows. Give it exactly one row, or use an aggregate such as FIRST or SUM.")
    return s.iloc[0]


def is_true(x):
    """A condition for one row: missing counts as false."""
    return False if x is None or x is pd.NA or (isinstance(x, float) and x != x) else bool(x)


def tidy(values, index=None):
    """A column from Python values: numbers, true/false, dates or text when they all agree."""
    s = pd.Series(values, index=index, dtype=object)
    present = s[s.notna()]
    if not len(present):
        return s.astype("float64")
    if all(isinstance(v, (bool, np.bool_)) for v in present):
        return s.astype("boolean")
    if all(isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_))
           for v in present):
        whole = all(float(v).is_integer() for v in present) and all(
            isinstance(v, (int, np.integer)) for v in present)
        return s.astype("Int64") if whole and len(present) < len(s) else s.astype("int64" if whole else "float64")
    if all(isinstance(v, str) for v in present):
        return s.astype("str")
    if all(isinstance(v, pd.Timestamp) for v in present):
        return pd.to_datetime(s)
    return s


def scan(n, step, first, groups=None, index=None):
    """A column computed one row at a time (PREV): `step(i, prev)` gives row i from the value
    of the row before (in the same group when `groups` is given); the first row (of each
    group) gets `first(i)` as its row before."""
    out = [None] * n
    last = {}
    prev = None
    for i in range(n):
        if groups is None:
            before = first(i) if i == 0 else prev
        else:
            g = groups[i]
            before = last[g] if g in last else first(i)
        v = step(i, before)
        out[i] = v
        if groups is None:
            prev = v
        else:
            last[groups[i]] = v
    return tidy(out, index)


def cell(df, key_col, key, col):
    """The value of `col` in the row of a calc table whose row name (in `key_col`) is `key`,
    missing when no row has that name. `key` may be a column: one value for each of its rows."""
    names = df[key_col]
    if not isinstance(key, pd.Series) and pd.isna(key):
        return pd.NA
    if isinstance(key, pd.Series):
        return key.map(pd.Series(df[col].to_numpy(), index=names.to_numpy()))
    hit = df.loc[names == key, col]
    return hit.iloc[0] if len(hit) else pd.NA


def unaccent(x):
    """Text without accents (é -> e), other characters kept; a column or one value."""
    import unicodedata

    def one(v):
        if not isinstance(v, str):
            return v
        return "".join(ch for ch in unicodedata.normalize("NFKD", v) if not unicodedata.combining(ch))
    return x.map(one) if isinstance(x, pd.Series) else one(x)


def number(x):
    """Text read as a number, missing where it is not one; a column or one value."""
    if isinstance(x, pd.Series):
        return pd.to_numeric(x.astype("str").str.strip().where(x.notna()), errors="coerce")
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return pd.NA


def re_sub(x, pattern, replacement):
    """Regular-expression replace on a column or one value."""
    import re
    if isinstance(x, pd.Series):
        return x.str.replace(pattern, replacement, regex=True)
    return x if not isinstance(x, str) else re.sub(pattern, replacement, x)


def lump(s, keep, other="Other"):
    """Categories outside the `keep` most frequent (keep >= 1), or under that share of the rows
    (0 < keep < 1), become `other`; missing values stay missing."""
    counts = s.value_counts(dropna=True)
    if keep >= 1:
        kept = counts.index[: int(keep)]
    else:
        kept = counts.index[counts / max(1, s.notna().sum()) >= keep]
    return s.where(s.isna() | s.isin(kept), other)


def lump_min(s, n, other="Other"):
    """Categories with fewer than n rows become `other`; missing values stay missing."""
    counts = s.value_counts(dropna=True)
    return s.where(s.isna() | s.isin(counts.index[counts >= n]), other)


def near_duplicates(df, cols):
    """True for each row that repeats an earlier row in these columns once text is compared
    without case, accents, punctuation or extra spaces."""
    import re
    import unicodedata

    def key(v):
        if not isinstance(v, str):
            return v
        v = "".join(ch for ch in unicodedata.normalize("NFKD", v) if not unicodedata.combining(ch))
        return re.sub(r"[\W_]+", " ", v.lower()).strip()
    folded = pd.DataFrame({c: df[c].map(key) if df[c].dtype == object or pd.api.types.is_string_dtype(df[c])
                           else df[c] for c in cols})
    return folded.duplicated(keep="first")


def breaks_rules(df, rules):
    """True for each row with a value its column's validation rule does not allow. rules:
    {column: {"values": [...], "min": x, "max": y, "required": bool}}."""
    bad = pd.Series(False, index=df.index)
    for col, r in rules.items():
        s = df[col]
        empty = s.isna() | (s.astype("str").str.strip() == "")
        if r.get("required"):
            bad |= empty
        if r.get("values") is not None:
            allowed = {str(v).strip().lower() for v in r["values"]}
            bad |= ~empty & ~s.astype("str").str.strip().str.lower().isin(allowed)
        if r.get("min") is not None or r.get("max") is not None:
            x = pd.to_datetime(s, errors="coerce") if pd.api.types.is_datetime64_any_dtype(s) else \
                pd.to_numeric(s, errors="coerce")
            lo = pd.Timestamp(r["min"]) if r.get("min") is not None and pd.api.types.is_datetime64_any_dtype(s) else r.get("min")
            hi = pd.Timestamp(r["max"]) if r.get("max") is not None and pd.api.types.is_datetime64_any_dtype(s) else r.get("max")
            if lo is not None:
                bad |= (x < lo).fillna(False)
            if hi is not None:
                bad |= (x > hi).fillna(False)
    return bad


def nice_width(s, count):
    """A round bin width (1, 2, 2.5 or 5 times a power of ten) giving about `count` bins."""
    import math
    lo, hi = float(s.min()), float(s.max())
    raw = (hi - lo) / max(1, count) if hi > lo else 1.0
    p = 10 ** math.floor(math.log10(raw))
    return next(m * p for m in (1, 2, 2.5, 5, 10) if m * p >= raw)


PERIODS = {"day": "D", "week": "W", "month": "M", "quarter": "Q", "year": "Y"}


def bin_start(s, width=None, period=None):
    """The start of each value's bin: numbers in ranges of `width` (multiples of it), dates
    by day, week, month, quarter or year."""
    if period:
        return pd.to_datetime(s).dt.to_period(PERIODS[period]).dt.start_time
    return np.floor(s / width) * width


def frozen(family, *p):
    """A scipy.stats distribution from SpreadTables' parameters (see docs/functions.md)."""
    import numpy as np
    from scipy import stats
    if family == "normal":
        return stats.norm(loc=p[0], scale=p[1])
    if family == "lognormal":            # mean and standard deviation of the logarithm
        return stats.lognorm(s=p[1], scale=np.exp(p[0]))
    if family == "uniform":
        return stats.uniform(loc=p[0], scale=np.subtract(p[1], p[0]))
    if family == "triangular":           # low, mode, high
        width = np.subtract(p[2], p[0])
        return stats.triang(c=np.divide(np.subtract(p[1], p[0]), width), loc=p[0], scale=width)
    if family == "pert":                 # low, mode, high
        width = np.subtract(p[2], p[0])
        a = 1 + 4 * np.divide(np.subtract(p[1], p[0]), width)
        b = 1 + 4 * np.divide(np.subtract(p[2], p[1]), width)
        return stats.beta(a, b, loc=p[0], scale=width)
    if family == "truncnormal":          # mean, sd, low, high
        return stats.truncnorm(np.divide(np.subtract(p[2], p[0]), p[1]), np.divide(np.subtract(p[3], p[0]), p[1]),
                               loc=p[0], scale=p[1])
    if family == "beta":
        return stats.beta(p[0], p[1])
    if family == "gamma":                # shape, scale
        return stats.gamma(p[0], scale=p[1])
    if family == "exponential":          # rate
        return stats.expon(scale=np.divide(1.0, p[0]))
    if family == "weibull":              # shape, scale
        return stats.weibull_min(p[0], scale=p[1])
    if family == "student_t":
        return stats.t(p[0])
    if family == "chisq":
        return stats.chi2(p[0])
    if family == "poisson":
        return stats.poisson(p[0])
    if family == "binomial":             # trials, probability
        return stats.binom(p[0], p[1])
    if family == "negbinomial":          # successes wanted, probability: failures before them
        return stats.nbinom(p[0], p[1])
    if family == "geometric":            # trials up to and including the first success
        return stats.geom(p[0])
    if family == "bernoulli":
        return stats.bernoulli(p[0])
    raise ValueError(f"Unknown distribution {family}.")


def _like(x, values):
    """scipy's result shaped like x: a column keeps x's rows, a single value stays one."""
    if isinstance(x, pd.Series):
        return pd.Series(values, index=x.index)
    return values.item() if hasattr(values, "item") and np.ndim(values) == 0 else values


def dist_pdf(family, x, *p):
    """Density (probability, for counts) of x."""
    d = frozen(family, *p)
    v = np.asarray(x, dtype="float64")
    return _like(x, d.pmf(v) if hasattr(d.dist, "pmf") else d.pdf(v))


def dist_cdf(family, x, *p):
    """Probability of a value at most x."""
    return _like(x, frozen(family, *p).cdf(np.asarray(x, dtype="float64")))


def dist_quantile(family, q, *p):
    """The value below which a fraction q of the distribution lies."""
    return _like(q, frozen(family, *p).ppf(np.asarray(q, dtype="float64")))


def draw(rng, family, n, *p):
    """n random draws (a Sample table's column), from the board's seeded generator."""
    return frozen(family, *[np.asarray(x) if isinstance(x, pd.Series) else x for x in p]).rvs(size=n, random_state=rng)


def draw_choice(rng, n, values, weights=None):
    """n draws among values, with weights (normalised) or equally likely."""
    values = np.asarray(values, dtype=object)
    if weights is not None:
        w = np.asarray(weights, dtype="float64")
        weights = w / w.sum()
    return rng.choice(values, size=n, p=weights)


def resample_rows(df, n, rng, by=None, block=None):
    """Rows drawn with replacement (a bootstrap resample): n of them; with `by`, each group
    keeps its size and draws only its own rows; with `block`, runs of `block` consecutive
    rows (a moving-block bootstrap, for ordered data)."""
    if by is not None:
        parts = [g.iloc[rng.integers(0, len(g), size=len(g))] for _, g in df.groupby(by, dropna=False, sort=False)]
        return pd.concat(parts).reset_index(drop=True)
    if block:
        block = max(1, min(int(block), len(df)))
        starts = rng.integers(0, len(df) - block + 1, size=-(-n // block))
        pos = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
        return df.iloc[pos].reset_index(drop=True)
    return df.iloc[rng.integers(0, len(df), size=n)].reset_index(drop=True)


def iman_conover(df, cols, corr, rng):
    """Reorder these columns so their rank correlation is close to `corr`, each keeping its own
    values (Iman and Conover, 1982)."""
    from scipy import stats
    n, k = len(df), len(cols)
    c = np.asarray(corr, dtype="float64")
    scores = stats.norm.ppf(np.arange(1, n + 1) / (n + 1))
    m = np.column_stack([rng.permutation(scores) for _ in range(k)])
    e = np.corrcoef(m, rowvar=False)
    t = m @ np.linalg.inv(np.linalg.cholesky(e)).T @ np.linalg.cholesky(c).T
    out = df.copy()
    for j, col in enumerate(cols):
        ranks = stats.rankdata(t[:, j], method="ordinal").astype(int) - 1
        out[col] = np.sort(df[col].to_numpy())[ranks]
    return out


FIT_FAMILIES = ("normal", "lognormal", "gamma", "weibull", "exponential", "uniform", "triangular", "beta",
                "poisson", "negbinomial", "geometric", "bernoulli")


def fit_one(x, family):
    """Maximum-likelihood parameters of a family for the values x (method of moments for the
    negative binomial), in SpreadTables' parameter order; raises ValueError when the family
    cannot describe these values."""
    from scipy import stats
    x = np.asarray(x, dtype="float64")
    whole = np.all(np.equal(np.mod(x, 1), 0))
    if family == "normal":
        return [float(x.mean()), float(x.std())]
    if family == "lognormal":
        if (x <= 0).any():
            raise ValueError("needs values above 0")
        lx = np.log(x)
        return [float(lx.mean()), float(lx.std())]
    if family in ("gamma", "weibull", "exponential"):
        if (x <= 0).any():
            raise ValueError("needs values above 0")
        if family == "exponential":
            return [float(1 / x.mean())]
        dist = stats.gamma if family == "gamma" else stats.weibull_min
        shape, _loc, scale = dist.fit(x, floc=0)
        return [float(shape), float(scale)]
    if family == "uniform":
        return [float(x.min()), float(x.max())]
    if family == "triangular":
        c, loc, scale = stats.triang.fit(x)
        return [float(loc), float(loc + c * scale), float(loc + scale)]
    if family == "beta":
        if (x <= 0).any() or (x >= 1).any():
            raise ValueError("needs values between 0 and 1")
        a, b, _loc, _scale = stats.beta.fit(x, floc=0, fscale=1)
        return [float(a), float(b)]
    if not whole or (x < 0).any():
        raise ValueError("needs whole numbers from 0")
    if family == "poisson":
        return [float(x.mean())]
    if family == "geometric":
        if (x < 1).any():
            raise ValueError("needs whole numbers from 1")
        return [float(1 / x.mean())]
    if family == "bernoulli":
        if not np.isin(x, (0, 1)).all():
            raise ValueError("needs 0 and 1 only")
        return [float(x.mean())]
    if family == "negbinomial":
        m, v = x.mean(), x.var()
        if v <= m:
            raise ValueError("needs a variance above the mean")
        return [float(m * m / (v - m)), float(m / v)]
    raise ValueError(f"cannot fit {family}")


def fit_table(df, cols, families, by=None):
    """One row per column, family (and group): fitted parameters, log-likelihood, AIC, a
    Kolmogorov-Smirnov test (continuous families) and the Sample-table draw that matches;
    sorted by column and AIC, the best family of each marked."""
    from scipy import stats
    names = {"normal": ("mean", "sd"), "lognormal": ("meanlog", "sdlog"), "gamma": ("shape", "scale"),
             "weibull": ("shape", "scale"), "exponential": ("rate",), "uniform": ("low", "high"),
             "triangular": ("low", "mode", "high"), "beta": ("a", "b"), "poisson": ("rate",),
             "negbinomial": ("successes", "p"), "geometric": ("p",), "bernoulli": ("p",)}
    discrete = {"poisson", "negbinomial", "geometric", "bernoulli"}
    groups = [(None, df)] if by is None else list(df.groupby(by, dropna=False, sort=True))
    rows = []
    for g, sub in groups:
        for col in cols:
            x = pd.to_numeric(sub[col], errors="coerce").dropna().to_numpy(dtype="float64")
            for fam in families:
                row = {"column": col, **({by: g} if by is not None else {}), "family": fam, "n": len(x)}
                try:
                    if len(x) < 3:
                        raise ValueError("needs at least 3 values")
                    p = fit_one(x, fam)
                    d = frozen(fam, *p)
                    ll = float(np.sum(d.logpmf(x) if fam in discrete else d.logpdf(x)))
                    if not np.isfinite(ll):
                        raise ValueError("does not cover every value")
                    row.update(dict(zip(names[fam], p)))
                    row["loglik"] = ll
                    row["aic"] = 2 * len(p) - 2 * ll
                    row["ks_p"] = float(stats.kstest(x, d.cdf).pvalue) if fam not in discrete else np.nan
                    row["draw"] = fam.upper() + "(" + ", ".join(f"{v:.4g}" for v in p) + ")"
                    row["note"] = None
                except (ValueError, FloatingPointError, RuntimeError) as e:
                    row.update(loglik=np.nan, aic=np.nan, ks_p=np.nan, draw=None, note=str(e))
                rows.append(row)
    out = pd.DataFrame(rows)
    keys = ["column"] + ([by] if by is not None else [])
    out = out.sort_values(keys + ["aic"], na_position="last", kind="stable").reset_index(drop=True)
    out.insert(len(keys) + 1, "best", out.groupby(keys, dropna=False)["aic"].transform("min").eq(out["aic"]))
    params = [n for f in families for n in names[f]]
    lead = keys + ["family", "best", "n"]
    tail = ["loglik", "aic", "ks_p", "draw", "note"]
    return out[lead + list(dict.fromkeys(params)) + tail]


def mcd(x, share, flag):
    """Centre, covariance and squared distances of the rows of x (n, p) that up to `share`
    outlying rows cannot steer: the minimum covariance determinant (FastMCD, Rousseeuw and Van
    Driessen, 1999), then reweighted without the rows beyond the `flag` quantile."""
    from scipy import stats
    from scipy.linalg import solve_triangular
    n, p = x.shape
    rng = np.random.default_rng(0)

    def fit(rows):
        # the tiny ridge keeps the first, very small subsets invertible
        return rows.mean(axis=0), np.cov(rows, rowvar=False).reshape(p, p) + 1e-10 * np.eye(p)

    def dist(rows, centre, cov):
        z = solve_triangular(np.linalg.cholesky(cov), (rows - centre).T, lower=True)
        return np.einsum("ij,ij->j", z, z)

    def closer(rows, centre, cov, steps):
        """Refit to the h closest rows until the determinant stops falling."""
        h = min(len(rows), max(int(np.ceil((1 - share) * len(rows))), (len(rows) + p + 1) // 2))
        last = np.inf
        for _ in range(steps):
            near = np.argpartition(dist(rows, centre, cov), h - 1)[:h]
            centre, cov = fit(rows[near])
            det = np.linalg.slogdet(cov)[1]
            if det > last - 1e-6:
                break
            last = det
        return last, centre, cov, h

    some = x if n <= 2000 else x[rng.choice(n, 2000, replace=False)]   # many starts, on few rows
    starts = [closer(some, *fit(some[rng.choice(len(some), p + 1, replace=False)]), 2) for _ in range(200)]
    starts.sort(key=lambda s: s[0])
    _, centre, cov, h = min((closer(x, s[1], s[2], 100) for s in starts[:3]), key=lambda s: s[0])
    if np.linalg.eigvalsh(cov)[0] < 1e-8:
        raise ValueError("Most rows are identical or exactly proportional in these columns, so outlying rows "
                         "cannot be told apart. Lower the share of outlying rows, or leave a column out.")
    def widen(cov, q):
        # the covariance of a normal sample trimmed to its closest share q is too small
        return cov if q >= 1 else cov * q / stats.chi2.cdf(stats.chi2.ppf(q, p), p + 2)

    cov = widen(cov, h / n)
    keep = dist(x, centre, cov) <= stats.chi2.ppf(flag, p)
    if keep.sum() > p + 1:
        centre, cov = fit(x[keep])
        cov = widen(cov, flag)
    return centre, cov, dist(x, centre, cov)


def low_rank_sparse(m, strength, iterations):
    """Split m (n, p) into a low-rank part and a sparse part of bad cells: principal component
    pursuit by the inexact augmented Lagrangian method (Candès et al., 2011; Lin et al., 2010).
    `strength` multiplies the usual penalty 1/sqrt(max(n, p)): lower finds more bad cells.
    Returns (low rank, sparse, whether it converged)."""
    lam = strength / np.sqrt(max(m.shape))
    top, size = np.linalg.norm(m, 2), np.linalg.norm(m)
    y = m / max(top, np.abs(m).max() / lam)
    mu, most = 1.25 / top, 1.25e7 / top
    s = np.zeros_like(m)
    for _ in range(iterations):
        # shrink the singular values, from the small (p, p) side: tables are much longer than wide
        a = m - s + y / mu
        val, vec = np.linalg.eigh(a.T @ a)
        sv = np.sqrt(np.maximum(val, 0))
        low = a @ ((vec * (np.maximum(sv - 1 / mu, 0) / np.maximum(sv, 1e-300))) @ vec.T)
        rest = m - low + y / mu
        s = np.sign(rest) * np.maximum(np.abs(rest) - lam / mu, 0)
        gap = m - low - s
        if np.linalg.norm(gap) <= 1e-7 * size:
            return low, s, True
        y = y + mu * gap
        mu = min(mu * 1.5, most)
    return low, s, False


def pca_table(df, cols, components=3, method="classical", standardize=True, outlier_pct=25.0, flag_pct=97.5,
              strength=1.0, iterations=500):
    """df with its principal components PC1, PC2, … as new columns (empty where a chosen column
    is). method: "classical"; "rows", which outlying rows cannot steer (adds their distance and
    whether they are outliers); "cells", which single bad cells cannot steer (adds how many each
    row has). attrs["pca"] holds the loadings (scaled by each component's standard deviation)
    and the share of variance explained."""
    x = df[cols].apply(pd.to_numeric, errors="coerce").astype("float64").replace([np.inf, -np.inf], np.nan)
    full = x.notna().all(axis=1).to_numpy()
    x = x.to_numpy()[full]
    n, p = x.shape
    if p < 2:
        raise ValueError("Choose at least two number columns.")
    if n <= p + 1:
        raise ValueError(f"PCA of {p} columns needs more than {p + 1} rows without missing values; there are {n}.")
    flat = [c for c, r in zip(cols, np.ptp(x, axis=0)) if r == 0]
    if flat:
        raise ValueError(f"“{flat[0]}” has the same value in every row; leave it out.")
    centre, note, extra = x.mean(axis=0), None, {}
    if method == "classical":
        cov = np.cov(x, rowvar=False)
    else:
        mid = np.median(x, axis=0)
        unit = 1.4826 * np.median(np.abs(x - mid), axis=0)
        unit = np.where(unit > 0, unit, x.std(axis=0))
    if method == "rows":
        z = (x - mid) / unit
        # columns that add up (percentages) leave directions without spread: work without them
        _, sv, vt = np.linalg.svd(z - z.mean(axis=0), full_matrices=False)
        vt = vt[sv > 1e-9 * sv[0]]
        c, cov, d2 = mcd(z @ vt.T, outlier_pct / 100, flag_pct / 100)
        from scipy import stats
        centre, cov = mid + unit * (c @ vt), (vt.T @ cov @ vt) * np.outer(unit, unit)
        extra = {"distance": np.sqrt(d2), "outlier": d2 > stats.chi2.ppf(flag_pct / 100, len(vt))}
        note = f"{int(extra['outlier'].sum()):,} outlying rows"
    elif method == "cells":
        scale = unit if standardize else np.ones(p)
        low, bad, done = low_rank_sparse((x - mid) / scale, strength, int(iterations))
        x = mid + low * scale
        centre, cov = x.mean(axis=0), np.cov(x, rowvar=False)
        # the sparse part also takes up small noise: a bad cell is off by 3 robust deviations
        off = np.abs(bad * scale) > 3 * unit
        extra = {"bad cells": off.sum(axis=1)}
        moved = float((np.abs(bad) > 1e-6).mean())
        note = f"{int(off.sum()):,} bad cells · {moved:.0%} of the values adjusted"
        if moved > 0.5:
            note += " (raise the penalty to adjust fewer)"
        if not done:
            note += " · not converged, allow more iterations"
    elif method != "classical":
        raise ValueError(f"Unknown PCA method {method}.")
    sd = np.sqrt(np.diag(cov)) if standardize else np.ones(p)
    if method == "cells" and standardize:
        sd = unit   # already in robust units
    if (sd <= 0).any():
        raise ValueError(f"“{cols[int(np.argmin(sd))]}” has no spread left once outliers are set aside; leave it out.")
    val, vec = np.linalg.eigh(cov / np.outer(sd, sd))
    val, vec = np.maximum(val[::-1], 0), vec[:, ::-1]
    vec = vec * np.where(vec[np.abs(vec).argmax(axis=0), np.arange(p)] < 0, -1, 1)   # the largest loading is positive
    k = max(2, min(int(components), p))
    out = df.copy()
    scores = ((x - centre) / sd) @ vec[:, :k]

    def add(name, v):
        while name in out.columns:
            name += "_"
        s = pd.Series(v, index=df.index[full])
        out[name] = s.astype("boolean").reindex(df.index) if s.dtype == bool else s.reindex(df.index)
        return name
    pcs = [add(f"PC{j + 1}", scores[:, j]) for j in range(k)]
    made = {name: add(name, v) for name, v in extra.items()}
    out.attrs["pca"] = {"pcs": pcs, "columns": list(cols), "loadings": (vec[:, :k] * np.sqrt(val[:k])).tolist(),
                        "explained": (val[:k] / val.sum()).tolist(), "missing": int((~full).sum()), "note": note,
                        "outlier": made.get("outlier")}
    return out


HELPERS = {"flat_columns": flat_columns, "summary": summary, "to_bool": to_bool, "single_value": single_value,
           "is_true": is_true, "tidy": tidy, "scan": scan, "cell": cell, "unaccent": unaccent, "re_sub": re_sub, "number": number,
           "lump": lump, "lump_min": lump_min, "near_duplicates": near_duplicates, "breaks_rules": breaks_rules,
           "nice_width": nice_width, "bin_start": bin_start, "frozen": frozen, "_like": _like, "dist_pdf": dist_pdf,
           "dist_cdf": dist_cdf, "dist_quantile": dist_quantile, "draw": draw, "draw_choice": draw_choice,
           "resample_rows": resample_rows, "iman_conover": iman_conover, "fit_one": fit_one, "fit_table": fit_table,
           "mcd": mcd, "low_rank_sparse": low_rank_sparse, "pca_table": pca_table}

# helpers that call other helpers: the exported script copies those too
NEEDS = {"scan": {"tidy"}, "dist_pdf": {"frozen", "_like"}, "dist_cdf": {"frozen", "_like"},
         "dist_quantile": {"frozen", "_like"}, "draw": {"frozen"}, "fit_table": {"fit_one", "frozen"},
         "pca_table": {"mcd", "low_rank_sparse"}}

_ = np  # keep numpy imported for helpers that may need it
