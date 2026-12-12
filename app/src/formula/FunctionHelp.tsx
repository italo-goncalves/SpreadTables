// Help for formula functions: a tooltip on hover and the page of every function by category.
// The text comes from the kernel (kernel/spreadtables_kernel/function_docs.py), so the app,
// the kernel and docs/functions.md never disagree.
import React, { useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { DialogState, useStore } from "../store";
import { Dialog } from "../dialogs/Dialogs";
import { lex } from "./lexer";
import { MarkdownView } from "../components/MarkdownNotes";

export interface FnDoc {
  name: string;
  syntax: string;
  description: string;
  example?: string;
  category: string; // a category title, or "Board function"
  notes?: string; // a board function's long description (Markdown)
}

/** Help for a built-in or board function, by name (any case). */
export function fnDoc(name: string): FnDoc | null {
  const { hello, board } = useStore.getState();
  const up = name.toUpperCase();
  const own = (board.functions ?? []).find((f) => f.name.toUpperCase() === up);
  if (own)
    return {
      name: own.name,
      syntax: `${own.name}(${own.params.map((p) => p.name).join(", ")})`,
      description: own.doc || "A board function.",
      example: own.text,
      category: "Board function",
      notes: own.notes || undefined,
    };
  const f = hello?.functions[up];
  if (!f) return null;
  return {
    name: up,
    syntax: f.syntax ?? `${up}(…)`,
    description: f.description ?? "",
    example: f.example,
    category: hello?.categories?.[f.category] ?? f.category,
  };
}

/** A description, with `quoted` argument names set as code. */
export function Described({ text }: { text: string }) {
  return (
    <>
      {text.split("`").map((part, i) =>
        i % 2 ? (
          <span key={i} className="mono">
            {part}
          </span>
        ) : (
          part
        ),
      )}
    </>
  );
}

/** Formula text, coloured like the formula editor. */
export function Coloured({ text }: { text: string }) {
  return (
    <span className="mono">
      {lex(text, true).map((t, i) => (
        <span key={i} className={t.kind === "space" ? undefined : `tk-${t.kind}`}>
          {t.text}
        </span>
      ))}
    </span>
  );
}

export function FnTip({ doc, x, y }: { doc: FnDoc; x: number; y: number }) {
  const left = Math.max(8, Math.min(x, window.innerWidth - 360));
  const below = y + 140 < window.innerHeight;
  return createPortal(
    <div className="fn-tip" style={{ left, ...(below ? { top: y + 8 } : { bottom: window.innerHeight - y + 26 }) }}>
      <div className="fn-tip-syntax">
        <span className="tk-func mono">{doc.syntax}</span>
        <span className="muted small">{doc.category}</span>
      </div>
      <div>
        <Described text={doc.description} />
      </div>
      {doc.example && (
        <div className="small" style={{ marginTop: 4 }}>
          <Coloured text={doc.example} />
        </div>
      )}
      <div className="muted small" style={{ marginTop: 4 }}>
        F1: every function
      </div>
    </div>,
    document.body,
  );
}

/** Open the help page; a dialog open now (such as a formula being written) comes back when it closes. */
export function openFunctionHelp(focus?: string) {
  const back = useStore.getState().dialog;
  useStore.setState({ dialog: { kind: "fnhelp", focus, back: back?.kind === "fnhelp" ? back.back : back } });
}

/** Every function, by category, with a search box. */
export function FunctionHelpDialog({ focus, back }: { focus?: string; back?: DialogState }) {
  const hello = useStore((s) => s.hello);
  const own = useStore((s) => s.board.functions ?? []);
  const [q, setQ] = useState(focus ?? "");
  // the board function whose long description is open (one at a time)
  const [open, setOpen] = useState<string | null>(() => (focus && fnDoc(focus)?.notes ? fnDoc(focus)!.name : null));
  const groups = useMemo(() => {
    const all: FnDoc[] = [
      ...Object.keys(hello?.functions ?? {}).map((n) => fnDoc(n)!),
      ...own.map((f) => fnDoc(f.name)!),
    ].filter(Boolean);
    const words = q.trim().toLowerCase();
    const hit = (d: FnDoc) => !words || `${d.name} ${d.syntax} ${d.description}`.toLowerCase().includes(words);
    const order = [...Object.values(hello?.categories ?? {}), "Board function"];
    return order
      .map((cat) => ({ cat, items: all.filter((d) => d.category === cat && hit(d)) }))
      .filter((g) => g.items.length);
  }, [hello, own, q]);
  return (
    <Dialog title="Formula functions" wide onClose={() => useStore.setState({ dialog: back ?? null })}>
      <input className="input" autoFocus placeholder="Search names and descriptions" value={q} onChange={(e) => setQ(e.target.value)} style={{ marginBottom: 12 }} />
      <div className="muted small" style={{ marginBottom: 12 }}>
        Columns go in brackets <Coloured text="[price]" />, other tables and calc values by name <Coloured text="sales[price]" />, <Coloured text="tax_rate" />, and
        calc-table cells by row name <Coloured text="[amount]@Revenue" />. Operators: <span className="mono">+ - * / ^ %</span>, comparisons{" "}
        <span className="mono">= &lt;&gt; &lt; &lt;= &gt; &gt;=</span>, <span className="mono">&amp;</span> joins text, <span className="mono">??</span> fills
        missing values; keywords <span className="mono">and or not in true false na</span>.
      </div>
      <div className="fn-help">
        {groups.length === 0 && <div className="muted">No function matches.</div>}
        {groups.map((g) => (
          <section key={g.cat}>
            <h4>{g.cat === "Board function" ? "Board functions" : g.cat}</h4>
            {g.items.map((d) => {
              const shown = open === d.name;
              const toggle = (row: HTMLElement) => {
                setOpen(shown ? null : d.name);
                // bring the opened description into view: it may start below the list's edge
                if (!shown) requestAnimationFrame(() => row.querySelector(".fn-help-notes")?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
              };
              return (
                <div
                  key={d.name}
                  className={`fn-help-row${d.notes ? " has-notes" : ""}${shown ? " open" : ""}`}
                  // a board function with a long description opens it when clicked
                  {...(d.notes && {
                    role: "button",
                    tabIndex: 0,
                    "aria-expanded": shown,
                    title: shown ? "Click to hide the long description" : "Click for the long description",
                    onClick: (e: React.MouseEvent<HTMLElement>) => !(e.target as HTMLElement).closest("a") && toggle(e.currentTarget),
                    onKeyDown: (e: React.KeyboardEvent) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        e.stopPropagation();
                        toggle(e.currentTarget as HTMLElement);
                      }
                    },
                  })}
                >
                  <div className="tk-func mono">
                    {d.notes && <span className="fn-help-caret" aria-hidden>{shown ? "▾" : "▸"}</span>}
                    {d.syntax}
                  </div>
                  <div>
                    <Described text={d.description} />
                    {d.example && (
                      <div className="small" style={{ marginTop: 2 }}>
                        <Coloured text={d.example} />
                      </div>
                    )}
                  </div>
                  {shown && d.notes && <MarkdownView className="fn-help-notes" text={d.notes} />}
                </div>
              );
            })}
          </section>
        ))}
      </div>
    </Dialog>
  );
}
