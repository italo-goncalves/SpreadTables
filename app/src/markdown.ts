// Markdown for note cards. Boards are shared files, so a note must never run code: raw
// HTML in the text is shown as text, and links and images keep only safe addresses.
import { marked } from "marked";

const escapeHtml = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");

/** Addresses a note may link to: web, mail and in-page anchors. */
export function safeHref(href: string | null | undefined): string | null {
  if (!href) return null;
  const h = href.trim();
  if (h.startsWith("#")) return h;
  return /^(https?:|mailto:)/i.test(h) ? h : null;
}

/** Image sources a note may show: web images and inline PNG/JPEG/GIF/WebP data. */
function safeSrc(src: string | null | undefined): string | null {
  if (!src) return null;
  const s = src.trim();
  return /^https?:/i.test(s) || /^data:image\/(png|jpe?g|gif|webp);/i.test(s) ? s : null;
}

const renderer = new marked.Renderer();
renderer.html = (html: string) => escapeHtml(html);
renderer.link = (href, title, text) => {
  const h = safeHref(href);
  if (!h) return text;
  const t = title ? ` title="${escapeHtml(title)}"` : "";
  return `<a href="${escapeHtml(h)}"${t} rel="noopener noreferrer">${text}</a>`;
};
renderer.image = (src, title, alt) => {
  const s = safeSrc(src);
  if (!s) return escapeHtml(alt ?? "");
  const t = title ? ` title="${escapeHtml(title)}"` : "";
  return `<img src="${escapeHtml(s)}" alt="${escapeHtml(alt ?? "")}"${t}>`;
};

export function renderMarkdown(text: string): string {
  return marked.parse(text ?? "", { renderer, gfm: true, breaks: false, headerIds: false, mangle: false }) as string;
}
