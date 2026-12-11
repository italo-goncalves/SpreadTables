"""SpreadTables formula language (SPEC section 7).

lex() -> tokens (also used for colouring; mirrored by app/src/formula/lexer.ts)
parse() -> AST with names           resolve() -> AST with ids (stored)
render() -> canonical text from AST with ids (current names)
compile_() -> (pandas code string, kind)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable

import numpy as np
import pandas as pd

from . import names as N
from . import helpers as H


class FormulaError(Exception):
    def __init__(self, message: str, start: int = 0, end: int = 0):
        super().__init__(message)
        self.message = message
        self.start = start
        self.end = end

    def to_json(self) -> dict:
        return {"message": self.message, "start": self.start, "end": self.end}


# =============================================================================
# Lexer
# =============================================================================

@dataclass
class Token:
    kind: str  # column board func keyword argname number string op punct error space
    text: str
    start: int
    end: int
    value: Any = None
    error: str | None = None

    def to_json(self) -> dict:
        d = {"kind": self.kind, "text": self.text, "start": self.start, "end": self.end}
        if self.error:
            d["error"] = self.error
        return d


_NUM_RE = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_IDENT_RE = re.compile(r"[^\W\d]\w*", re.UNICODE)
_OPS = ("<=", ">=", "<>", "??", "+", "-", "*", "/", "^", "%", "=", "<", ">", "&")
ARG_NAMES = {"by"}


def lex(src: str, *, keep_space: bool = False) -> list[Token]:
    toks: list[Token] = []
    i, n = 0, len(src)
    if src.startswith("="):
        toks.append(Token("punct", "=", 0, 1))
        i = 1
    while i < n:
        ch = src[i]
        if ch.isspace():
            j = i
            while j < n and src[j].isspace():
                j += 1
            if keep_space:
                toks.append(Token("space", src[i:j], i, j))
            i = j
            continue
        if ch == "[" or ch == "{":
            close = "]" if ch == "[" else "}"
            j = i + 1
            buf = []
            ok = False
            while j < n:
                if src[j] == close:
                    if j + 1 < n and src[j + 1] == close:
                        buf.append(close)
                        j += 2
                        continue
                    ok = True
                    j += 1
                    break
                buf.append(src[j])
                j += 1
            kind = "column" if ch == "[" else "board"
            if not ok:
                toks.append(Token(kind, src[i:j], i, j, "".join(buf), f"Missing closing “{close}”."))
            else:
                toks.append(Token(kind, src[i:j], i, j, "".join(buf)))
            i = j
            continue
        if ch == '"':
            j = i + 1
            buf = []
            ok = False
            while j < n:
                if src[j] == '"':
                    if j + 1 < n and src[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    ok = True
                    j += 1
                    break
                buf.append(src[j])
                j += 1
            toks.append(Token("string", src[i:j], i, j, "".join(buf), None if ok else "Missing closing quote."))
            i = j
            continue
        m = _NUM_RE.match(src, i)
        if m and (ch.isdigit() or ch == "."):
            text = m.group(0)
            v = float(text)
            if v.is_integer() and "." not in text and "e" not in text.lower():
                v = int(text)
            toks.append(Token("number", text, i, m.end(), v))
            i = m.end()
            continue
        m = _IDENT_RE.match(src, i)
        if m:
            word = m.group(0)
            j = m.end()
            k = j
            while k < n and src[k].isspace():
                k += 1
            nxt = src[k] if k < n else ""
            if word in N.KEYWORDS:
                toks.append(Token("keyword", word, i, j, word))
            elif word.lower() in N.KEYWORDS:
                toks.append(Token("keyword", word, i, j, word.lower(),
                                  f"Keywords are lowercase: write “{word.lower()}”."))
            elif nxt == "(":
                toks.append(Token("func", word, i, j, word.upper()))
            elif word in ARG_NAMES and nxt == "=" and src[k:k + 2] not in ("=<", "=>"):
                toks.append(Token("argname", word, i, j, word))
            else:
                toks.append(Token("board", word, i, j, word))
            i = j
            continue
        for op in _OPS:
            if src.startswith(op, i):
                toks.append(Token("op", op, i, i + len(op), op))
                i += len(op)
                break
        else:
            if ch in "(),@":
                toks.append(Token("punct", ch, i, i + 1, ch))
            else:
                toks.append(Token("error", ch, i, i + 1, None, f"Unexpected character “{ch}”."))
            i += 1
    return toks


# =============================================================================
# Parser (Pratt) -> AST with names
# =============================================================================

BINARY_PREC = {
    "??": 1, "or": 2, "and": 3,
    "=": 5, "<>": 5, "<": 5, "<=": 5, ">": 5, ">=": 5, "in": 5,
    "&": 6, "+": 7, "-": 7, "*": 8, "/": 8, "%": 8, "^": 10,
}
NOT_PREC = 4
NEG_PREC = 9


class _Parser:
    def __init__(self, src: str, custom: dict | None = None):
        self.src = src
        self.custom = custom or {}
        self.toks = [t for t in lex(src) if t.kind != "space"]
        if self.toks and self.toks[0].kind == "punct" and self.toks[0].text == "=" and self.toks[0].start == 0:
            self.toks = self.toks[1:]
        for t in self.toks:
            if t.error:
                raise FormulaError(t.error, t.start, t.end)
        self.i = 0

    def peek(self) -> Token | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self) -> Token:
        t = self.peek()
        if t is None:
            raise FormulaError("The formula ends too early.", len(self.src), len(self.src))
        self.i += 1
        return t

    def expect(self, text: str) -> Token:
        t = self.next()
        if t.text != text or t.kind not in ("punct", "op"):
            raise FormulaError(f"Expected “{text}”.", t.start, t.end)
        return t

    def parse(self) -> dict:
        if not self.toks:
            raise FormulaError("The formula is empty.", 0, 0)
        node = self.expr(0)
        t = self.peek()
        if t is not None:
            raise FormulaError(f"Unexpected “{t.text}”.", t.start, t.end)
        return node

    def expr(self, min_prec: int) -> dict:
        left = self.prefix()
        while True:
            t = self.peek()
            if t is None:
                break
            op = t.value if t.kind in ("op", "keyword") else None
            if op not in BINARY_PREC or (t.kind == "keyword" and op not in ("and", "or", "in")):
                break
            prec = BINARY_PREC[op]
            if prec < min_prec:
                break
            self.next()
            if op == "in":
                self.expect("(")
                items = [self.expr(0)]
                while self.peek() is not None and self.peek().text == ",":
                    self.next()
                    items.append(self.expr(0))
                self.expect(")")
                left = {"t": "in", "a": left, "items": items, "s": [left.get("s", [0])[0], self.toks[self.i - 1].end]}
                continue
            right = self.expr(prec + 1 if op != "^" else prec)
            left = {"t": "bin", "op": op, "a": left, "b": right, "s": [left["s"][0], right["s"][1]]}
        return left

    def prefix(self) -> dict:
        t = self.next()
        s = [t.start, t.end]
        if t.kind == "number":
            return {"t": "num", "v": t.value, "s": s}
        if t.kind == "string":
            return {"t": "str", "v": t.value, "s": s}
        if t.kind == "keyword":
            if t.value in ("true", "false"):
                return {"t": "bool", "v": t.value == "true", "s": s}
            if t.value == "na":
                return {"t": "na", "s": s}
            if t.value == "not":
                a = self.expr(NOT_PREC)
                return {"t": "un", "op": "not", "a": a, "s": [t.start, a["s"][1]]}
            raise FormulaError(f"Unexpected “{t.text}”.", t.start, t.end)
        if t.kind == "op" and t.value in ("-", "+"):
            a = self.expr(NEG_PREC)
            if t.value == "+":
                return a
            return {"t": "un", "op": "-", "a": a, "s": [t.start, a["s"][1]]}
        if t.kind == "column":
            return self.at({"t": "col", "name": N.normalize(t.value), "s": s})
        if t.kind == "board":
            nxt = self.peek()
            if nxt is not None and nxt.kind == "column" and nxt.start == t.end:
                self.next()
                return self.at({"t": "tcol", "cardname": N.normalize(t.value), "name": N.normalize(nxt.value),
                                "s": [t.start, nxt.end]})
            return {"t": "val", "name": N.normalize(t.value), "s": s}
        if t.kind == "func":
            self.expect("(")
            args: list[dict] = []
            kw: dict[str, dict] = {}
            if self.peek() is not None and self.peek().text == ")":
                self.next()
            else:
                while True:
                    a = self.peek()
                    if a is not None and a.kind == "argname":
                        self.next()
                        self.expect("=")
                        kw[a.value] = self.expr(0)
                    else:
                        if kw:
                            raise FormulaError("Positional arguments must come before named ones.", a.start if a else 0, a.end if a else 0)
                        args.append(self.expr(0))
                    sep = self.next()
                    if sep.text == ")":
                        break
                    if sep.text != ",":
                        raise FormulaError("Expected “,” or “)”.", sep.start, sep.end)
            end = self.toks[self.i - 1].end
            if t.value not in FUNCTIONS and t.value in self.custom:
                u = self.custom[t.value]
                if kw:
                    raise FormulaError(f"{t.value} has no named arguments.", t.start, end)
                want = len(u["params"])
                if len(args) != want:
                    names = ", ".join(p["name"] for p in u["params"])
                    raise FormulaError(f"{t.value} takes {want} argument{'s' if want != 1 else ''} ({names}).",
                                       t.start, end)
                return {"t": "ucall", "fid": u["id"], "f": t.value, "args": args, "kw": {}, "s": [t.start, end]}
            if t.value not in FUNCTIONS:
                raise FormulaError(f"Unknown function {t.value}.", t.start, t.end)
            spec = FUNCTIONS[t.value]
            if not (spec[0] <= len(args) <= spec[1]):
                lo, hi = spec[0], spec[1]
                want = f"{lo}" if lo == hi else (f"{lo} to {hi}" if hi < 99 else f"at least {lo}")
                raise FormulaError(f"{t.value} takes {want} argument{'s' if hi != 1 else ''}.", t.start, end)
            for kname in kw:
                if kname not in spec[3]:
                    raise FormulaError(f"{t.value} has no argument “{kname}”.", t.start, end)
            return {"t": "call", "f": t.value, "args": args, "kw": kw, "s": [t.start, end]}
        if t.kind == "punct" and t.text == "(":
            inner = self.expr(0)
            self.expect(")")
            return {"t": "paren", "a": inner, "s": [t.start, self.toks[self.i - 1].end]}
        raise FormulaError(f"Unexpected “{t.text}”.", t.start, t.end)


    def at_key(self) -> tuple[Any, dict | None, int]:
        """What follows “@”: (literal row name, expression, end)."""
        t = self.next()
        if t.kind == "number":
            return t.value, None, t.end
        if t.kind in ("string", "board"):
            return (N.normalize(t.value) if t.kind == "board" else t.value), None, t.end
        if t.kind == "op" and t.value == "-":
            u = self.next()
            if u.kind == "number":
                return -u.value, None, u.end
            t = u
        if t.kind == "punct" and t.text == "(":
            inner = self.expr(0)
            close = self.expect(")")
            return None, inner, close.end
        raise FormulaError("After @ write a row name, a number, or an expression in parentheses.", t.start, t.end)

    def at(self, ref: dict) -> dict:
        """`[column]@row`: one cell of a calc table, by row name."""
        nxt = self.peek()
        if nxt is None or nxt.kind != "punct" or nxt.text != "@":
            return ref
        self.next()
        key, expr, end = self.at_key()
        node = {"t": "at", "a": ref, "s": [ref["s"][0], end]}
        if expr is not None:
            node["b"] = expr
        else:
            node["key"] = key
        return node


def parse(src: str, custom: dict | None = None) -> dict:
    """`custom`: the board's own functions, NAME -> {"id", "params": [{"name", ...}]}."""
    return _Parser(src, custom).parse()


