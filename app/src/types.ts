export type ColKind = "int" | "float" | "bool" | "date" | "text" | "other";

export interface ColumnMeta {
  id: string;
  name: string;
  kind: ColKind;
  formula: string | null;
  formula_error: string | null;
  width: number | null;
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
}

export interface ViewState {
  sort: [string, boolean][];
  filters: Record<string, FilterSpec>;
  formats: FormatRule[];
  widths: Record<string, number>;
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
  frozen: boolean;
  nrows: number;
  nview: number;
  columns: ColumnMeta[];
  view: ViewState;
  edits: number;
  import_changes: string[];
  uses: Record<string, string[]>;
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

export type CardMeta = TableMeta | PlotMeta | CalcMeta;

export interface EdgeMeta {
  from: string;
  to: string;
  label: string;
  kind: "recipe" | "plot" | "formula";
}

export interface BoardMeta {
  cards: CardMeta[];
  edges: EdgeMeta[];
  can_undo: boolean;
  can_redo: boolean;
  undo_label: string | null;
  redo_label: string | null;
  path: string | null;
  modified: boolean;
  epoch?: string;
}

export interface Hello {
  version: string;
  keywords: string[];
  functions: Record<string, { category: string; min: number; max: number; kw: string[] }>;
  aggs: string[];
  marks: string[];
  cwd: string;
  home: string;
}
