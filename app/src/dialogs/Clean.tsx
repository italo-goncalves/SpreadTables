// Cleaning a column (SPEC 17.3): tidy text, Similar values, regroup, split, merge. Nothing
// changes in place: the result is a new column of this table or a step of a Cleaned table.
import { useEffect, useMemo, useState } from "react";
import { kernel } from "../kernel/client";
import { cmd, useStore } from "../store";
import type { TableMeta } from "../types";
import { quoteColumn } from "../formula/lexer";
import { Coloured } from "../formula/FunctionHelp";
import { Dialog } from "./Dialogs";

export type CleanTab = "tidy" | "similar" | "regroup" | "split" | "merge";

const close = () => useStore.setState({ dialog: null });
const str = (s: string) => '"' + s.replace(/"/g, '""') + '"';

/** "Put the result in": this table, the table's Cleaned table, or a new Cleaned table. */
function useDestination(t: TableMeta) {
  const cards = useStore((s) => s.board.cards);
  const isClean = t.origin.recipe?.op === "clean";
  const existing = cards.find((c) => c.kind === "table" && c.origin.recipe?.op === "clean" && c.origin.recipe.inputs[0] === t.id) as TableMeta | undefined;
  const [dest, setDest] = useState<string>(isClean || existing ? "cleaned" : "this");
  const picker = isClean ? (
    <span className="muted small">The result is a new step of this Cleaned table.</span>
  ) : (
    <div className="field" style={{ marginTop: 10 }}>
      <label>Put the result in</label>
      <select className="input" value={dest} onChange={(e) => setDest(e.target.value)}>
        <option value="this">this table, as a new column</option>
        {existing && <option value="cleaned">{existing.name} (its Cleaned table)</option>}
        <option value="new">a new Cleaned table</option>
      </select>
    </div>
  );
  return { dest, picker };
}

export function CleanDialog({ card, col, tab: first }: { card: string; col: string; tab?: CleanTab }) {
  const t = useStore((s) => s.board.cards.find((c) => c.id === card)) as TableMeta | undefined;
  const [tab, setTab] = useState<CleanTab>(first ?? "tidy");
  const { dest, picker } = useDestination(t!);
  if (!t) return null;
  const c = t.columns.find((x) => x.id === col);
  if (!c) return null;
  const tabs: [CleanTab, string][] = [
    ["tidy", "Tidy text"],
    ["similar", "Similar values"],
    ["regroup", "Regroup"],
    ["split", "Split"],
    ["merge", "Merge"],
  ];
  return (
    <Dialog title={<>Clean <span className="tk-column mono">{c.name}</span></>} wide>
      <div className="tabs" style={{ marginBottom: 12 }}>
        {tabs.map(([k, l]) => (
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
            {l}
          </button>
        ))}
      </div>
      {tab === "tidy" && <Tidy t={t} col={col} dest={dest} picker={picker} />}
      {tab === "similar" && <Similar t={t} col={col} dest={dest} picker={picker} />}
      {tab === "regroup" && <Regroup t={t} col={col} dest={dest} picker={picker} />}
      {tab === "split" && <Split t={t} col={col} dest={dest} picker={picker} />}
      {tab === "merge" && <Merge t={t} col={col} dest={dest} picker={picker} />}
    </Dialog>
  );
}

interface TabProps {
  t: TableMeta;
  col: string;
  dest: string;
  picker: React.ReactNode;
}

function Apply({ disabled, onClick, label = "Apply" }: { disabled?: boolean; onClick: () => Promise<unknown>; label?: string }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="dialog-foot" style={{ padding: "12px 0 0", border: 0 }}>
      <button className="btn" onClick={close}>
        Cancel
      </button>
      <button
        className="btn primary"
        disabled={disabled || busy}
        onClick={async () => {
          setBusy(true);
          const r = await onClick();
          setBusy(false);
          if (r) close();
        }}
      >
        {label}
      </button>
    </div>
  );
}

function colRef(t: TableMeta, col: string) {
  return quoteColumn(t.columns.find((c) => c.id === col)!.name);
}