# =============================================================================
# Resolution: names -> ids, and back
# =============================================================================

@dataclass
class Scope:
    """What a formula can see.

    cols: name -> col id of the current table (None for calc values)
    board: callable(name) -> ("table", card_id) | ("value", card_id, value_id) | None
    table_cols: callable(card_id) -> {name: col_id}
    """
    cols: dict[str, str] | None
    board: Callable[[str], tuple | None]
    table_cols: Callable[[str], dict[str, str]]
    function_body: bool = False   # the body of a custom function: [name] are its variables
    own_card: str | None = None   # the table the formula belongs to
    own: tuple[str, str] | None = None   # (name, id) of the formula's own column, for PREV ("" name: any)
    rows: Callable[[str], list[tuple[int, Any]] | None] = lambda card: None   # calc table: [(label, row name)]


def _find(d: dict[str, str], name: str) -> str | None:
    if name in d:
        return d[name]
    key = N.fold(name)
    for k, v in d.items():
        if N.fold(k) == key:
            return v
    return None


def _same_key(a: Any, b: Any) -> bool:
    """Row names match exactly, except that text ignores case and numbers ignore their type."""
    if a is None or b is None:
        return False
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float, np.integer, np.floating)) and isinstance(b, (int, float, np.integer, np.floating)):
        return float(a) == float(b)
    return N.fold(str(a)) == N.fold(str(b))


def find_row(rows: list[tuple[int, Any]], key: Any) -> int | None:
    for label, name in rows:
        if _same_key(name, key):
            return label
    if isinstance(key, str):   # a number written in braces: {2025}
        try:
            num = float(key)
        except ValueError:
            return None
        for label, name in rows:
            if _same_key(name, num):
                return label
    return None


def resolve(ast: dict, scope: Scope) -> dict:
    def go(n: dict) -> dict:
        t = n["t"]
        if t == "at":
            if scope.function_body:
                raise FormulaError("A function cannot refer to cells of a calc table; pass them to it.", *n["s"])
            ref = go(n["a"])
            card = scope.own_card if ref["t"] == "col" else ref["card"]
            rows = scope.rows(card) if card else None
            if rows is None:
                what = "This table" if ref["t"] == "col" else f"“{ref['cardname']}”"
                raise FormulaError(f"{what} is not a calc table: only calc tables have row names to use after @.",
                                   *n["s"])
            out = {**n, "a": ref, "card": card}
            if "b" in n:
                out["b"] = go(n["b"])
            else:
                label = find_row(rows, n["key"])
                if label is None:
                    raise FormulaError(f"No row called “{n['key']}” here.", *n["s"])
                out["row"] = label
            return out
        if t == "call" and n["f"] == "PREV":
            first = n["args"][0] if n["args"] else None
            if first is None or first["t"] != "col":
                raise FormulaError("PREV takes the formula's own column first, for example PREV([balance], 0).",
                                   *n["s"])
            if scope.own is None:
                raise FormulaError("PREV only works in a formula column (or a calc table cell), naming its own "
                                   "column.", *n["s"])
            if scope.own[0] and N.fold(first["name"]) != N.fold(scope.own[0]):
                raise FormulaError(f"PREV can only name the column its formula is in: "
                                   f"{N.quote_column(scope.own[0])}. Use LAG for other columns.", *first["s"])
            return {**n, "args": [{**first, "id": scope.own[1]}] + [go(x) for x in n["args"][1:]],
                    "kw": {k: go(v) for k, v in n["kw"].items()}}
        if t == "col":
            if scope.cols is None:
                raise FormulaError("Calc values have no own columns: write table[column].", *n["s"])
            cid = _find(scope.cols, n["name"])
            if cid is None:
                if scope.function_body:
                    raise FormulaError(f"“{n['name']}” is not a variable of this function.", *n["s"])
                raise FormulaError(f"No column “{n['name']}” here.", *n["s"])
            return {**n, "id": cid}
        if scope.function_body and t in ("tcol", "val"):
            raise FormulaError("A function can only use its own variables, written in brackets like [t]. "
                               "Pass table columns or values to it when you use it.", *n["s"])
        if t == "tcol":
            ref = scope.board(n["cardname"])
            if ref is None or ref[0] != "table":
                raise FormulaError(f"No table called “{n['cardname']}”.", *n["s"])
            cid = _find(scope.table_cols(ref[1]), n["name"])
            if cid is None:
                raise FormulaError(f"Table “{n['cardname']}” has no column “{n['name']}”.", *n["s"])
            return {**n, "card": ref[1], "id": cid}
        if t == "val":
            ref = scope.board(n["name"])
            if ref is None:
                raise FormulaError(f"Nothing called “{n['name']}” on the board.", *n["s"])
            if ref[0] != "value":
                raise FormulaError(f"“{n['name']}” is a table; write {n['name']}[column].", *n["s"])
            return {**n, "card": ref[1], "vid": ref[2]}
        out = dict(n)
        for k in ("a", "b"):
            if k in n:
                out[k] = go(n[k])
        if "items" in n:
            out["items"] = [go(x) for x in n["items"]]
        if "args" in n:
            out["args"] = [go(x) for x in n["args"]]
            out["kw"] = {k: go(v) for k, v in n["kw"].items()}
        return out
    return go(ast)


