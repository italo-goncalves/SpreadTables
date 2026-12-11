// The cell editor of a column whose validation rule lists allowed values: type to narrow
// the list, arrows to move, Enter or a click to choose. Typing something else is still
// possible (the kernel refuses it with a message).
import type { GridCell, ProvideEditorComponent, TextCell } from "@glideapps/glide-data-grid";
import { useMemo, useState } from "react";

export const ChoiceEditor: ProvideEditorComponent<GridCell> = ({ value, onChange, onFinishedEditing, initialValue }) => {
  const cell = value as TextCell & { allowed?: string[] };
  const [text, setText] = useState(initialValue ?? cell.data ?? "");
  const [idx, setIdx] = useState(0);
  const options = useMemo(() => {
    const q = text.trim().toLowerCase();
    const all = cell.allowed ?? [];
    return q && q !== String(cell.data ?? "").toLowerCase() ? all.filter((o) => o.toLowerCase().includes(q)) : all;
  }, [text, cell.allowed]);
  const finish = (v: string) => onFinishedEditing({ ...cell, data: v }, [0, 1]);
  return (
    <div className="choice-editor">
      <input
        autoFocus
        className="input"
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setIdx(0);
          onChange({ ...cell, data: e.target.value });
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            setIdx((i) => Math.min(options.length - 1, i + 1));
            e.preventDefault();
          } else if (e.key === "ArrowUp") {
            setIdx((i) => Math.max(0, i - 1));
            e.preventDefault();
          } else if (e.key === "Enter") {
            e.preventDefault();
            e.stopPropagation();
            finish(options[idx] ?? text);
          }
        }}
      />
      <div className="choice-list">
        {options.map((o, i) => (
          <div key={o} className={i === idx ? "on" : ""} onMouseDown={(e) => { e.preventDefault(); finish(o); }}>
            {o}
          </div>
        ))}
        {!options.length && <div className="muted">Not an allowed value</div>}
      </div>
    </div>
  );
};
