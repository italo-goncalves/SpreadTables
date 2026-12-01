import { useEffect, useMemo, useRef, useState } from "react";
import { kernel } from "../kernel/client";
import { useStore } from "../store";
import type { FuncParam } from "../types";
import { Described, FnDoc, fnDoc, FnTip, openFunctionHelp } from "./FunctionHelp";
import { lex, quoteBoard, quoteColumn, Token } from "./lexer";

interface Props {
  value: string;
  onChange: (v: string) => void;
  onSubmit?: () => void;
  onCancel?: () => void;
  card?: string | null; // table whose columns are in scope (null: calc value)
  col?: string; // formula column being edited (its own and later columns are out of scope)
  autoFocus?: boolean;
  placeholder?: string;
  compact?: boolean;
  onCheck?: (ok: boolean) => void;
  /** Body of a board function: its variables are the [columns] in scope. */
  fn?: { params: FuncParam[]; id?: string | null; name: string };
  /** Clicking outside the box submits, as Enter does (an editor opened in place). */
  submitOnBlur?: boolean;
  /** No live check by the kernel (formulas checked where they run, such as Sample table columns). */
  noCheck?: boolean;
}

interface Suggestion {
  insert: string;
  label: string;
  what: string;
}

function highlight(text: string, errSpan?: [number, number] | null) {
  const toks = lex(text, true);
  const out: JSX.Element[] = [];
  let pos = 0;
  toks.forEach((t: Token, i) => {
    if (t.start > pos) out.push(<span key={"g" + i}>{text.slice(pos, t.start)}</span>);
    const inErr = errSpan && t.start < errSpan[1] && t.end > errSpan[0] && t.kind !== "space";
    const cls = `tk-${t.kind}${t.error ? " tk-error" : ""}${inErr ? " tk-errspan" : ""}`;
    out.push(
      <span key={i} className={t.kind === "space" ? undefined : cls} title={t.error}>
        {t.text}
      </span>,
    );
    pos = t.end;
  });
  if (pos < text.length) out.push(<span key="tail">{text.slice(pos)}</span>);
  out.push(<span key="nl">{"​"}</span>);
  return out;
}

/** The function whose parentheses hold position `pos` (the innermost), or the name the caret is on. */
function callAt(text: string, pos: number): string | null {
  const toks = lex(text);
  const stack: (string | null)[] = [];
  let last: string | null = null;
  for (const t of toks) {
    if (t.start >= pos) break;
    if (t.kind === "func") {
      last = String(t.value ?? t.text).toUpperCase();
      if (t.end >= pos) return last;
    } else if (t.text === "(") {
      stack.push(last);
      last = null;
    } else if (t.text === ")") stack.pop();
    else last = null;
  }
  for (let i = stack.length - 1; i >= 0; i--) if (stack[i]) return stack[i];
  return null;
}