def references(ast: dict) -> tuple[set[str], set[str], set[tuple[str, str]]]:
    """(own column ids, other card ids, calc value refs (card, vid))."""
    cols: set[str] = set()
    cards: set[str] = set()
    vals: set[tuple[str, str]] = set()

    def go(n: dict):
        t = n["t"]
        if t == "col":
            cols.add(n["id"])
        elif t == "tcol":
            cards.add(n["card"])
        elif t == "val":
            cards.add(n["card"])
            vals.add((n["card"], n["vid"]))
        for k in ("a", "b"):
            if k in n:
                go(n[k])
        for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
            go(x)
    go(ast)
    return cols, cards, vals


def reference_details(ast: dict) -> tuple[set[str], set[tuple[str, str]], set[tuple[str, str]]]:
    """(own column ids, (card, column id) of other tables, (card, value id))."""
    own: set[str] = set()
    tcols: set[tuple[str, str]] = set()
    vals: set[tuple[str, str]] = set()

    def go(n: dict):
        t = n["t"]
        if t == "col":
            own.add(n["id"])
        elif t == "tcol":
            tcols.add((n["card"], n["id"]))
        elif t == "val":
            vals.add((n["card"], n["vid"]))
        for k in ("a", "b"):
            if k in n:
                go(n[k])
        for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
            go(x)
    go(ast)
    return own, tcols, vals


def row_refs(ast: dict | None) -> set[tuple[str, int]]:
    """(calc table card id, row label) of every row named literally after @."""
    out: set[tuple[str, int]] = set()

    def go(n: dict):
        if n["t"] == "at" and "row" in n:
            out.add((n["card"], n["row"]))
        for k in ("a", "b"):
            if k in n:
                go(n[k])
        for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
            go(x)
    if ast:
        go(ast)
    return out


def has_call(ast: dict | None, name: str) -> bool:
    found = False

    def go(n: dict):
        nonlocal found
        if n["t"] == "call" and n["f"] == name:
            found = True
        for k in ("a", "b"):
            if k in n:
                go(n[k])
        for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
            go(x)
    if ast:
        go(ast)
    return found


def function_refs(ast: dict | None) -> set[str]:
    """Ids of the custom functions an AST calls directly."""
    out: set[str] = set()

    def go(n: dict):
        if n["t"] == "ucall":
            out.add(n["fid"])
        for k in ("a", "b"):
            if k in n:
                go(n[k])
        for x in n.get("items", []) + n.get("args", []) + list(n.get("kw", {}).values()):
            go(x)
    if ast:
        go(ast)
    return out


@dataclass
class Namer:
    """Current names, for rendering and compiling resolved ASTs."""
    col: Callable[[str], str]                 # own col id -> name
    card: Callable[[str], str]                # card id -> board name
    tcol: Callable[[str, str], str]           # (card id, col id) -> name
    value: Callable[[str, str], str]          # (card id, value id) -> board name
    pyname: Callable[[str], str] = lambda c: c                 # card id -> python var
    pyvalue: Callable[[str, str], str] = lambda c, v: v        # value -> python var
    func: Callable[[str], str] = lambda fid: fid               # custom function id -> NAME
    fdef: Callable[[str], dict | None] = lambda fid: None      # custom function id -> definition
    coltype: Callable[[str | None, str], str | None] = lambda card, col: None  # column kind, if known
    rowname: Callable[[str, int], Any] = lambda card, label: None   # calc table row label -> row name
    rowcol: Callable[[str], str | None] = lambda card: None          # calc table -> its row-name column


_RENDER_PREC = {**BINARY_PREC}


def render(ast: dict, namer: Namer) -> str:
    fnames = set(FUNCTIONS)

    def go(n: dict, parent: int = 0) -> str:
        t = n["t"]
        if t == "num":
            v = n["v"]
            return repr(v) if isinstance(v, float) else str(v)
        if t == "str":
            return '"' + n["v"].replace('"', '""') + '"'
        if t == "bool":
            return "true" if n["v"] else "false"
        if t == "na":
            return "na"
        if t == "col":
            return N.quote_column(namer.col(n["id"]) if "id" in n else n["name"])
        if t == "tcol":
            card = namer.card(n["card"]) if "card" in n else n["cardname"]
            col = namer.tcol(n["card"], n["id"]) if "id" in n else n["name"]
            return N.quote_board(card, fnames) + N.quote_column(col)
        if t == "val":
            return N.quote_board(namer.value(n["card"], n["vid"]) if "vid" in n else n["name"], fnames)
        if t == "at":
            if "b" in n:
                return go(n["a"]) + "@(" + go(n["b"]) + ")"
            key = namer.rowname(n["card"], n["row"]) if "row" in n else None
            if key is None:
                key = n.get("key")
            return go(n["a"]) + "@" + _render_key(key, fnames)
        if t == "paren":
            return "(" + go(n["a"]) + ")"
        if t == "un":
            if n["op"] == "not":
                s = "not " + go(n["a"], NOT_PREC)
                return f"({s})" if parent > NOT_PREC else s
            s = "-" + go(n["a"], NEG_PREC)
            return f"({s})" if parent > NEG_PREC else s
        if t == "bin":
            p = BINARY_PREC[n["op"]]
            right_p = p if n["op"] == "^" else p + 1
            left_p = p + 1 if n["op"] == "^" else p
            s = f"{go(n['a'], left_p)} {n['op']} {go(n['b'], right_p)}"
            return f"({s})" if parent > p else s
        if t == "in":
            s = go(n["a"], 6) + " in (" + ", ".join(go(x) for x in n["items"]) + ")"
            return f"({s})" if parent > 5 else s
        if t == "call":
            parts = [go(a) for a in n["args"]] + [f"{k}={go(v)}" for k, v in n["kw"].items()]
            return f"{n['f']}(" + ", ".join(parts) + ")"
        if t == "ucall":
            return f"{namer.func(n['fid'])}(" + ", ".join(go(a) for a in n["args"]) + ")"
        raise ValueError(t)
    return "=" + go(ast)


