// A box of Markdown text that shows rendered. Double-click (or Enter while it has the focus)
// edits the source; clicking outside the box, or Esc, shows it rendered again. Used for the
// long description of board functions.
import { MouseEvent, useMemo, useState } from "react";
import { renderMarkdown } from "../markdown";

/** Rendered Markdown; links open outside the app, never inside its window. */
export function MarkdownView({ text, className }: { text: string; className?: string }) {
  const html = useMemo(() => renderMarkdown(text), [text]);
  return <div className={`md${className ? ` ${className}` : ""}`} onClick={openLinksOutside} dangerouslySetInnerHTML={{ __html: html }} />;
}

export function openLinksOutside(e: MouseEvent) {
  const a = (e.target as HTMLElement).closest("a");
  if (!a) return;
  e.preventDefault();
  const href = a.getAttribute("href");
  if (href && !href.startsWith("#")) window.open(href, "_blank", "noopener,noreferrer");
}

export function MarkdownNotes({ value, onChange, placeholder, label }: { value: string; onChange: (v: string) => void; placeholder: string; label: string }) {
  const [editing, setEditing] = useState(false);
  if (editing)
    return (
      <textarea
        className="input md-notes-edit"
        aria-label={label}
        autoFocus
        spellCheck
        value={value}
        placeholder={"# Heading\n\nMarkdown: **bold**, *italic*, lists, tables, links, `code`."}
        onChange={(e) => onChange(e.target.value)}
        onBlur={() => setEditing(false)}
        onKeyDown={(e) => {
          // Esc leaves the editor, not the dialog around it
          if (e.key === "Escape") {
            e.stopPropagation();
            e.preventDefault();
            setEditing(false);
          }
        }}
      />
    );
  return (
    <div
      className="md-notes"
      role="button"
      tabIndex={0}
      aria-label={`${label}: double-click or press Enter to edit`}
      title="Double-click to edit"
      onDoubleClick={() => setEditing(true)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === "F2") {
          e.preventDefault();
          e.stopPropagation();
          setEditing(true);
        }
      }}
    >
      {value.trim() ? <MarkdownView text={value} /> : <div className="muted small">{placeholder}</div>}
    </div>
  );
}