function Tidy({ t, col, dest, picker }: TabProps) {
  const [squish, setSquish] = useState(true);
  const [kase, setKase] = useState("");
  const [accents, setAccents] = useState(false);
  const [find, setFind] = useState("");
  const [repl, setRepl] = useState("");
  let f = colRef(t, col);
  if (squish) f = `SQUISH(${f})`;
  if (accents) f = `UNACCENT(${f})`;
  if (kase) f = `${kase}(${f})`;
  if (find) f = `REGEXREPLACE(${f}, ${str(find)}, ${str(repl)})`;
  const text = "=" + f;
  const none = !squish && !kase && !accents && !find;
  return (
    <>
      <label className="small" style={{ display: "flex", gap: 6, alignItems: "center" }}>
        <input type="checkbox" checked={squish} onChange={(e) => setSquish(e.target.checked)} /> Remove extra spaces (start, end, and doubled inside)
      </label>
      <label className="small" style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 6 }}>
        <input type="checkbox" checked={accents} onChange={(e) => setAccents(e.target.checked)} /> Remove accents (é → e)
      </label>
      <div className="grid2" style={{ marginTop: 8 }}>
        <div className="field">
          <label>Case</label>
          <select className="input" value={kase} onChange={(e) => setKase(e.target.value)}>
            <option value="">as it is</option>
            <option value="LOWER">lower case</option>
            <option value="UPPER">UPPER CASE</option>
            <option value="PROPER">Each Word Capitalised</option>
          </select>
        </div>
        <div />
        <div className="field">
          <label>Find (regular expression)</label>
          <input className="input mono" value={find} onChange={(e) => setFind(e.target.value)} placeholder="for example [^0-9]" />
        </div>
        <div className="field">
          <label>Replace with</label>
          <input className="input mono" value={repl} onChange={(e) => setRepl(e.target.value)} />
        </div>
      </div>
      <div className="small" style={{ marginTop: 8 }}>
        Formula: <Coloured text={text} />
      </div>
      {picker}
      <Apply disabled={none} onClick={() => cmd("clean_column", { card: t.id, col, text, dest })} />
    </>
  );
}

interface Group {
  to: string;
  values: { value: string; count: number }[];
  on: boolean;
}