def _render_key(key: Any, fnames) -> str:
    if isinstance(key, (bool, np.bool_)):
        return '"' + str(key) + '"'
    if isinstance(key, (int, np.integer)):
        return str(int(key))
    if isinstance(key, (float, np.floating)):
        f = float(key)
        return str(int(f)) if f.is_integer() else repr(f)
    return N.quote_board(str(key), fnames)


# =============================================================================
# Compiler -> pandas code
# =============================================================================
# kinds: "s" = series aligned with the current table, "c" = scalar, "o:<card>" = series of another table

def _is_series(k: str) -> bool:
    return k == "s" or k.startswith("o:")


@dataclass
class _C:
    namer: Namer
    has_table: bool
    df: str = "df"
    uses: set[str] = field(default_factory=set)
    params: dict[str, tuple[str, str]] | None = None   # inside a custom function: var id -> (code, kind)
    depth: int = 0
    # "vector": whole columns at once. "row": one row at a time inside scan() (PREV), with the
    # row number `i`. "cell": one cell of a calc table on the board, row label `_r`.
    # "rowx": one cell of a calc table in the exported script, row label `label`.
    mode: str = "vector"
    own_card: str | None = None
    series: int = 0                     # > 0 inside the arguments of an aggregate or window function
    hoist: list = field(default_factory=list)    # row mode: [(variable, code)] computed once before the loop
    prev: dict = field(default_factory=dict)     # row mode: {"start": code, "by": code}
    label: int | None = None            # rowx mode
    random: tuple[str, str] | None = None   # in a Sample table: (generator variable, number of rows)
    prev_label: Callable[[int, str | None], int | None] | None = None   # rowx mode: the row before

    def hoisted(self, code: str) -> str:
        var = f"_h{len(self.hoist)}"
        self.hoist.append((var, code))
        return var

    def scalar_rows(self) -> bool:
        return self.mode != "vector" and self.series == 0

    def merge(self, kinds: list[str], n: dict) -> str:
        series = {k for k in kinds if _is_series(k)}
        if len(series) > 1:
            raise FormulaError("Columns of another table can only be used inside an aggregate "
                               "(such as SUM) or LOOKUP, or as a single value when that table has one row.",
                               *n["s"])
        return series.pop() if series else "c"

    @staticmethod
    def unify(args: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """Columns of another table used next to this table's columns (or next to a third
        table's) stand for a single value: the table must have exactly one row, like a table
        of parameters. Checked when the formula runs."""
        series = {k for _, k in args if _is_series(k)}
        if len(series) <= 1:
            return args
        keep = "s" if "s" in series else None
        return [(f"single_value({code})", "c") if k.startswith("o:") and k != keep else (code, k)
                for code, k in args]


def compile_(ast: dict, namer: Namer, *, has_table: bool = True, df: str = "df",
             random: tuple[str, str] | None = None) -> tuple[str, str]:
    """`random`: (generator variable, row count) in a Sample table, where draws are allowed."""
    if has_call(ast, "PREV"):
        return _compile_scan(ast, namer, df), "s"
    c = _C(namer, has_table, df, random=random)
    code, kind = _comp(ast, c)
    if kind.startswith("o:"):
        # a whole formula that is one column of another table: a single value (one-row table)
        code, kind = f"single_value({code})", "c"
    return code, kind


def _compile_scan(ast: dict, namer: Namer, df: str) -> str:
    """A formula column using PREV: a loop over the rows (helpers.scan), each row seeing the
    value computed for the row before."""
    c = _C(namer, True, df, mode="row")
    expr, kind = _comp(ast, c)
    if _is_series(kind):
        raise FormulaError("This formula does not give one value per row.", *ast["s"])
    inner = (f"scan(len({df}), lambda i, prev: {expr}, lambda i: {c.prev['start']}, {c.prev.get('by') or 'None'}, "
             f"{df}.index)")
    if not c.hoist:
        return inner
    names = ", ".join(v for v, _ in c.hoist)
    vals = ", ".join(code for _, code in c.hoist)
    return f"(lambda {names}: {inner})({vals})"


def compile_cell(ast: dict, namer: Namer, own_card: str) -> str:
    """One cell of a calc table on the board: `_r` is its row label; `_cell`, `_column`,
    `_at`, `_prev` and `_pick` come from the calc table's evaluator."""
    c = _C(namer, True, "_df", mode="cell", own_card=own_card)
    code, kind = _comp(ast, c)
    if kind == "s":
        return f"_pick({code}, _r)"
    if kind.startswith("o:"):
        return f"single_value({code})"
    return code


def compile_rowx(ast: dict, namer: Namer, df: str, own_card: str, label: int,
                 prev_label: Callable[[int, str | None], int | None]) -> str:
    """One cell of a calc table in the exported script (row label `label`)."""
    c = _C(namer, True, df, mode="rowx", own_card=own_card, label=label, prev_label=prev_label)
    code, kind = _comp(ast, c)
    if kind == "s":
        return f"({code}).at[{label!r}]"
    if kind.startswith("o:"):
        return f"single_value({code})"
    return code


PARAM_KINDS = ("number", "text", "bool", "date", "any")
_KIND_WORD = {"number": "a number", "text": "text", "bool": "true/false", "date": "a date"}


def _static_kind(n: dict, namer: Namer) -> str | None:
    """number / text / bool / date when it is known before running, else None."""
    t = n["t"]
    if t == "num":
        return "number"
    if t == "str":
        return "text"
    if t == "bool":
        return "bool"
    if t == "paren":
        return _static_kind(n["a"], namer)
    k = None
    if t == "col":
        k = namer.coltype(None, n["id"])
    elif t == "tcol":
        k = namer.coltype(n["card"], n["id"])
    return {"int": "number", "float": "number", "text": "text", "bool": "bool", "date": "date"}.get(k or "")


def _ucall(n: dict, c: _C) -> tuple[str, str]:
    fd = c.namer.fdef(n["fid"])
    if fd is None:
        raise FormulaError(f"The function {n.get('f', '')} no longer exists.", *n["s"])
    name = fd["name"]
    if fd.get("error"):
        raise FormulaError(f"{name} has an error: {fd['error']}", *n["s"])
    params = fd["params"]
    if len(n["args"]) != len(params):
        names = ", ".join(p["name"] for p in params)
        raise FormulaError(f"{name} takes {len(params)} argument{'s' if len(params) != 1 else ''} ({names}).",
                           *n["s"])
    if c.depth > 24:
        raise FormulaError(f"{name} calls itself too deeply.", *n["s"])
    for p, a in zip(params, n["args"]):
        want = p.get("kind", "any")
        got = _static_kind(a, c.namer)
        if want != "any" and got is not None and got != want and not (want == "number" and got == "bool"):
            raise FormulaError(f"{name}: “{p['name']}” takes {_KIND_WORD[want]}, but it was given "
                               f"{_KIND_WORD[got]}.", *a["s"])
    args = c.unify([_comp(a, c) for a in n["args"]])
    sub = replace(c, params={p["id"]: a for p, a in zip(params, args)}, depth=c.depth + 1)
    code, kind = _comp(fd["ast"], sub)
    return f"({code})", kind


def compile_function_body(ast: dict, params: list[dict], namer: Namer) -> None:
    """Check a custom function body by compiling it with every variable as a column."""
    c = _C(namer, True, "df", params={p["id"]: (N.python_identifier(p["name"], {"df", "pd", "np"}), "s")
                                      for p in params})
    _comp(ast, c)


def _lit(v) -> str:
    if isinstance(v, float) and math.isinf(v):
        return "np.inf"
    return repr(v)


def _comp(n: dict, c: _C) -> tuple[str, str]:
    t = n["t"]
    if t == "num":
        return _lit(n["v"]), "c"
    if t == "str":
        return repr(n["v"]), "c"
    if t == "bool":
        return ("True" if n["v"] else "False"), "c"
    if t == "na":
        return "pd.NA", "c"
    if t == "col":
        if c.params is not None:
            if n["id"] not in c.params:
                raise FormulaError("Unknown variable.", *n["s"])
            code, k = c.params[n["id"]]
            return f"({code})" if not code.isidentifier() else code, k
        return _own_col(n["id"], c)
    if t == "tcol":
        if c.mode in ("cell", "rowx") and n["card"] == c.own_card:
            return _own_col(n["id"], c)
        code = f"{c.namer.pyname(n['card'])}[{c.namer.tcol(n['card'], n['id'])!r}]"
        if c.scalar_rows():
            code = f"single_value({code})"
            return (c.hoisted(code) if c.mode == "row" else code), "c"
        return code, f"o:{n['card']}"
    if t == "at":
        return _at(n, c)
    if t == "val":
        return c.namer.pyvalue(n["card"], n["vid"]), "c"
    if t == "paren":
        code, k = _comp(n["a"], c)
        return f"({code})", k
    if t == "un":
        code, k = _comp(n["a"], c)
        if n["op"] == "-":
            return f"-{code}", k
        return (f"~({code})", k) if _is_series(k) else (f"(not {code})", k)
    if t == "in":
        a, k = _comp(n["a"], c)
        items = []
        for x in n["items"]:
            code, kx = _comp(x, c)
            if _is_series(kx):
                raise FormulaError("The list after “in” must hold single values.", *x["s"])
            items.append(code)
        lst = "[" + ", ".join(items) + "]"
        return (f"{a}.isin({lst})", k) if _is_series(k) else (f"({a} in {lst})", k)
    if t == "ucall":
        return _ucall(n, c)
    if t == "bin":
        (a, ka), (b, kb) = c.unify([_comp(n["a"], c), _comp(n["b"], c)])
        k = c.merge([ka, kb], n)
        op = n["op"]
        if op == "??":
            if _is_series(ka):
                return f"{a}.fillna({b})", k
            if _is_series(kb):
                raise FormulaError("The left side of ?? must be a column when the right side is.", *n["s"])
            return f"({b} if pd.isna({a}) else {a})", k
        if op in ("and", "or"):
            sym = "&" if op == "and" else "|"
            if k == "c":
                return f"({a} {op} {b})", k
            return f"({a} {sym} {b})", k
        if op == "&":
            sa = f"{a}.astype('str')" if _is_series(ka) else f"str({a})"
            sb = f"{b}.astype('str')" if _is_series(kb) else f"str({b})"
            return f"({sa} + {sb})", k
        pyop = {"=": "==", "<>": "!=", "^": "**"}.get(op, op)
        return f"({a} {pyop} {b})", k
    if t == "call":
        spec = FUNCTIONS[n["f"]]
        lo, hi = spec[0], spec[1]
        if not (lo <= len(n["args"]) <= hi):
            want = f"{lo}" if lo == hi else (f"{lo} to {hi}" if hi < 99 else f"at least {lo}")
            raise FormulaError(f"{n['f']} takes {want} argument{'s' if hi != 1 else ''}.", *n["s"])
        for kname in n["kw"]:
            if kname not in spec[3]:
                raise FormulaError(f"{n['f']} has no argument “{kname}”.", *n["s"])
        if n["f"] == "PREV":
            return _prev(c, n, None, None)
        if takes_columns(n) and c.scalar_rows():
            # whole columns inside, one value for this row outside
            c.series += 1
            try:
                args = [_comp(a, c) for a in n["args"]]
                kw = {k: _comp(v, c) for k, v in n["kw"].items()}
                code, kind = spec[2](c, n, args, kw)
            finally:
                c.series -= 1
            if c.mode == "row":
                if _is_series(kind):
                    arr = "(" + code + ").to_numpy(dtype='object')"
                    return f"{c.hoisted(arr)}[i]", "c"
                return c.hoisted(code), "c"
            if c.mode == "rowx" and _is_series(kind):
                return f"({code}).at[{c.label!r}]", "c"
            if c.mode == "cell" and _is_series(kind):
                return f"_pick({code}, _r)", "c"
            return code, kind
        args = [_comp(a, c) for a in n["args"]]
        if spec[4] in ("math", "logic", "text", "date", "distribution", "random"):
            args = c.unify(args)
        kw = {k: _comp(v, c) for k, v in n["kw"].items()}
        return spec[2](c, n, args, kw)
    raise FormulaError(f"Cannot compile {t}.", *n.get("s", (0, 0)))


def takes_columns(n: dict) -> bool:
    """A call whose arguments are whole columns (SUM([x])), not values of one row; MIN and MAX
    of several arguments work value by value."""
    if n["t"] != "call" or n["f"] not in FUNCTIONS:
        return False
    if n["f"] in ("MIN", "MAX") and len(n["args"]) > 1:
        return False
    return FUNCTIONS[n["f"]][4] in ("aggregate", "window", "lookup") and n["f"] != "PREV"


def _own_col(colid: str, c: _C) -> tuple[str, str]:
    """A column of the formula's own table: the whole column, or this row's value."""
    if c.mode == "cell":
        return (f"_cell(_r, {colid!r})", "c") if c.series == 0 else (f"_column({colid!r})", "s")
    name = c.namer.col(colid)
    if c.mode == "rowx" and c.series == 0:
        return _rowx_cell(c, c.label, name), "c"
    if c.mode == "row" and c.series == 0:
        arr = f"{c.df}[{name!r}]" + ".to_numpy(dtype='object')"
        return f"{c.hoisted(arr)}[i]", "c"
    return f"{c.df}[{name!r}]", "s"


def _at(n: dict, c: _C) -> tuple[str, str]:
    """`[column]@row`: one cell of a calc table."""
    ref = n["a"]
    card = n["card"]
    own = ref["t"] == "col" or card == c.own_card
    if own and c.mode == "cell":
        if "row" in n:
            return f"_cell({n['row']!r}, {ref['id']!r})", "c"
        key, kk = _comp(n["b"], c)
        if _is_series(kk):
            raise FormulaError("In a calc table, the row after @ must be a single value.", *n["b"]["s"])
        return f"_at({ref['id']!r}, {key})", "c"
    if ref["t"] == "col" or (own and c.mode == "rowx"):
        table, colname = c.df, c.namer.col(ref["id"])
    else:
        table, colname = c.namer.pyname(card), c.namer.tcol(card, ref["id"])
    if "row" in n:
        if own and c.mode == "rowx":
            return _rowx_cell(c, n["row"], colname), "c"
        key = c.namer.rowname(card, n["row"])
        if key is None:
            return f"{table}.at[{n['row']!r}, {colname!r}]", "c"
        return f"cell({table}, {c.namer.rowcol(card)!r}, {_lit(_py(key))}, {colname!r})", "c"
    key, kk = _comp(n["b"], c)
    return f"cell({table}, {c.namer.rowcol(card)!r}, {key}, {colname!r})", (kk if _is_series(kk) else "c")


def _py(v: Any) -> Any:
    """A row name as a plain Python value for generated code."""
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _prev(c: _C, n: dict, args, kw) -> tuple[str, str]:
    """PREV([own column], start, by=[group]): the value of this column in the row before."""
    colid = n["args"][0]["id"]
    if c.series > 0:
        raise FormulaError("PREV cannot be used inside an aggregate or window function.", *n["s"])
    if c.mode == "vector":
        raise FormulaError("PREV only works in a formula column, naming its own column.", *n["s"])
    start_node = n["args"][1]
    by_node = n["kw"].get("by")
    if by_node is not None and by_node["t"] != "col":
        raise FormulaError("by= in PREV takes a column of this table, for example by=[group].", *by_node["s"])
    if c.mode == "row":
        shape = (_shape(start_node), _shape(by_node))
        if c.prev:
            if c.prev["shape"] != shape:
                raise FormulaError("Every PREV in a formula must have the same start and by=.", *n["s"])
            return "prev", "c"
        start, _ks = _comp(start_node, c)
        by = None
        if by_node is not None:
            by = f"{c.df}[{c.namer.col(by_node['id'])!r}].to_numpy(dtype='object')"
        c.prev = {"start": start, "by": by, "shape": shape}
        return "prev", "c"
    if c.mode == "cell":
        start, _ = _comp(start_node, c)
        by = repr(by_node["id"]) if by_node is not None else "None"
        return f"_prev(_r, {colid!r}, lambda: {start}, {by})", "c"
    # rowx: the row before is known when the script is written
    before = c.prev_label(c.label, by_node["id"] if by_node is not None else None)
    if before is None:
        return _comp(start_node, c)
    return _rowx_cell(c, before, c.namer.col(colid)), "c"


def _shape(n: dict | None) -> str:
    """An AST without its text positions, to compare two formulas."""
    def strip(x):
        if isinstance(x, dict):
            return {k: strip(v) for k, v in x.items() if k != "s"}
        if isinstance(x, list):
            return [strip(v) for v in x]
        return x
    return repr(strip(n))


def _rowx_cell(c: _C, label: int, colname: str) -> str:
    """A cell of the calc table being exported: by row name when the row has one."""
    key = c.namer.rowname(c.own_card, label)
    if key is None:
        return f"{c.df}.at[{label!r}, {colname!r}]"
    return f"cell({c.df}, {c.namer.rowcol(c.own_card)!r}, {_lit(_py(key))}, {colname!r})"


# ---- function implementations ---------------------------------------------------

def _np1(fn: str):
    def f(c, n, args, kw):
        (a, k), = args
        return f"np.{fn}({a})", k
    return f


def _round(c, n, args, kw):
    a, k = args[0]
    d = args[1][0] if len(args) > 1 else "0"
    return (f"{a}.round({d})", k) if _is_series(k) else (f"round({a}, {d})", k)


def _log(c, n, args, kw):
    a, k = args[0]
    if len(args) == 1:
        return f"np.log10({a})", k
    return f"(np.log({a}) / np.log({args[1][0]}))", c.merge([k, args[1][1]], n)


def _binop(sym: str):
    def f(c, n, args, kw):
        (a, ka), (b, kb) = args
        return f"({a} {sym} {b})", c.merge([ka, kb], n)
    return f


def _clip(c, n, args, kw):
    (a, k), (lo, _), (hi, _) = args
    return (f"{a}.clip({lo}, {hi})", k) if _is_series(k) else (f"min(max({a}, {lo}), {hi})", k)


def _if(c, n, args, kw):
    (cond, kc), (a, ka), (b, kb) = args
    k = c.merge([kc, ka, kb], n)
    if k == "c":
        if c.mode != "vector":
            return f"({a} if is_true({cond}) else {b})", k
        return f"({a} if {cond} else {b})", k
    idx = f"{c.df}.index" if k == "s" else f"{c.namer.pyname(k[2:])}.index"
    cnd = f"{cond}.fillna(False).astype(bool)" if _is_series(kc) else cond
    return f"pd.Series(np.where({cnd}, {a}, {b}), index={idx})", k


def _ifs(c, n, args, kw):
    pairs = args[: len(args) - len(args) % 2]
    default = args[-1][0] if len(args) % 2 else "None"
    k = c.merge([x[1] for x in args], n)
    conds = ", ".join(f"{x[0]}.fillna(False).astype(bool)" if _is_series(x[1]) else x[0] for x in pairs[0::2])
    vals = ", ".join(x[0] for x in pairs[1::2])
    if k == "c":
        chain = default
        for (cc, _), (v, _) in reversed(list(zip(pairs[0::2], pairs[1::2]))):
            chain = f"({v} if is_true({cc}) else {chain})" if c.mode != "vector" else f"({v} if {cc} else {chain})"
        return chain, k
    idx = f"{c.df}.index" if k == "s" else f"{c.namer.pyname(k[2:])}.index"
    return f"pd.Series(np.select([{conds}], [{vals}], default={default}), index={idx})", k


def _isna(c, n, args, kw):
    (a, k), = args
    return (f"{a}.isna()", k) if _is_series(k) else (f"pd.isna({a})", k)


def _coalesce(c, n, args, kw):
    a, k = args[0]
    if not _is_series(k):
        raise FormulaError("COALESCE needs a column as its first argument.", *n["s"])
    for b, kb in args[1:]:
        a = f"{a}.fillna({b})"
    return a, c.merge([x[1] for x in args], n)


def _between(c, n, args, kw):
    (a, k), (lo, _), (hi, _) = args
    return (f"{a}.between({lo}, {hi})", k) if _is_series(k) else (f"({lo} <= {a} <= {hi})", k)


def _str_method(series_tpl: str, scalar_tpl: str):
    def f(c, n, args, kw):
        a, k = args[0]
        rest = [x[0] for x in args[1:]]
        tpl = series_tpl if _is_series(k) else scalar_tpl
        return tpl.format(a, *rest), c.merge([x[1] for x in args], n)
    return f


def _mid(c, n, args, kw):
    (a, k), (s, _), (ln, _) = args
    try:
        s0 = int(s) - 1
        sl = f"{s0}:{s0 + int(ln)}"
    except ValueError:
        sl = f"{s} - 1:{s} - 1 + {ln}"
    return (f"{a}.str[{sl}]", k) if _is_series(k) else (f"{a}[{sl}]", k)


def _concat(c, n, args, kw):
    parts = [f"{a}.astype('str')" if _is_series(k) else f"str({a})" for a, k in args]
    return "(" + " + ".join(parts) + ")", c.merge([x[1] for x in args], n)


def _dt(a: str, k: str) -> str:
    return f"pd.to_datetime({a})" if _is_series(k) else f"pd.Timestamp({a})"


def _datepart(attr: str, add: str = ""):
    def f(c, n, args, kw):
        (a, k), = args
        return (f"{_dt(a, k)}.dt.{attr}{add}", k) if _is_series(k) else (f"({_dt(a, k)}.{attr}{add})", k)
    return f


def _date(c, n, args, kw):
    return f"pd.Timestamp({args[0][0]}, {args[1][0]}, {args[2][0]})", "c"


def _today(c, n, args, kw):
    return "pd.Timestamp.today().normalize()", "c"


def _datediff(c, n, args, kw):
    (a, ka), (b, kb) = args
    k = c.merge([ka, kb], n)
    expr = f"({_dt(b, kb)} - {_dt(a, ka)})"
    return (f"{expr}.dt.days", k) if k != "c" else (f"{expr}.days", k)


def _eomonth(c, n, args, kw):
    (a, k), = args
    return f"({_dt(a, k)} + pd.offsets.MonthEnd(0))", k


_AGG = {"SUM": "sum", "MEAN": "mean", "MEDIAN": "median", "MIN": "min", "MAX": "max", "COUNT": "count",
        "COUNTUNIQUE": "nunique", "STD": "std", "VAR": "var"}


def _by(c: _C, n: dict, kw: dict, k: str) -> str | None:
    if "by" not in kw:
        return None
    g, kg = kw["by"]
    if k != "s" or kg != "s":
        raise FormulaError("by= groups columns of the current table only.", *n["s"])
    return g


def _agg(name: str):
    method = _AGG[name]

    def f(c, n, args, kw):
        if name in ("MIN", "MAX") and len(args) > 1:
            fn = "np.minimum" if name == "MIN" else "np.maximum"
            code = args[0][0]
            for b, _ in args[1:]:
                code = f"{fn}({code}, {b})"
            return code, c.merge([x[1] for x in args], n)
        a, k = args[0]
        if not _is_series(k):
            raise FormulaError(f"{name} needs a column.", *n["s"])
        g = _by(c, n, kw, k)
        if g is not None:
            return f"{a}.groupby({g}).transform({method!r})", "s"
        return f"{a}.{method}()", "c"
    return f


def _nth(pos: int):
    def f(c, n, args, kw):
        a, k = args[0]
        if not _is_series(k):
            raise FormulaError(f"{n['f']} needs a column.", *n["s"])
        return f"{a}.iloc[{pos}]", "c"
    return f


def _counta(c, n, args, kw):
    a, k = args[0]
    g = _by(c, n, kw, k)
    if g is not None:
        return f"{a}.groupby({g}).transform('size')", "s"
    return f"len({a})", "c"


def _quantile(c, n, args, kw):
    (a, k), (q, _) = args
    g = _by(c, n, kw, k)
    if g is not None:
        return f"{a}.groupby({g}).transform(lambda s: s.quantile({q}))", "s"
    return f"{a}.quantile({q})", "c"


def _aggif(method: str):
    def f(c, n, args, kw):
        if method == "count" and len(args) == 1:
            cond, k = args[0]
            if not _is_series(k):
                raise FormulaError("COUNTIF needs a condition on a column.", *n["s"])
            return f"int({cond}.fillna(False).sum())", "c"
        (a, ka), (cond, kc) = args
        if ka != kc or not _is_series(ka):
            raise FormulaError("The values and the condition must come from the same table.", *n["s"])
        return f"{a}[{cond}.fillna(False).astype(bool)].{method}()", "c"
    return f


def _window(kind: str):
    def f(c, n, args, kw):
        if kind == "ROWNUM":
            if not c.has_table:
                raise FormulaError("ROWNUM only works in a table.", *n["s"])
            if "by" in kw:
                return f"({c.df}.groupby({kw['by'][0]}).cumcount() + 1)", "s"
            return f"pd.Series(np.arange(1, len({c.df}) + 1), index={c.df}.index)", "s"
        a, k = args[0]
        if k != "s":
            raise FormulaError(f"{kind} needs a column of this table.", *n["s"])
        g = _by(c, n, kw, k)
        base = f"{a}.groupby({g})" if g is not None else a
        if kind == "RANK":
            return f"{base}.rank(method='min', ascending=False)", "s"
        if kind == "CUMSUM":
            return f"{base}.cumsum()", "s"
        steps = args[1][0] if len(args) > 1 else "1"
        return (f"{base}.shift({steps})" if kind == "LAG" else f"{base}.shift(-{steps})"), "s"
    return f


def _lump(fn: str):
    def f(c, n, args, kw):
        a, k = args[0]
        if k != "s":
            raise FormulaError(f"{n['f']} needs a column of this table.", *n["s"])
        rest = ", ".join(x[0] for x in args[1:])
        return f"{fn}({a}, {rest})", "s"
    return f


def _helper1(fn: str):
    def f(c, n, args, kw):
        return f"{fn}(" + ", ".join(x[0] for x in args) + ")", c.merge([x[1] for x in args], n)
    return f


def _lookup(c, n, args, kw):
    (key, kk) = args[0]
    nk, nv = n["args"][1], n["args"][2]
    if nk["t"] != "tcol" or nv["t"] != "tcol" or nk["card"] != nv["card"]:
        raise FormulaError("LOOKUP(key, table[key column], table[value column]): both columns must "
                           "come from the same table.", *n["s"])
    tbl = c.namer.pyname(nk["card"])
    kc = c.namer.tcol(nk["card"], nk["id"])
    vc = c.namer.tcol(nv["card"], nv["id"])
    mapping = f"{tbl}.drop_duplicates(subset=[{kc!r}]).set_index({kc!r})[{vc!r}]"
    if _is_series(kk):
        return f"{key}.map({mapping})", kk
    return f"{mapping}.get({key})", "c"


def _text(c, n, args, kw):
    (a, k), = args
    return (f"{a}.astype('str')", k) if _is_series(k) else (f"str({a})", k)


# ---- distributions (SPEC 17.6) -----------------------------------------------------
# family -> (function name, parameter names, what the parameters mean)
FAMILIES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "normal": ("NORMAL", ("mean", "sd"), "the normal distribution"),
    "lognormal": ("LOGNORMAL", ("meanlog", "sdlog"), "the lognormal distribution (mean and standard deviation of "
                                                     "the logarithm)"),
    "uniform": ("UNIFORM", ("low", "high"), "the uniform distribution"),
    "triangular": ("TRIANGULAR", ("low", "mode", "high"), "the triangular distribution"),
    "pert": ("PERT", ("low", "mode", "high"), "the PERT (beta) distribution, smoother than the triangular"),
    "truncnormal": ("TRUNCNORMAL", ("mean", "sd", "low", "high"), "the normal distribution cut to [low, high]"),
    "beta": ("BETA", ("a", "b"), "the beta distribution on 0 to 1"),
    "gamma": ("GAMMA", ("shape", "scale"), "the gamma distribution"),
    "exponential": ("EXPONENTIAL", ("rate",), "the exponential distribution (mean 1/rate)"),
    "weibull": ("WEIBULL", ("shape", "scale"), "the Weibull distribution"),
    "student_t": ("STUDENT_T", ("df",), "Student's t distribution"),
    "chisq": ("CHISQ", ("df",), "the chi-squared distribution"),
    "poisson": ("POISSON", ("rate",), "the Poisson distribution of counts"),
    "binomial": ("BINOMIAL", ("trials", "p"), "the binomial distribution: successes in that many trials"),
    "negbinomial": ("NEGBINOMIAL", ("successes", "p"), "the negative binomial distribution: failures before "
                                                       "that many successes"),
    "geometric": ("GEOMETRIC", ("p",), "the geometric distribution: trials up to the first success"),
    "bernoulli": ("BERNOULLI", ("p",), "the Bernoulli distribution: 1 with probability p, else 0"),
}
DISCRETE = {"poisson", "binomial", "negbinomial", "geometric", "bernoulli"}


