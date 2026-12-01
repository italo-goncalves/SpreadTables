import { marked } from "marked";

// Markdown from a board file may come from someone else: raw HTML is shown as text, and
// links and images may only point at web or mail addresses.
const SAFE_URL = /^(https?:|mailto:|#)/i;
const escapeHtml = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const renderer = new marked.Renderer();
renderer.html = (html: string) => escapeHtml(html);
const baseLink = renderer.link.bind(renderer);
renderer.link = (href: string | null, title: string | null, text: string) =>
  href && SAFE_URL.test(href.trim()) ? baseLink(href, title, text).replace("<a ", '<a target="_blank" rel="noreferrer noopener" ') : text;
const baseImage = renderer.image.bind(renderer);
renderer.image = (href: string | null, title: string | null, text: string) => (href && /^https?:/i.test(href.trim()) ? baseImage(href, title, text) : escapeHtml(text));

export function renderMarkdown(text: string): string {
  return marked.parse(text, { renderer, gfm: true, breaks: true, headerIds: false, mangle: false }) as string;
}