function Similar({ t, col, dest, picker }: TabProps) {
  const [method, setMethod] = useState("spelling");
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    setGroups(null);
    kernel
      .call("similar_values", { card: t.id, col, method })
      .then((r) => {
        setGroups(r.groups.map((g: Omit<Group, "on">) => ({ ...g, on: true })));
        setNote(r.note);
      })
      .catch(() => setGroups([]));
  }, [t.id, col, method]);
  const set = (i: number, p: Partial<Group>) => setGroups((gs) => gs!.map((g, j) => (j === i ? { ...g, ...p } : g)));
  const chosen = (groups ?? []).filter((g) => g.on);
  return (
    <>
      <div className="field">
        <label>Group values that</label>
        <select className="input" value={method} onChange={(e) => setMethod(e.target.value)}>
          <option value="fold">differ only in case, accents, spaces or punctuation</option>
          <option value="spelling">…or by a letter or two (spelling mistakes)</option>
        </select>
      </div>
      {groups === null && <div className="muted">Looking for similar values…</div>}
      {groups?.length === 0 && <div className="muted">No similar values found.</div>}
      <div className="similar-list">
        {groups?.map((g, i) => (
          <div key={i} className={`similar-group${g.on ? "" : " off"}`}>
            <label className="small" style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <input type="checkbox" checked={g.on} onChange={(e) => set(i, { on: e.target.checked })} /> Use
              <input className="input" style={{ flex: 1 }} value={g.to} onChange={(e) => set(i, { to: e.target.value })} title="The spelling to keep" />
            </label>
            <div className="similar-values">
              {g.values.map((v) => (
                <button key={v.value} className={`chip${v.value === g.to ? " flow" : " muted"}`} onClick={() => set(i, { to: v.value })} title="Use this spelling">
                  <span className="mono">{JSON.stringify(v.value)}</span> {v.count}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
      {note && <div className="muted small">{note}</div>}
      <div className="muted small" style={{ marginTop: 8 }}>
        The choices go into a Mapping table you can edit later; the cleaned column looks each value up in it.
      </div>
      {picker}
      <Apply
        disabled={!chosen.length}
        label={`Apply ${chosen.length} group${chosen.length === 1 ? "" : "s"}`}
        onClick={() => cmd("map_values", { card: t.id, col, groups: chosen.map((g) => ({ to: g.to, values: g.values.map((v) => v.value) })), dest })}
      />
    </>
  );
}

function Regroup({ t, col, dest, picker }: TabProps) {
  const [mode, setMode] = useState("top");
  const [k, setK] = useState(10);
  const [share, setShare] = useState(2);
  const [n, setN] = useState(5);
  const [other, setOther] = useState("Other");
  const [prof, setProf] = useState<any>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [to, setTo] = useState("");
  useEffect(() => {
    kernel.call("column_profile", { card: t.id, col }).then(setProf).catch(() => setProf(null));
  }, [t.id, col]);
  const ref = colRef(t, col);
  const o = other.trim() && other !== "Other" ? `, ${str(other)}` : "";
  const text = mode === "top" ? `=LUMP(${ref}, ${k}${o})` : mode === "share" ? `=LUMP(${ref}, ${share / 100}${o})` : `=LUMPMIN(${ref}, ${n}${o})`;
  return (
    <>
      {prof?.rare && (
        <div className="muted small" style={{ marginBottom: 8 }}>
          {prof.unique} categories; {prof.rare.once} appear once, {prof.rare.small} have fewer than 5 rows ({prof.rare.rows_in_small} rows in all).
        </div>
      )}
      <div className="field">
        <label>Rare categories</label>
        <select className="input" value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="top">keep the most frequent ones</option>
          <option value="share">keep those with a minimum share of rows</option>
          <option value="min">keep those with a minimum number of rows</option>
          <option value="pick">merge categories I choose</option>
        </select>
      </div>
      {mode !== "pick" ? (
        <>
          <div className="grid2">
            <div className="field">
              <label>{mode === "top" ? "How many to keep" : mode === "share" ? "Minimum share (%)" : "Minimum rows"}</label>
              {mode === "top" && <input className="input num" type="number" min={1} value={k} onChange={(e) => setK(Math.max(1, Math.floor(+e.target.value || 1)))} />}
              {mode === "share" && <input className="input num" type="number" min={0.1} max={99} step={0.5} value={share} onChange={(e) => setShare(Math.max(0.1, +e.target.value || 1))} />}
              {mode === "min" && <input className="input num" type="number" min={2} value={n} onChange={(e) => setN(Math.max(2, Math.floor(+e.target.value || 2)))} />}
            </div>
            <div className="field">
              <label>The others become</label>
              <input className="input" value={other} onChange={(e) => setOther(e.target.value)} />
            </div>
          </div>
          <div className="small">
            Formula: <Coloured text={text} />
          </div>
          {picker}
          <Apply onClick={() => cmd("clean_column", { card: t.id, col, text, dest })} />
        </>
      ) : (
        <>
          <div className="similar-values" style={{ maxHeight: 200, overflow: "auto" }}>
            {(prof?.top ?? []).map(([v, c]: [string, number]) => (
              <button
                key={v}
                className={`chip${picked.has(v) ? " flow" : " muted"}`}
                onClick={() =>
                  setPicked((p) => {
                    const q = new Set(p);
                    q.has(v) ? q.delete(v) : q.add(v);
                    return q;
                  })
                }
              >
                <span className="mono">{v}</span> {c}
              </button>
            ))}
          </div>
          <div className="muted small">The 12 most frequent values; Similar values finds spelling variants among all of them.</div>
          <div className="field" style={{ marginTop: 8 }}>
            <label>Merge them into</label>
            <input className="input" value={to} onChange={(e) => setTo(e.target.value)} placeholder="the shared name" />
          </div>
          {picker}
          <Apply
            disabled={picked.size < 1 || !to.trim()}
            onClick={() => cmd("map_values", { card: t.id, col, groups: [{ to: to.trim(), values: [...picked] }], dest })}
          />
        </>
      )}
    </>
  );
}

function Split({ t, col, dest, picker }: TabProps) {
  const [sep, setSep] = useState(" ");
  const [parts, setParts] = useState(2);
  const name = t.columns.find((c) => c.id === col)!.name;
  const ref = colRef(t, col);
  const forms = Array.from({ length: parts }, (_, i) => `=SPLIT(${ref}, ${str(sep)}, ${i + 1})`);
  return (
    <>
      <div className="grid2">
        <div className="field">
          <label>Separator</label>
          <input className="input mono" value={sep} onChange={(e) => setSep(e.target.value)} />
        </div>
        <div className="field">
          <label>Parts</label>
          <input className="input num" type="number" min={2} max={20} value={parts} onChange={(e) => setParts(Math.max(2, Math.min(20, Math.floor(+e.target.value || 2))))} />
        </div>
      </div>
      <div className="small">
        {forms.map((f, i) => (
          <div key={i}>
            <span className="tk-column mono">[{name} {i + 1}]</span> <Coloured text={f} />
          </div>
        ))}
      </div>
      {picker}
      <Apply
        disabled={!sep}
        onClick={async () => {
          let ok: unknown = true;
          for (let i = 0; i < parts && ok; i++) ok = await cmd("clean_column", { card: t.id, col, text: forms[i], name: `${name} ${i + 1}`, dest, replace: false });
          return ok;
        }}
      />
    </>
  );
}

function Merge({ t, col, dest, picker }: TabProps) {
  const [others, setOthers] = useState<string[]>([]);
  const [sep, setSep] = useState(" ");
  const first = t.columns.find((c) => c.id === col)!;
  const [name, setName] = useState(`${first.name} merged`);
  const text = useMemo(() => "=CONCAT(" + [col, ...others].map((id) => colRef(t, id)).join(sep ? `, ${str(sep)}, ` : ", ") + ")", [others, sep, t]);
  return (
    <>
      <div className="field">
        <label>Join {first.name} with</label>
        <div className="similar-values">
          {t.columns
            .filter((c) => c.id !== col)
            .map((c) => (
              <button key={c.id} className={`chip${others.includes(c.id) ? " flow" : " muted"}`} onClick={() => setOthers((o) => (o.includes(c.id) ? o.filter((x) => x !== c.id) : [...o, c.id]))}>
                {c.name}
              </button>
            ))}
        </div>
      </div>
      <div className="grid2">
        <div className="field">
          <label>Separator</label>
          <input className="input mono" value={sep} onChange={(e) => setSep(e.target.value)} />
        </div>
        <div className="field">
          <label>New column</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
      </div>
      <div className="small">
        Formula: <Coloured text={text} />
      </div>
      {picker}
      <Apply disabled={!others.length || !name.trim()} onClick={() => cmd("clean_column", { card: t.id, col, text, name: name.trim(), dest, replace: false })} />
    </>
  );
}

/** Rows that repeat another row once text is compared loosely, removed in a Cleaned table. */
export function NearDuplicatesDialog({ card }: { card: string }) {
  const t = useStore((s) => s.board.cards.find((c) => c.id === card)) as TableMeta | undefined;
  const [cols, setCols] = useState<string[]>(() => t?.columns.map((c) => c.id) ?? []);
  if (!t) return null;
  return (
    <Dialog title={`Near-duplicate rows of ${t.name}`}>
      <div className="muted small" style={{ marginBottom: 8 }}>
        Rows equal to an earlier row in the chosen columns, comparing text without case, accents, punctuation or extra spaces, are removed in a Cleaned table. This
        table is not changed.
      </div>
      <div className="field">
        <label>Compare these columns</label>
        <div className="similar-values">
          {t.columns.map((c) => (
            <button key={c.id} className={`chip${cols.includes(c.id) ? " flow" : " muted"}`} onClick={() => setCols((o) => (o.includes(c.id) ? o.filter((x) => x !== c.id) : [...o, c.id]))}>
              {c.name}
            </button>
          ))}
        </div>
      </div>
      <Apply disabled={!cols.length} onClick={() => cmd("clean_rows", { card: t.id, what: "near_duplicates", cols })} />
    </Dialog>
  );
}
