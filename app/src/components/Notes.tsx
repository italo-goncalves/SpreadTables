// Number tiles and text cards (SPEC 17.5).
import { memo, useEffect, useMemo, useState } from "react";
import { cmd, MenuItem, useStore } from "../store";
import { I } from "./icons";
import type { CalcMeta, NumberFormat, TextMeta, TileMeta } from "../types";
import { deleteCard } from "../actions";
import { Shell } from "./Cards";
import { renderMarkdown } from "../markdown";

/** A number shown with a Number format (the same options as table columns). */
export function formatNumber(v: unknown, f: NumberFormat): string {
  if (typeof v !== "number") return v === null || v === undefined ? "—" : String(v);
  if (!Number.isFinite(v)) return (v > 0 ? "∞" : "−∞") + (f.unit ? ` ${f.unit}` : "");
  const x = f.percent ? v * 100 : v;
  let text: string;
  if (f.sci) text = x.toExponential(f.decimals ?? 3);
  else if (f.decimals !== undefined)
    text = x.toLocaleString("en-US", { minimumFractionDigits: f.decimals, maximumFractionDigits: f.decimals, useGrouping: !!f.thousands });
  else {
    const a = Math.abs(x);
    text = a !== 0 && (a >= 1e15 || a < 1e-6) ? x.toPrecision(6) : Number(x.toPrecision(6)).toLocaleString("en-US", { useGrouping: !!f.thousands, maximumFractionDigits: 12 });
  }
  return text + (f.percent ? "%" : "") + (f.unit ? ` ${f.unit}` : "");
}

export const TileNode = memo(({ data }: { data: { id: string } }) => {
  const t = useStore((s) => s.board.cards.find((x) => x.id === data.id)) as TileMeta | undefined;
  const calc = useStore((s) => s.board.cards.find((x) => x.id === t?.calc)) as CalcMeta | undefined;
  if (!t || t.kind !== "tile") return null;
  const v = calc?.values.find((x) => x.id === t.value);
  const f = t.fmt ?? {};
  const set = (p: Partial<NumberFormat>) => cmd("set_tile_format", { card: t.id, fmt: { ...f, ...p } });
  const menu = (): MenuItem[] => [
    ...[0, 1, 2, 3].map((d) => ({ label: `${d} decimal${d === 1 ? "" : "s"}${f.decimals === d ? "  ✓" : ""}`, onClick: () => set({ decimals: d }) })),
    { label: `Automatic decimals${f.decimals === undefined ? "  ✓" : ""}`, onClick: () => set({ decimals: undefined }) },
    { label: `Percent${f.percent ? "  ✓" : ""}`, onClick: () => set({ percent: !f.percent }) },
    { label: `Thousands separator${f.thousands ? "  ✓" : ""}`, onClick: () => set({ thousands: !f.thousands }) },
    {
      label: "Unit…",
      onClick: () =>
        useStore.setState({ dialog: { kind: "prompt", title: "Unit", label: "Shown after the number", value: f.unit ?? "", ok: "Set", onOk: (u) => set({ unit: u.trim() || undefined }) } }),
    },
    "-",
    { label: "Go to the calc card", disabled: !calc, onClick: () => calc && useStore.setState({ selected: calc.id }) },
    { label: "Delete", danger: true, onClick: () => deleteCard(t.id) },
  ];
  return (
    <Shell c={t} cls="tile" menu={menu}>
      <div className="tile-body" title={v?.text}>
        {!v ? (
          <div className="muted small">The value this tile showed no longer exists.</div>
        ) : v.error ? (
          <div className="tile-number err" title={v.error}>
            error
          </div>
        ) : (
          <div className="tile-number">{formatNumber(v.value, f)}</div>
        )}
        {v && <div className="tile-name">{v.name}</div>}
      </div>
    </Shell>
  );
});

export const TextNode = memo(({ data }: { data: { id: string } }) => {
  const c = useStore((s) => s.board.cards.find((x) => x.id === data.id)) as TextMeta | undefined;
  const editing = useStore((s) => s.editText === data.id);
  const [text, setText] = useState(c?.kind === "text" ? c.text : "");
  const html = useMemo(() => (c?.kind === "text" ? renderMarkdown(c.text) : ""), [c]);
  useEffect(() => {
    if (c?.kind === "text" && !editing) setText(c.text);
  }, [c, editing]);
  if (!c || c.kind !== "text") return null;
  const edit = (on: boolean) => useStore.setState({ editText: on ? c.id : null });
  const finish = (keep: boolean) => {
    if (keep && text !== c.text) cmd("edit_text", { card: c.id, text });
    if (!keep) setText(c.text);
    edit(false);
  };
  return (
    <Shell
      c={c}
      cls="text"
      sub="text"
      tools={
        <button className="btn icon" title={editing ? "Done (Ctrl Enter)" : "Edit the text (or double-click it)"} onClick={() => (editing ? finish(true) : edit(true))}>
          {editing ? <I.save /> : <I.brush />}
        </button>
      }
      menu={() => [
        { label: "Edit text", onClick: () => edit(true) },
        { label: "Duplicate", onClick: () => cmd("duplicate_card", { card: c.id }) },
        "-",
        { label: "Delete card", danger: true, onClick: () => deleteCard(c.id) },
      ]}
    >
      {editing ? (
        <textarea
          className="text-edit nodrag nowheel"
          autoFocus
          spellCheck
          value={text}
          placeholder={"# Heading\n\nWrite in Markdown: **bold**, *italic*, lists, tables, links."}
          onChange={(e) => setText(e.target.value)}
          onBlur={() => document.hasFocus() && finish(true)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Escape") finish(false);
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) finish(true);
          }}
        />
      ) : (
        <div
          className="text-body nowheel"
          onDoubleClick={() => edit(true)}
          onClick={(e) => {
            // links open outside the app, never inside the board's window
            const a = (e.target as HTMLElement).closest("a");
            if (!a) return;
            e.preventDefault();
            const href = a.getAttribute("href");
            if (href && !href.startsWith("#")) window.open(href, "_blank", "noopener,noreferrer");
          }}
        >
          {c.text.trim() ? <div className="md" dangerouslySetInnerHTML={{ __html: html }} /> : <div className="muted small">Double-click to write notes in Markdown.</div>}
        </div>
      )}
    </Shell>
  );
});