def _random_only(n: dict, c: _C):
    if c.random is None:
        raise FormulaError(f"{n['f']} draws random numbers: it works only in a Sample table.", *n["s"])
    return c.random


def _draw(family: str):
    def f(c, n, args, kw):
        rng, size = _random_only(n, c)
        params = ", ".join(a for a, _ in args)
        return f"pd.Series(draw({rng}, {family!r}, {size}, {params}), index={c.df}.index)", "s"
    return f


def _dist(kind: str, family: str):
    def f(c, n, args, kw):
        code = ", ".join(a for a, _ in args)
        return f"dist_{kind}({family!r}, {code})", c.merge([k for _, k in args], n)
    return f


def _choice(c, n, args, kw):
    rng, size = _random_only(n, c)
    if all(_is_series(k) for _, k in args) and len(args) <= 2:
        vals = args[0][0]
        w = args[1][0] if len(args) > 1 else "None"
    else:
        if len(args) % 2:
            raise FormulaError("CHOICE takes values and their weights in pairs: CHOICE(\"a\", 3, \"b\", 1), or "
                               "a column of values and one of weights.", *n["s"])
        vals = "[" + ", ".join(a for a, _ in args[0::2]) + "]"
        w = "[" + ", ".join(a for a, _ in args[1::2]) + "]"
    return f"pd.Series(draw_choice({rng}, {size}, {vals}, {w}), index={c.df}.index)", "s"


