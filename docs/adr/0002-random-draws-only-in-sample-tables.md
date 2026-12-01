# Random draws only in Sample tables

Monte Carlo and bootstrap need random numbers in formulas. If draw functions such as
`NORMAL(…)` worked in any formula column, an ordinary table's values would depend on a
hidden seed and change whenever anything redrew. So draws exist only in Sample tables: a
derived card with its own seed, whose columns are draws (or whose rows are a resample of
another table). Every other table, formula and calc value stays deterministic.
Distribution functions that are not random (densities, cumulative probabilities,
quantiles) work in any formula.

## Considered options

- **Draw functions in any formula, with one board-wide seed.** Rejected: any edit or
  redraw would change unrelated tables, and a seed shared by unrelated cards makes
  results depend on the order cards are computed in.
