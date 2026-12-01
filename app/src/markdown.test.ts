import { describe, expect, it } from "vitest";
import { renderMarkdown } from "./markdown";

describe("text card Markdown", () => {
  it("renders the usual formatting", () => {
    const html = renderMarkdown("# Title\n**bold** and `code`\n- a\n- b\n[site](https://example.org)");
    expect(html).toContain("<h1>Title</h1>");
    expect(html).toContain("<strong>bold</strong>");
    expect(html).toContain("<li>a</li>");
    expect(html).toContain('<a target="_blank" rel="noreferrer noopener" href="https://example.org">site</a>');
  });

  it("never lets a board file run script", () => {
    const html = renderMarkdown('<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[x](javascript:alert(1)) ![p](file:///etc/passwd)');
    expect(html).not.toContain("<script");
    expect(html).not.toContain("<img src=x");
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain("file:");
    expect(html).toContain("&lt;script&gt;");
  });
});
