import { describe, expect, it } from "vitest";
import fixture from "../../../kernel/tests/fixtures/formula_tokens.json";
import { lex, quoteBoard, quoteColumn } from "./lexer";

describe("lexer matches the kernel's shared fixture", () => {
  for (const c of fixture as { formula: string; tokens: string[][] }[]) {
    it(c.formula, () => {
      const got = lex(c.formula).map((t) => [t.kind, t.text, ...(t.error ? ["error"] : [])]);
      expect(got).toEqual(c.tokens);
    });
  }
});

describe("quoting", () => {
  it("columns double closing brackets", () => expect(quoteColumn("a[1]")).toBe("[a[1]]]"));
  it("board names go bare or braced", () => {
    expect(quoteBoard("preço")).toBe("preço");
    expect(quoteBoard("sales 2026")).toBe("{sales 2026}");
    expect(quoteBoard("a}b")).toBe("{a}}b}");
    expect(quoteBoard("and")).toBe("{and}");
    expect(quoteBoard("sum", new Set(["SUM"]))).toBe("{sum}");
  });
});
