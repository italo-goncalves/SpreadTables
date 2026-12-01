// Mirror of kernel/spreadtables_kernel/formula.py lex(). Both are tested against
// kernel/tests/fixtures/formula_tokens.json so they cannot drift apart.

export type TokenKind =
  | "column" | "board" | "func" | "keyword" | "argname" | "number" | "string" | "op" | "punct" | "error" | "space";

export interface Token {
  kind: TokenKind;
  text: string;
  start: number;
  end: number;
  value?: string | number;
  error?: string;
}

export const KEYWORDS = new Set(["and", "or", "not", "in", "true", "false", "na"]);
const ARG_NAMES = new Set(["by"]);
const OPS = ["<=", ">=", "<>", "??", "+", "-", "*", "/", "^", "%", "=", "<", ">", "&"];
const NUM_RE = /(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?/y;
const IDENT_RE = /[\p{L}_][\p{L}\p{N}_\p{M}]*/uy;
const SPACE_RE = /\s/;

export function lex(src: string, keepSpace = false): Token[] {
  const toks: Token[] = [];
  let i = 0;
  const n = src.length;
  if (src.startsWith("=")) {
    toks.push({ kind: "punct", text: "=", start: 0, end: 1 });
    i = 1;
  }
  while (i < n) {
    const ch = src[i];
    if (SPACE_RE.test(ch)) {
      let j = i;
      while (j < n && SPACE_RE.test(src[j])) j++;
      if (keepSpace) toks.push({ kind: "space", text: src.slice(i, j), start: i, end: j });
      i = j;
      continue;
    }
    if (ch === "[" || ch === "{" || ch === '"') {
      const close = ch === "[" ? "]" : ch === "{" ? "}" : '"';
      let j = i + 1;
      let buf = "";
      let ok = false;
      while (j < n) {
        if (src[j] === close) {
          if (src[j + 1] === close) {
            buf += close;
            j += 2;
            continue;
          }
          ok = true;
          j++;
          break;
        }
        buf += src[j];
        j++;
      }
      const kind: TokenKind = ch === "[" ? "column" : ch === "{" ? "board" : "string";
      const t: Token = { kind, text: src.slice(i, j), start: i, end: j, value: buf };
      if (!ok) t.error = ch === '"' ? "Missing closing quote." : `Missing closing “${close}”.`;
      toks.push(t);
      i = j;
      continue;
    }
    if (/[0-9.]/.test(ch)) {
      NUM_RE.lastIndex = i;
      const m = NUM_RE.exec(src);
      if (m) {
        toks.push({ kind: "number", text: m[0], start: i, end: i + m[0].length, value: Number(m[0]) });
        i += m[0].length;
        continue;
      }
    }
    IDENT_RE.lastIndex = i;
    const m = IDENT_RE.exec(src);
    if (m) {
      const word = m[0];
      const j = i + word.length;
      let k = j;
      while (k < n && SPACE_RE.test(src[k])) k++;
      const nxt = src[k] ?? "";
      if (KEYWORDS.has(word)) toks.push({ kind: "keyword", text: word, start: i, end: j, value: word });
      else if (KEYWORDS.has(word.toLowerCase()))
        toks.push({ kind: "keyword", text: word, start: i, end: j, value: word.toLowerCase(), error: `Keywords are lowercase: write “${word.toLowerCase()}”.` });
      else if (nxt === "(") toks.push({ kind: "func", text: word, start: i, end: j, value: word.toUpperCase() });
      else if (ARG_NAMES.has(word) && nxt === "=" && !["=<", "=>"].includes(src.slice(k, k + 2)))
        toks.push({ kind: "argname", text: word, start: i, end: j, value: word });
      else toks.push({ kind: "board", text: word, start: i, end: j, value: word });
      i = j;
      continue;
    }
    const op = OPS.find((o) => src.startsWith(o, i));
    if (op) {
      toks.push({ kind: "op", text: op, start: i, end: i + op.length, value: op });
      i += op.length;
      continue;
    }
    if ("(),@".includes(ch)) toks.push({ kind: "punct", text: ch, start: i, end: i + 1, value: ch });
    else {
      // keep surrogate pairs together
      const cp = src.codePointAt(i)!;
      const len = cp > 0xffff ? 2 : 1;
      toks.push({ kind: "error", text: src.slice(i, i + len), start: i, end: i + len, error: `Unexpected character “${src.slice(i, i + len)}”.` });
      i += len;
      continue;
    }
    i++;
  }
  return toks;
}

export function quoteColumn(name: string) {
  return "[" + name.replaceAll("]", "]]") + "]";
}

const BARE = /^[\p{L}_][\p{L}\p{N}_\p{M}]*$/u;
export function quoteBoard(name: string, functions: Set<string> = new Set()) {
  if (BARE.test(name) && !KEYWORDS.has(name) && !functions.has(name.toUpperCase())) return name;
  return "{" + name.replaceAll("}", "}}") + "}";
}
