"""Naming rules (SPEC section 7.2).

Two scopes: column names (unique within a table) and board names (cards and calc
values, unique on the board). Names may contain any printable Unicode; they are
normalised, and two names in one scope may not differ only by case/normalisation.
"""

from __future__ import annotations

import keyword
import re
import unicodedata
from datetime import date, datetime

MAX_LEN = 255

KEYWORDS = frozenset({"and", "or", "not", "in", "true", "false", "na"})

_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿"), None)
_SPACE_RE = re.compile(r"[\s   -     　]")
_BARE_RE = re.compile(r"^[^\W\d]\w*$", re.UNICODE)


class NameError_(ValueError):
    """A name that breaks the rules. (Trailing underscore: avoids the builtin.)"""


def normalize(name: object) -> str:
    """Return the normalised text form of a name. Does not check emptiness."""
    if isinstance(name, tuple):
        name = " · ".join(normalize(p) for p in name if normalize(p))
    elif isinstance(name, (datetime, date)):
        name = name.isoformat()
        if name.endswith("T00:00:00"):
            name = name[:-9]
    elif isinstance(name, float) and name.is_integer():
        name = str(int(name))
    elif not isinstance(name, str):
        name = str(name)
    s = unicodedata.normalize("NFC", name)
    s = s.translate(_ZERO_WIDTH)
    s = _SPACE_RE.sub(" ", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) not in ("Cc", "Cf") or ch == " ")
    return s.strip()


def fold(name: str) -> str:
    """Comparison key: two names with equal keys clash."""
    return unicodedata.normalize("NFKC", name).casefold()


def validate(name: object, existing: list[str] | tuple[str, ...] = (), *, what: str = "name") -> str:
    """Normalise and check a user-given name; raise NameError_ with a readable message."""
    s = normalize(name)
    if not s:
        raise NameError_(f"The {what} cannot be empty.")
    if len(s) > MAX_LEN:
        raise NameError_(f"The {what} is longer than {MAX_LEN} characters.")
    key = fold(s)
    for other in existing:
        if fold(other) == key:
            if other == s:
                raise NameError_(f"There is already a {what} called “{s}”.")
            raise NameError_(f"“{s}” differs from the existing {what} “{other}” only by case or accents.")
    return s


def dedupe(raw: list[object], *, prefix: str = "column") -> tuple[list[str], list[str]]:
    """Fix a list of imported labels. Returns (names, list of human-readable changes)."""
    out: list[str] = []
    changes: list[str] = []
    seen: set[str] = set()
    for i, label in enumerate(raw, start=1):
        is_unnamed = isinstance(label, str) and re.fullmatch(r"Unnamed: \d+(_level_\d+)?", label)
        s = "" if label is None or is_unnamed else normalize(label)
        if isinstance(label, float) and label != label:  # NaN header
            s = ""
        if len(s) > MAX_LEN:
            s = s[:MAX_LEN]
            changes.append(f"column {i}: name cut to {MAX_LEN} characters")
        if not s:
            s = f"{prefix}_{i}"
            changes.append(f"column {i}: empty header → “{s}”")
        elif s != label:
            changes.append(f"column {i}: “{label}” → “{s}”")
        base, n = s, 2
        while fold(s) in seen:
            s = f"{base} ({n})"
            n += 1
        if s != base:
            changes.append(f"column {i}: duplicate “{base}” → “{s}”")
        seen.add(fold(s))
        out.append(s)
    return out, changes


def unique(name: str, existing: list[str]) -> str:
    """Return `name`, or `name (2)`, … so it doesn't clash with `existing`."""
    keys = {fold(e) for e in existing}
    s, n = name, 2
    while fold(s) in keys:
        s = f"{name} ({n})"
        n += 1
    return s


# ---- writing names in formulas -------------------------------------------------

def is_bare(name: str, function_names: frozenset[str] | set[str] = frozenset()) -> bool:
    return bool(_BARE_RE.match(name)) and name not in KEYWORDS and name.upper() not in function_names


def quote_column(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def quote_board(name: str, function_names: frozenset[str] | set[str] = frozenset()) -> str:
    if is_bare(name, function_names):
        return name
    return "{" + name.replace("}", "}}") + "}"


# ---- names in generated Python --------------------------------------------------

_TRANSLIT = str.maketrans({"ß": "ss", "æ": "ae", "ø": "o", "đ": "d", "ł": "l", "þ": "th"})


def python_identifier(name: str, taken: set[str]) -> str:
    """snake_case ASCII identifier for a card name, unique within `taken` (which is updated)."""
    s = unicodedata.normalize("NFKD", name.lower().translate(_TRANSLIT))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^0-9a-zA-Z]+", "_", s).strip("_") or "table"
    if s[0].isdigit():
        s = "t_" + s
    if keyword.iskeyword(s) or keyword.issoftkeyword(s) or s in {"pd", "np", "df"}:
        s += "_"
    base, n = s, 2
    while s in taken:
        s = f"{base}_{n}"
        n += 1
    taken.add(s)
    return s
