// In-app file dialog for the browser build (browsers cannot see file paths; the desktop
// build uses native dialogs). Navigation: sidebar places and recent files, back / forward /
// up, clickable breadcrumbs, a typed path (Ctrl L), search, sorting and the keyboard.
import { useEffect, useMemo, useRef, useState } from "react";
import { recentFiles } from "../actions";
import { kernel } from "../kernel/client";
import { useStore } from "../store";
import { I } from "../components/icons";

type Entry = { name: string; dir: boolean; size: number | null; mtime: number };
type Listing = { path: string; parent: string | null; entries: Entry[] };
type FilesDialogState = Extract<ReturnType<typeof useStore.getState>["dialog"], { kind: "files" }>;

const LAST_DIR = (purpose: string) => `st-dir-${purpose}`;

function store(k: string, v?: string) {
  try {
    if (v === undefined) return localStorage.getItem(k);
    localStorage.setItem(k, v);
  } catch {
    /* ignore */
  }
  return null;
}

function fmtSize(n: number | null) {
  if (n === null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

function fmtTime(t: number) {
  const d = new Date(t * 1000);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay
    ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { year: d.getFullYear() === now.getFullYear() ? undefined : "numeric", month: "short", day: "numeric" });
}

function join(dir: string, name: string) {
  return dir.endsWith("/") ? dir + name : `${dir}/${name}`;
}

export function FileBrowser({ d }: { d: FilesDialogState }) {
  const saving = d.mode === "save" || d.mode === "export" || d.mode === "script";
  const exts = d.ext ?? [];
  const [list, setList] = useState<Listing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [places, setPlaces] = useState<{ name: string; path: string }[]>([]);
  const [hist, setHist] = useState<{ stack: string[]; i: number }>({ stack: [], i: -1 });
  const [sel, setSel] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState(false);
  const [typed, setTyped] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [sort, setSort] = useState<{ by: "name" | "size" | "mtime"; asc: boolean }>({ by: "name", asc: true });
  const [name, setName] = useState(d.defaultName ?? "");
  const [confirmOverwrite, setConfirmOverwrite] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  useEffect(() => boxRef.current?.focus(), []);
  const hello = useStore((s) => s.hello);
  const recent = useMemo(() => recentFiles().filter((p) => !exts.length || exts.some((x) => p.toLowerCase().endsWith("." + x))), []);

  const matches = (e: Entry) => e.dir || !exts.length || exts.some((x) => e.name.toLowerCase().endsWith("." + x));

  const go = async (path: string | null, push = true) => {
    if (!path) return;
    try {
      const r = await kernel.call<Listing>("list_dir", { path, show_hidden: hidden });
      setList(r);
      setError(null);
      setSel(null);
      setQuery("");
      store(LAST_DIR(d.mode), r.path);
      if (push)
        setHist((h) => {
          const stack = [...h.stack.slice(0, h.i + 1), r.path];
          return { stack, i: stack.length - 1 };
        });
    } catch (e) {
      setError((e as Error).message);
    }
  };

  useEffect(() => {
    kernel
      .call<{ name: string; path: string }[]>("places")
      .then((ps) => {
        setPlaces(ps);
        go(store(LAST_DIR(d.mode)) || ps.find((p) => p.name === "Samples")?.path || hello?.cwd || "~");
      })
      .catch(() => go(store(LAST_DIR(d.mode)) || hello?.cwd || "~"));
  }, []);

  useEffect(() => {
    if (list) go(list.path, false);
  }, [hidden]);

  const finish = (p: string | null) => {
    useStore.setState({ dialog: null });
    d.onPick(p ?? "");
  };

  const back = () => hist.i > 0 && (go(hist.stack[hist.i - 1], false), setHist((h) => ({ ...h, i: h.i - 1 })));
  const forward = () => hist.i < hist.stack.length - 1 && (go(hist.stack[hist.i + 1], false), setHist((h) => ({ ...h, i: h.i + 1 })));
  const up = () => list?.parent && go(list.parent);

  const entries = useMemo(() => {
    let es = (list?.entries ?? []).filter((e) => !query || e.name.toLowerCase().includes(query.toLowerCase()));
    if (!showAll) es = es.filter(matches);
    const dirFirst = (a: Entry, b: Entry) => Number(b.dir) - Number(a.dir);
    const cmp = (a: Entry, b: Entry) => {
      const k = sort.by;
      const v = k === "name" ? a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }) : ((a[k] ?? -1) as number) - ((b[k] ?? -1) as number);
      return sort.asc ? v : -v;
    };
    return [...es].sort((a, b) => dirFirst(a, b) || cmp(a, b));
  }, [list, query, showAll, sort]);

  const hiddenCount = (list?.entries ?? []).filter((e) => !matches(e)).length;

  const activate = (e: Entry) => {
    if (!list) return;
    const full = join(list.path, e.name);
    if (e.dir) go(full);
    else if (matches(e)) {
      if (saving) setName(e.name);
      else finish(full);
    }
  };

  const submitTyped = async () => {
    const t = typed.trim();
    if (!t) return;
    const target = t.startsWith("/") || t.startsWith("~") ? t : join(list?.path ?? "~", t);
    try {
      const info = await kernel.call("path_info", { path: target });
      if (info.dir) {
        setEditing(false);
        go(info.path);
      } else if (info.exists && !saving) finish(info.path);
      else if (saving) {
        setEditing(false);
        const slash = info.path.lastIndexOf("/");
        await go(info.path.slice(0, slash) || "/");
        setName(info.path.slice(slash + 1));
      } else setError(`Nothing at ${info.path}`);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const save = async () => {
    if (!list || !name.trim()) return;
    let n = name.trim();
    if (exts.length && !exts.some((x) => n.toLowerCase().endsWith("." + x))) n += "." + exts[0];
    const full = n.startsWith("/") ? n : join(list.path, n);
    const info = await kernel.call("path_info", { path: full });
    if (info.dir) return go(info.path);
    if (info.exists && confirmOverwrite !== full) {
      setConfirmOverwrite(full);
      return;
    }
    finish(full);
  };

  // keyboard: arrows move, Enter opens, Backspace / Alt+Up goes up, Alt+Left/Right history
  const onKey = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    const tag = (e.target as HTMLElement).tagName;
    const inField = tag === "INPUT";
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "l") {
      e.preventDefault();
      setTyped(list?.path ?? "");
      setEditing(true);
      return;
    }
    if (e.key === "Escape") {
      if (editing) setEditing(false);
      else finish(null);
      return;
    }
    if (e.altKey && e.key === "ArrowLeft") return back();
    if (e.altKey && e.key === "ArrowRight") return forward();
    if ((e.altKey && e.key === "ArrowUp") || (e.key === "Backspace" && !inField)) {
      e.preventDefault();
      return up();
    }
    if (inField) return;
    const idx = entries.findIndex((x) => list && join(list.path, x.name) === sel);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const n = Math.max(0, Math.min(entries.length - 1, idx + (e.key === "ArrowDown" ? 1 : -1)));
      if (entries[n] && list) {
        setSel(join(list.path, entries[n].name));
        listRef.current?.querySelectorAll(".fb-row")[n]?.scrollIntoView({ block: "nearest" });
      }
    } else if (e.key === "Enter" && idx >= 0) {
      e.preventDefault();
      activate(entries[idx]);
    } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
      // type to jump to the first entry starting with that letter
      const n = entries.findIndex((x) => x.name.toLowerCase().startsWith(e.key.toLowerCase()));
      if (n >= 0 && list) setSel(join(list.path, entries[n].name));
    }
  };

  const crumbs = useMemo(() => {
    if (!list) return [];
    const parts = list.path.split("/").filter(Boolean);
    return [{ label: "/", path: "/" }, ...parts.map((p, i) => ({ label: p, path: "/" + parts.slice(0, i + 1).join("/") }))];
  }, [list]);

  const selEntry = entries.find((x) => list && join(list.path, x.name) === sel);
  const sortHead = (by: "name" | "size" | "mtime", label: string) => (
    <button className="fb-sort" onClick={() => setSort((s) => ({ by, asc: s.by === by ? !s.asc : true }))}>
      {label}
      {sort.by === by ? (sort.asc ? " ↑" : " ↓") : ""}
    </button>
  );

  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && finish(null)}>
      <div
        className="dialog fb"
        ref={boxRef}
        onKeyDown={onKey}
        tabIndex={-1}
        onMouseDown={(e) => {
          // keep keyboard navigation working after clicking the list
          const t = e.target as HTMLElement;
          if (!t.closest("input, button")) setTimeout(() => boxRef.current?.focus());
        }}
      >
        <div className="dialog-head">
          <h3>{d.title}</h3>
          <div className="spacer" />
          <button className="btn icon" onClick={() => finish(null)} title="Close (Esc)">
            <I.close />
          </button>
        </div>
        <div className="fb-nav">
          <button className="btn icon" disabled={hist.i <= 0} onClick={back} title="Back (Alt ←)">
            ←
          </button>
          <button className="btn icon" disabled={hist.i >= hist.stack.length - 1} onClick={forward} title="Forward (Alt →)">
            →
          </button>
          <button className="btn icon" disabled={!list?.parent} onClick={up} title="Parent folder (Backspace)">
            ↑
          </button>
          {editing ? (
            <input
              className="input mono fb-path"
              autoFocus
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              onBlur={() => setEditing(false)}
              onKeyDown={(e) => {
                if (e.key === "Enter") submitTyped();
              }}
              placeholder="Type a folder or file path, ~ for home"
            />
          ) : (
            <div className="fb-crumbs" onDoubleClick={() => (setTyped(list?.path ?? ""), setEditing(true))} title="Double-click or Ctrl L to type a path">
              {crumbs.map((c, i) => (
                <span key={c.path}>
                  {i > 1 && <span className="muted">/</span>}
                  <button className={i === crumbs.length - 1 ? "on" : ""} onClick={() => go(c.path)}>
                    {c.label}
                  </button>
                </span>
              ))}
              <button className="fb-edit" onClick={() => (setTyped(list?.path ?? ""), setEditing(true))} title="Type a path (Ctrl L)">
                ✎
              </button>
            </div>
          )}
          <div className="fb-search">
            <I.search />
            <input placeholder="Search this folder" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
        </div>
        <div className="fb-main">
          <nav className="fb-side">
            <div className="fb-side-h">Places</div>
            {places.map((p) => (
              <button key={p.path} className={list?.path === p.path ? "on" : ""} onClick={() => go(p.path)} title={p.path}>
                {p.name}
              </button>
            ))}
            {recent.length > 0 && (
              <>
                <div className="fb-side-h">Recent</div>
                {recent.slice(0, 8).map((p) => (
                  <button key={p} title={p} onClick={() => (saving ? (go(p.slice(0, p.lastIndexOf("/")) || "/"), setName(p.slice(p.lastIndexOf("/") + 1))) : finish(p))}>
                    {p.split("/").pop()}
                  </button>
                ))}
              </>
            )}
          </nav>
          <div className="fb-listwrap">
            <div className="fb-head">
              {sortHead("name", "Name")}
              {sortHead("size", "Size")}
              {sortHead("mtime", "Modified")}
            </div>
            <div className="fb-list" ref={listRef}>
              {error && <div className="fb-msg err">{error}</div>}
              {!error && list && entries.length === 0 && (
                <div className="fb-msg muted">
                  {query ? "Nothing matches the search." : exts.length && !showAll ? `No ${exts.map((x) => "." + x).join(" or ")} files or folders here.` : "This folder is empty."}
                </div>
              )}
              {entries.map((e) => {
                const full = list ? join(list.path, e.name) : e.name;
                const ok = matches(e);
                return (
                  <div
                    key={e.name}
                    className={`fb-row${sel === full ? " on" : ""}${ok ? "" : " off"}`}
                    onClick={() => (setSel(full), !e.dir && ok && saving && setName(e.name))}
                    onDoubleClick={() => activate(e)}
                  >
                    <span className={`fb-ico${e.dir ? " d" : ok ? " f" : ""}`}>{e.dir ? "▸" : "▪"}</span>
                    <span className="fb-name">{e.name}</span>
                    <span className="fb-size">{fmtSize(e.size)}</span>
                    <span className="fb-time">{fmtTime(e.mtime)}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
        <div className="dialog-foot">
          <label className="fb-check">
            <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> All files
            {!showAll && hiddenCount > 0 && <span className="muted"> ({hiddenCount} hidden)</span>}
          </label>
          <label className="fb-check">
            <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> Hidden
          </label>
          <div className="spacer" />
          {saving ? (
            <>
              {confirmOverwrite ? <span className="small" style={{ color: "var(--st-orange)" }}>Replace the existing file?</span> : null}
              <input
                className="input"
                style={{ maxWidth: 260 }}
                value={name}
                onChange={(e) => (setName(e.target.value), setConfirmOverwrite(null))}
                onKeyDown={(e) => e.key === "Enter" && save()}
                placeholder="File name"
              />
              <button className="btn" onClick={() => finish(null)}>
                Cancel
              </button>
              <button className="btn primary" disabled={!name.trim()} onClick={save}>
                {confirmOverwrite ? "Replace" : "Save"}
              </button>
            </>
          ) : (
            <>
              <button className="btn" onClick={() => finish(null)}>
                Cancel
              </button>
              <button className="btn primary" disabled={!selEntry || (!selEntry.dir && !matches(selEntry))} onClick={() => selEntry && activate(selEntry)}>
                {selEntry?.dir ? "Open folder" : "Open"}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