def _resample(c, n, args, kw):
    rng, size = _random_only(n, c)
    (a, k), = args
    if not _is_series(k):
        raise FormulaError("RESAMPLE takes a column, whose values are drawn again.", *n["s"])
    return f"pd.Series({rng}.choice({a}.dropna().to_numpy(), size={size}), index={c.df}.index)", "s"


_DIST_FUNCS: dict[str, tuple] = {}
for _fam, (_name, _params, _what) in FAMILIES.items():
    _k = len(_params)
    _DIST_FUNCS[_name] = (_k, _k, _draw(_fam), (), "random")
    _DIST_FUNCS[f"PDF_{_name}"] = (_k + 1, _k + 1, _dist("pdf", _fam), (), "distribution")
    _DIST_FUNCS[f"CDF_{_name}"] = (_k + 1, _k + 1, _dist("cdf", _fam), (), "distribution")
    _DIST_FUNCS[f"QUANTILE_{_name}"] = (_k + 1, _k + 1, _dist("quantile", _fam), (), "distribution")
_DIST_FUNCS["CHOICE"] = (1, 99, _choice, (), "random")
_DIST_FUNCS["RESAMPLE"] = (1, 1, _resample, (), "random")


# name -> (min args, max args, compiler, allowed keyword args, category)
FUNCTIONS: dict[str, tuple] = {
    # math
    "ABS": (1, 1, _np1("abs"), (), "math"),
    "ROUND": (1, 2, _round, (), "math"),
    "FLOOR": (1, 1, _np1("floor"), (), "math"),
    "CEIL": (1, 1, _np1("ceil"), (), "math"),
    "SQRT": (1, 1, _np1("sqrt"), (), "math"),
    "LOG": (1, 2, _log, (), "math"),
    "LN": (1, 1, _np1("log"), (), "math"),
    "EXP": (1, 1, _np1("exp"), (), "math"),
    "POWER": (2, 2, _binop("**"), (), "math"),
    "MOD": (2, 2, _binop("%"), (), "math"),
    "SIGN": (1, 1, _np1("sign"), (), "math"),
    "CLIP": (3, 3, _clip, (), "math"),
    # logic
    "IF": (3, 3, _if, (), "logic"),
    "IFS": (2, 99, _ifs, (), "logic"),
    "ISNA": (1, 1, _isna, (), "logic"),
    "COALESCE": (2, 99, _coalesce, (), "logic"),
    "BETWEEN": (3, 3, _between, (), "logic"),
    # text
    "LEN": (1, 1, _str_method("{0}.str.len()", "len({0})"), (), "text"),
    "UPPER": (1, 1, _str_method("{0}.str.upper()", "{0}.upper()"), (), "text"),
    "LOWER": (1, 1, _str_method("{0}.str.lower()", "{0}.lower()"), (), "text"),
    "TRIM": (1, 1, _str_method("{0}.str.strip()", "{0}.strip()"), (), "text"),
    "LEFT": (2, 2, _str_method("{0}.str[:{1}]", "{0}[:{1}]"), (), "text"),
    "RIGHT": (2, 2, _str_method("{0}.str[-{1}:]", "{0}[-{1}:]"), (), "text"),
    "MID": (3, 3, _mid, (), "text"),
    "CONCAT": (1, 99, _concat, (), "text"),
    "CONTAINS": (2, 2, _str_method("{0}.str.contains({1}, regex=False)", "({1} in {0})"), (), "text"),
    "REPLACE": (3, 3, _str_method("{0}.str.replace({1}, {2}, regex=False)", "{0}.replace({1}, {2})"), (), "text"),
    "SPLIT": (3, 3, _str_method("{0}.str.split({1}).str[{2} - 1]", "{0}.split({1})[{2} - 1]"), (), "text"),
    "TEXT": (1, 1, _text, (), "text"),
    "SQUISH": (1, 1, _str_method("{0}.str.strip().str.replace(r'\\s+', ' ', regex=True)", "' '.join(str({0}).split())"),
               (), "text"),
    "PROPER": (1, 1, _str_method("{0}.str.title()", "{0}.title()"), (), "text"),
    "UNACCENT": (1, 1, _helper1("unaccent"), (), "text"),
    "NUMBER": (1, 1, _helper1("number"), (), "text"),
    "REGEXREPLACE": (3, 3, _helper1("re_sub"), (), "text"),
    # dates
    "DATE": (3, 3, _date, (), "date"),
    "YEAR": (1, 1, _datepart("year"), (), "date"),
    "MONTH": (1, 1, _datepart("month"), (), "date"),
    "DAY": (1, 1, _datepart("day"), (), "date"),
    "WEEKDAY": (1, 1, _datepart("weekday", " + 1"), (), "date"),
    "TODAY": (0, 0, _today, (), "date"),
    "DATEDIFF": (2, 2, _datediff, (), "date"),
    "EOMONTH": (1, 1, _eomonth, (), "date"),
    # aggregates
    **{k: (1, 99 if k in ("MIN", "MAX") else 1, _agg(k), ("by",), "aggregate") for k in _AGG},
    "COUNTA": (1, 1, _counta, ("by",), "aggregate"),
    "FIRST": (1, 1, _nth(0), (), "aggregate"),
    "LAST": (1, 1, _nth(-1), (), "aggregate"),
    "QUANTILE": (2, 2, _quantile, ("by",), "aggregate"),
    "SUMIF": (2, 2, _aggif("sum"), (), "aggregate"),
    "COUNTIF": (1, 2, _aggif("count"), (), "aggregate"),
    "MEANIF": (2, 2, _aggif("mean"), (), "aggregate"),
    # window
    "RANK": (1, 1, _window("RANK"), ("by",), "window"),
    "CUMSUM": (1, 1, _window("CUMSUM"), ("by",), "window"),
    "LAG": (1, 2, _window("LAG"), ("by",), "window"),
    "LEAD": (1, 2, _window("LEAD"), ("by",), "window"),
    "ROWNUM": (0, 0, _window("ROWNUM"), ("by",), "window"),
    "PREV": (2, 2, _prev, ("by",), "window"),
    "LUMP": (2, 3, _lump("lump"), (), "window"),
    "LUMPMIN": (2, 3, _lump("lump_min"), (), "window"),
    # lookup
    "LOOKUP": (3, 3, _lookup, (), "lookup"),
    # distributions and random draws
    **_DIST_FUNCS,
}

