export type ColKind = "int" | "float" | "bool" | "date" | "text" | "other";

export interface ColumnMeta {
  id: string;
  name: string;
  kind: ColKind;
  formula: string | null;
  formula_error: string | null;
  width: number | null;
  rule?: ValidationRule | null;
}

export interface FormatRule {
  id: string;
  kind: "scale" | "bars" | "threshold" | "topn" | "duplicates" | "formula";
  col: string | null;
  color?: string;
  colors?: string[];
  op?: string;
  value?: unknown;
  value2?: unknown;
  n?: number;
  bottom?: boolean;
  unique?: boolean;
  text?: string;
}

export interface FilterSpec {
  kind: "values" | "range" | "text" | "null" | "notnull";
  values?: unknown[];
  min?: number | null;
  max?: number | null;
  q?: string;
  regex?: boolean;
  exclude?: boolean; // values: keep every value except these
}

export interface ViewState {
  sort: [string, boolean][];
  filters: Record<string, FilterSpec>;
  rows?: { text: string; error: string | null }; // the row filter
  formats: FormatRule[];
  widths: Record<string, number>;
  numfmt?: Record<string, NumberFormat>; // number formats by column
  linked?: { plot: string; name: string; cols: string[] }; // filters set by selecting in a plot
}

/** How a column's numbers are shown (a view setting). */
export interface NumberFormat {
  decimals?: number;
  percent?: boolean;
  thousands?: boolean;
  sci?: boolean;
  unit?: string;
}

/** What a typed-in column may hold. */
export interface ValidationRule {
  values?: unknown[];
  min?: unknown;
  max?: unknown;
  required?: boolean;
}

interface CardBase {
  id: string;
  name: string;
  x: number;
  y: number;
  w: number;
  h: number;
  version: number;
  error: string | null;
  dirty: boolean;
  epoch: string;
}

export interface TableMeta extends CardBase {
  kind: "table";
  origin: { type: "source" | "derived"; file?: string | null; recipe?: Recipe; options?: Record<string, unknown> };
  derived: boolean;
  blank: boolean; // made by hand and still empty: a file dropped on it fills it
  frozen: boolean;
  nrows: number;
  nview: number;
  columns: ColumnMeta[];
  view: ViewState;
  edits: number;
  import_changes: string[];
  uses: Record<string, string[]>;
  calc?: CalcTableInfo; // a calc table
  clean?: CleanStep[]; // a Cleaned table's steps, with what each changed
  sample?: SampleInfo; // a Sample table
  simulation?: SimulationInfo; // a Simulation
}

export type SimInput =
  | { kind: "cell"; card: string; col: string; row?: number | null; from: string }
  | { kind: "resample"; card: string; from?: string | null; seed?: number; by?: string | null; block?: number | null; mode?: string };

export interface SimulationInfo {
  set: SimInput[];
  record: { card: string; value: string; name: string }[];
  outputs: string[];
  solver: string | null;
  last: { runs: number; of: number; partial: boolean; seconds: number; when: string } | null;
  stale: boolean;
}

export interface SampleInfo {
  n: number;
  seed: number;
  resample: { mode: "plain" | "strata" | "block"; by?: string; block?: number } | null;
  corr: { cols: string[]; matrix: number[][] } | null;
  columns: { name: string; text: string; error: string | null }[];
}

export interface CleanStep {
  kind: "column" | "rows";
  name?: string;
  text?: string;
  replace?: boolean;
  what?: "near_duplicates" | "invalid";
  cols?: string[];
  keep?: "good" | "bad";
  enabled: boolean;
  changed: number | null;
  removed: number | null;
  error: string | null;
}

/** A calc table's own cells (SPEC 8.3). Rows are row labels, like the grid's row.label. */
export interface CalcTableInfo {
  rownames: string; // the column holding the row names
  cells: { row: number; col: string; text: string | null; value: unknown; error: string | null; rowname: unknown }[];
  errors: { row: number; col: string; error: string; rowname: unknown }[]; // cells filled by a column formula
  suggest: { col: string; text: string; count: number }[];
  max_cells: number;
}