export function FormulaInput({ value, onChange, onSubmit, onCancel, card, col, autoFocus, placeholder, compact, onCheck, fn, submitOnBlur, noCheck }: Props) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const pre = useRef<HTMLPreElement>(null);
  const [tip, setTip] = useState<{ doc: FnDoc; x: number; y: number } | null>(null);
  const [check, setCheck] = useState<{ ok: boolean; code?: string; error?: { message: string; start: number; end: number } } | null>(null);
  const [caret, setCaret] = useState(0);
  const [sugIdx, setSugIdx] = useState(0);
  const [focused, setFocused] = useState(false);
  const board = useStore((s) => s.board);
  const hello = useStore((s) => s.hello);

  // debounced kernel check
  useEffect(() => {
    if (!value.trim() || noCheck) {
      setCheck(null);
      onCheck?.(false);
      return;
    }
    const t = setTimeout(() => {
      kernel
        .call(
          "check_formula",
          fn
            ? { text: value, params: fn.params.filter((p) => p.name.trim()), function: fn.id ?? null, name: fn.name || "F" }
            : { text: value, card: card ?? null, col: col ?? null },
        )
        .then((r) => {
          setCheck(r);
          onCheck?.(!!r.ok);
        })
        .catch(() => {});
    }, 160);
    return () => clearTimeout(t);
  }, [value, card, col, board, fn ? JSON.stringify(fn) : ""]);

  useEffect(() => {
    if (autoFocus) ta.current?.focus();
  }, [autoFocus]);

  const boardFns = useMemo(() => board.functions ?? [], [board]);
  const fnSet = useMemo(() => new Set([...Object.keys(hello?.functions ?? {}), ...boardFns.map((f) => f.name)]), [hello, boardFns]);

  // suggestions for the token under the caret
  const suggestions: { list: Suggestion[]; from: number; to: number } = useMemo(() => {
    if (!focused) return { list: [], from: 0, to: 0 };
    const toks = lex(value);
    const t = toks.find((x) => x.start < caret && x.end >= caret);
    if (!t) return { list: [], from: 0, to: 0 };
    const meta = board.cards;
    const prefix = value.slice(t.start, caret);
    const list: Suggestion[] = [];
    if (t.kind === "column" && !(t.error === undefined && caret === t.end)) {
      const q = prefix.slice(1).toLowerCase();
      // table column of another table?  prev token is a board name glued to this one
      const prev = toks[toks.indexOf(t) - 1];
      let cols: { name: string; kind: string }[] = [];
      if (fn) {
        cols = fn.params.filter((p) => p.name.trim()).map((p) => ({ name: p.name, kind: p.kind }));
      } else if (prev && prev.kind === "board" && prev.end === t.start) {
        const tc = meta.find((c) => c.kind === "table" && c.name === String(prev.value));
        if (tc && tc.kind === "table") cols = tc.columns;
      } else if (card) {
        const tc = meta.find((c) => c.id === card);
        if (tc && tc.kind === "table") {
          const idx = col ? tc.columns.findIndex((c) => c.id === col) : -1;
          // every column but the formula's own (a calc table's cells may use their own column too)
          cols = idx >= 0 && !tc.calc ? tc.columns.filter((c) => c.id !== col) : tc.columns;
        }
      }
      for (const c of cols)
        if (c.name.toLowerCase().includes(q)) list.push({ insert: quoteColumn(c.name), label: c.name, what: c.kind });
      return { list: list.slice(0, 40), from: t.start, to: t.error ? t.end : t.end };
    }
    if ((t.kind === "board" || t.kind === "func") && caret === t.end) {
      const q = prefix.replace(/^\{/, "").toLowerCase();
      for (const c of fn ? [] : meta) {
        if (c.kind === "table" && c.name.toLowerCase().startsWith(q))
          list.push({ insert: quoteBoard(c.name, fnSet) + "[", label: c.name, what: "table" });
        if (c.kind === "calc")
          for (const v of c.values)
            if (v.name.toLowerCase().startsWith(q)) list.push({ insert: quoteBoard(v.name, fnSet), label: v.name, what: "value" });
      }
      if (!prefix.startsWith("{"))
        for (const f of boardFns)
          if (f.name.toLowerCase().startsWith(q) && f.id !== fn?.id)
            list.push({ insert: f.name + "(", label: `${f.name}(${f.params.map((p) => p.name).join(", ")})`, what: "board function" });
      if (!prefix.startsWith("{"))
        for (const f of Object.keys(hello?.functions ?? {}))
          if (f.toLowerCase().startsWith(q)) list.push({ insert: f + "(", label: f, what: hello!.functions[f].category });
      for (const k of hello?.keywords ?? []) if (k.startsWith(q) && q.length > 0) list.push({ insert: k + " ", label: k, what: "keyword" });
      if (list.length === 1 && list[0].label.toLowerCase() === q) return { list: [], from: 0, to: 0 };
      return { list: list.slice(0, 40), from: t.start, to: t.end };
    }
    return { list: [], from: 0, to: 0 };
  }, [value, caret, focused, board, card, col, hello, fnSet, fn]);

  useEffect(() => setSugIdx(0), [suggestions.list.length, suggestions.from]);

  function accept(s: Suggestion) {
    const v = value.slice(0, suggestions.from) + s.insert + value.slice(suggestions.to);
    onChange(v);
    const pos = suggestions.from + s.insert.length;
    requestAnimationFrame(() => {
      ta.current?.setSelectionRange(pos, pos);
      setCaret(pos);
    });
  }

  function onKeyDown(e: React.KeyboardEvent) {
    const list = suggestions.list;
    if (list.length) {
      if (e.key === "ArrowDown") {
        setSugIdx((i) => (i + 1) % list.length);
        e.preventDefault();
        return;
      }
      if (e.key === "ArrowUp") {
        setSugIdx((i) => (i - 1 + list.length) % list.length);
        e.preventDefault();
        return;
      }
      if (e.key === "Tab" || (e.key === "Enter" && !e.ctrlKey)) {
        accept(list[sugIdx]);
        e.preventDefault();
        return;
      }
    }
    if (e.key === "F1") {
      // help, opened at the function the caret is in
      e.preventDefault();
      e.stopPropagation();
      openFunctionHelp(callAt(value, caret) ?? undefined);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSubmit?.();
    } else if (e.key === "Escape") {
      onCancel?.();
    }
    e.stopPropagation();
  }

  // the function name under the pointer: the coloured text lies exactly under the textarea
  function onMouseMove(e: React.MouseEvent) {
    for (const el of pre.current?.querySelectorAll(".tk-func") ?? []) {
      const r = el.getBoundingClientRect();
      if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        const doc = fnDoc(el.textContent ?? "");
        if (doc && tip?.doc.name !== doc.name) setTip({ doc, x: r.left, y: r.bottom });
        if (doc) return;
      }
    }
    if (tip) setTip(null);
  }

  const err = check && !check.ok ? check.error : null;
  const sel = suggestions.list[sugIdx];
  const selDoc = sel && (sel.what === "board function" || hello?.functions[sel.label]) ? fnDoc(sel.label.split("(")[0]) : null;
  return (
    <div>
      <div className={`fx fx-wrap${err ? " bad" : ""}`} onMouseMove={onMouseMove} onMouseLeave={() => setTip(null)}>
        {tip && <FnTip doc={tip.doc} x={tip.x} y={tip.y} />}
        <pre aria-hidden ref={pre}>{highlight(value, err ? [err.start, Math.max(err.end, err.start + 1)] : null)}</pre>
        <textarea
          ref={ta}
          value={value}
          rows={compact ? 1 : 2}
          spellCheck={false}
          placeholder={placeholder}
          onChange={(e) => {
            onChange(e.target.value);
            setCaret(e.target.selectionStart);
          }}
          onSelect={(e) => setCaret((e.target as HTMLTextAreaElement).selectionStart)}
          onKeyDown={onKeyDown}
          onFocus={() => setFocused(true)}
          onBlur={() => {
            setTimeout(() => setFocused(false), 120);
            // not when the whole window loses focus: the edit goes on when the user comes back
            if (submitOnBlur && document.hasFocus()) onSubmit?.();
          }}
        />
        {suggestions.list.length > 0 && (
          <div className="fx-suggest">
            {suggestions.list.map((s, i) => (
              <div key={s.what + s.label} className={i === sugIdx ? "on" : ""} onMouseDown={(e) => { e.preventDefault(); accept(s); }}>
                <span className={s.what === "table" || s.what === "value" ? "tk-board" : s.what === "keyword" ? "tk-keyword" : ["int", "float", "text", "bool", "date", "other", "number", "any"].includes(s.what) ? "tk-column" : "tk-func"}>
                  {s.label}
                </span>
                <span className="what">{s.what}</span>
              </div>
            ))}
            {selDoc && (
              <div className="fx-suggest-doc">
                <span className="tk-func mono">{selDoc.syntax}</span>
                <span>
                  <Described text={selDoc.description} />
                </span>
              </div>
            )}
          </div>
        )}
      </div>
      {!compact && (
        <div className="fx-msg-row">
          <div className={`fx-msg ${err ? "err" : "ok"}`}>
            {err ? err.message : check?.ok ? (check.code ? `pandas: ${check.code}` : "✓ The formula is valid.") : " "}
          </div>
          <button type="button" className="link-btn" title="Every function by category (F1)" onClick={() => openFunctionHelp(callAt(value, caret) ?? undefined)}>
            Functions
          </button>
        </div>
      )}
      {compact && err && <div className="fx-msg err">{err.message}</div>}
    </div>
  );
}
