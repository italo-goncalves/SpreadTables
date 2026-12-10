import { describe, expect, it } from "vitest";
import { renderMarkdown, safeHref } from "./markdown";

describe("renderMarkdown", () => {
  it("renders headings, lists, emphasis, code and tables", () => {
    const html = renderMarkdown("# Title\n\n* **bold** and `code`\n\n| a | b |\n|---|---|\n| 1 | 2 |");
    expect(html).toContain("<h1>Title</h1>");
    expect(html).toContain("<strong>bold</strong>");
    expect(html).toContain("<code>code</code>");
    expect(html).toContain("<table>");
  });

  it("shows raw HTML as text", () => {
    const html = renderMarkdown('<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">');
    expect(html).not.toContain("<script");
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;script&gt;");
  });

  it("drops unsafe link and image addresses but keeps the text", () => {
    const html = renderMarkdown("[click](javascript:alert(1)) ![pic](file:///c:/x.png)");
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("file:");
    expect(html).toContain("click");
    expect(html).toContain("pic");
  });

  it("keeps web links", () => {
    expect(renderMarkdown("[docs](https://example.org)")).toContain('href="https://example.org"');
  });
});

describe("safeHref", () => {
  it("allows web, mail and anchors only", () => {
    expect(safeHref("https://a.b")).toBe("https://a.b");
    expect(safeHref("mailto:x@y.z")).toBe("mailto:x@y.z");
    expect(safeHref("#top")).toBe("#top");
    expect(safeHref(" JavaScript:alert(1)")).toBeNull();
    expect(safeHref("data:text/html,hi")).toBeNull();
  });
});