export interface Recipe {
  op: string;
  inputs: string[];
  [k: string]: unknown;
}

export interface PlotSpec {
  mark: string;
  x: string | null;
  y: string[];
  color: string | null;
  size: string | null;
  agg: string;
  bins: number;
  points?: string[]; // line plots: y columns drawn as points only
  xlog?: boolean; // logarithmic axes, where the axis is a number
  ylog?: boolean;
  facet_col?: string | null; // one panel per value: side by side, one below the other…
  facet_row?: string | null;
  facet_wrap?: string | null; // …or in rows that wrap (alone)
  vars?: string[]; // pairs plot: its columns (none: the first four number columns)
  logs?: string[]; // pairs plot: columns on a logarithmic axis
  arrows?: boolean; // PCA plot: the loadings (shown unless false)
}

export interface PlotMeta extends CardBase {
  kind: "plot";
  input: string | null;
  spec: PlotSpec;
}

export interface CalcValue {
  id: string;
  name: string;
  text: string;
  value: unknown;
  error: string | null;
}

export interface CalcMeta extends CardBase {
  kind: "calc";
  values: CalcValue[];
}

/** A calc value shown as a large number. */
export interface TileMeta extends CardBase {
  kind: "tile";
  calc: string | null;
  value: string | null;
  fmt: NumberFormat;
}

/** Notes on the board, in Markdown. */
export interface TextMeta extends CardBase {
  kind: "text";
  text: string;
}

export type CardMeta = TableMeta | PlotMeta | CalcMeta | TileMeta | TextMeta;

export interface EdgeMeta {
  from: string;
  to: string;
  label: string;
  kind: "recipe" | "plot" | "formula";
}

export type ParamKind = "number" | "text" | "bool" | "date" | "any";

export interface FuncParam {
  id?: string;
  name: string;
  kind: ParamKind;
}

export interface FuncMeta {
  id: string;
  name: string;
  params: FuncParam[];
  text: string;
  doc: string; // one-line description
  notes: string; // long description, Markdown
  users: string[];
}

export interface SolverVar {
  card: string;
  col: string;
  lo: number | null;
  hi: number | null;
}

export interface SolverConstraint {
  card: string;
  value: string;
  op: "<=" | ">=" | "=";
  rhs: number | null;
}

export interface SolverResult {
  status: "ok" | "warning" | "stopped";
  message: string;
  before: number | null;
  after: number | null;
  evaluations: number;
  seconds: number;
  changed?: { card: string; name: string; columns: Record<string, number[]> }[];
  objective?: string;
}

export interface SolverSetup {
  id?: string;
  name: string;
  objective: { card: string; value: string };
  goal: "min" | "max" | "target";
  target: number | null;
  variables: SolverVar[];
  constraints: SolverConstraint[];
  method: "auto" | "lbfgsb" | "neldermead" | "powell" | "slsqp" | "evolution";
  max_seconds: number;
  last?: SolverResult | null;
}

export interface TabMeta {
  id: string;
  name: string;
  path: string | null;
  modified: boolean;
}

export interface BoardMeta {
  board_id?: string;
  tabs?: TabMeta[];
  cards: CardMeta[];
  edges: EdgeMeta[];
  functions?: FuncMeta[];
  solvers?: SolverSetup[];
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string | null;
  redo_label: string | null;
  path: string | null;
  modified: boolean;
  epoch?: string;
}

/** A copy of an unsaved board that an earlier run left. */
export interface RecoveredBoard {
  name: string;
  path: string | null;
  /** The board's own file was saved after this copy was made. */
  newer: boolean;
  cards: number | null; // null: the copy cannot be read
  time: number | null; // ms
}

export interface Hello {
  version: string;
  keywords: string[];
  functions: Record<string, { category: string; min: number; max: number; kw: string[]; syntax?: string; description?: string; example?: string }>;
  categories?: Record<string, string>; // category -> heading, in help order
  aggs: string[];
  marks: string[];
  cwd: string;
  home: string;
}
