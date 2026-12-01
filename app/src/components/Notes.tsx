// Number tiles and text cards (SPEC 17.5).
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { cmd, MenuItem, useStore } from "../store";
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
  const t = useStore((s) => s.board.cards.find((x) => x.id === data.id)) as TextMeta | undefined;
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState(t?.text ?? "");
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => setText(t?.text ?? ""), [t?.text]);
  useEffect(() => {
    if (edit) ref.current?.focus();
  }, [edit]);
  const html = useMemo(() => renderMarkdown(t?.text ?? ""), [t?.text]);
  if (!t || t.kind !== "text") return null;
  const save = () => {
    setEdit(false);
    if (text !== t.text) cmd("edit_text", { card: t.id, text });
  };
  return (
    <Shell
      c={t}
      cls="text"
      menu={() => [
        { label: "Edit", onClick: () => setEdit(true) },
        "-",
        { label: "Delete", danger: true, onClick: () => deleteCard(t.id) },
      ]}
    >
      {edit ? (
        <textarea
          ref={ref}
          className="text-edit nodrag nowheel"
          value={text}
          spellCheck
          onChange={(e) => setText(e.target.value)}
          // clicking elsewhere keeps the text; Escape discards the changes
          onBlur={() => document.hasFocus() && save()}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Escape") {
              setText(t.text);
              setEdit(false);
            }
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) save();
          }}
          placeholder="Notes in Markdown: # heading, **bold**, - lists, [links](https://…)"
        />
      ) : (
        <div className="text-body nowheel" title="Double-click to edit" onDoubleClick={() => setEdit(true)}>
          {t.text.trim() ? <div className="md" dangerouslySetInnerHTML={{ __html: html }} /> : <div className="muted small">Double-click to write notes.</div>}
        </div>
      )}
    </Shell>
  );
});
