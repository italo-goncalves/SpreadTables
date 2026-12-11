# Simulations export as a function and a loop

A Simulation runs part of the board once per row of its Driver table, changing inputs
(parameter cells, or a table swapped for a resample) and recording calc values. The
exported script is otherwise a flat sequence of steps, which cannot run part of itself
again. So the exporter wraps the steps between a Simulation's inputs and its outputs into
a Python function, `def model(...): ...; return ...`, and the Simulation becomes a loop
over the Driver table calling it. With the same seeds the script reproduces the board's
results exactly.

## Considered options

- **Export only the Simulation's results as data.** Rejected: the script would no longer
  show how the numbers were made, against the goal of being honest about pandas.
- **Repeat the model's code inline for each run.** Rejected: unreadable and unbounded.