FUNCTION_NAMES = frozenset(FUNCTIONS)


_SAFE_BUILTINS = {k: __builtins__[k] if isinstance(__builtins__, dict) else getattr(__builtins__, k)
                  for k in ("len", "str", "round", "min", "max", "int", "float", "abs", "bool")}


def evaluate(code: str, ns: dict) -> Any:
    env = {"__builtins__": _SAFE_BUILTINS, "pd": pd, "np": np, **H.HELPERS}
    env.update(ns)
    return eval(code, env)  # noqa: S307 - code comes from our own compiler


def friendly(e: Exception) -> str:
    """A readable message for an error raised while a formula runs."""
    msg = str(e)
    if isinstance(e, AttributeError) and ".str accessor" in msg:
        return "A text function was used on a column that is not text. Convert it first, for example TEXT([column])."
    if isinstance(e, AttributeError) and ".dt accessor" in msg:
        return "A date function was used on a column that is not a date. Change the column type to date first."
    if isinstance(e, TypeError) and ("unsupported operand" in msg or "not supported between" in msg):
        return "These values cannot be combined this way (for example text with numbers). Check the column types."
    if isinstance(e, ValueError) and "as a single value" in msg:
        return msg
    if isinstance(e, IndexError) and "out-of-bounds" in msg:
        return "The column is empty."
    if isinstance(e, ZeroDivisionError):
        return "Division by zero."
    if isinstance(e, (KeyError, NameError)):
        return f"Something this formula uses is missing: {msg}"
    return f"{type(e).__name__}: {msg}"
