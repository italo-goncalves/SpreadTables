"""Import and export of CSV/TSV and XLSX (SPEC section 11)."""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path

import pandas as pd

from . import names as N
from .analysis import format_series

TEXT_EXT = {".csv", ".tsv", ".tab", ".txt"}
EXCEL_EXT = {".xlsx", ".xlsm", ".xls", ".xlsb", ".ods"}


class FileError(ValueError):
    pass


def _detect(path: str) -> tuple[str, str]:
    """(encoding, delimiter) for a text table."""
    with open(path, "rb") as f:
        raw = f.read(65536)
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        # a cut in the middle of a multi-byte character at the end of the sample is fine
        sample = raw.decode(encoding, errors="strict" if len(raw) < 65536 else "ignore")
        if len(raw) == 65536:
            raw[:-4].decode(encoding)
    except UnicodeDecodeError:
        encoding = "latin-1"
        sample = raw.decode(encoding)
    ext = Path(path).suffix.lower()
    if ext in (".tsv", ".tab"):
        return encoding, "\t"
    lines = sample.splitlines()[:50]
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines), delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        counts = {d: sum(line.count(d) for line in lines) for d in ",;\t|"}
        delim = max(counts, key=counts.get) if any(counts.values()) else ","
    return encoding, delim


def inspect(path: str) -> dict:
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        raise FileError(f"No such file: {path}")
    ext = Path(path).suffix.lower()
    info: dict = {"path": path, "name": Path(path).stem, "size": os.path.getsize(path)}
    if ext in EXCEL_EXT:
        xf = pd.ExcelFile(path, engine="calamine")
        info.update(format="excel", sheets=list(xf.sheet_names))
        sheet = xf.sheet_names[0]
        df = pd.read_excel(xf, sheet_name=sheet, nrows=20)
        info["sheet"] = sheet
    else:
        enc, delim = _detect(path)
        info.update(format="text", encoding=enc, delimiter=delim)
        df = pd.read_csv(path, sep=delim, encoding=enc, nrows=20)
    raw_header = _raw_header(path, info) if info["format"] == "text" else list(df.columns)
    clean, changes = N.dedupe(raw_header)
    info["columns"] = clean
    info["changes"] = changes
    info["preview"] = [format_series(df[c]) for c in df.columns]
    return info


def _raw_header(path: str, info: dict) -> list[str]:
    with open(path, encoding=info["encoding"], newline="") as f:
        reader = csv.reader(f, delimiter=info["delimiter"])
        try:
            return next(reader)
        except StopIteration:
            return []


def read(path: str, options: dict | None = None) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Returns (DataFrame, name changes, pandas code lines that produce it)."""
    options = options or {}
    path = os.path.expanduser(path)
    ext = Path(path).suffix.lower()
    if ext in EXCEL_EXT or options.get("format") == "excel":
        sheet = options.get("sheet") or 0
        df = pd.read_excel(path, sheet_name=sheet, engine="calamine")
        code = [f"df = pd.read_excel({path!r}, sheet_name={sheet!r}, engine='calamine')"]
        raw = list(df.columns)
    else:
        enc = options.get("encoding")
        delim = options.get("delimiter")
        if not enc or not delim:
            e2, d2 = _detect(path)
            enc, delim = enc or e2, delim or d2
        try:
            df = pd.read_csv(path, sep=delim, encoding=enc, engine="pyarrow")
        except Exception:  # noqa: BLE001 - pyarrow is pickier; fall back to the C parser
            df = pd.read_csv(path, sep=delim, encoding=enc)
        code = [f"df = pd.read_csv({path!r}, sep={delim!r}, encoding={enc!r})"]
        raw = _raw_header(path, {"encoding": enc, "delimiter": delim})
        if len(raw) != len(df.columns):
            raw = list(df.columns)
    clean, changes = N.dedupe(raw)
    if clean != [str(c) for c in df.columns]:
        df.columns = clean
        code.append(f"df.columns = {clean!r}")
    df.index.name = "_row"
    code.append("df.index.name = '_row'")
    return df, changes, code


def export(frames: list[tuple[str, pd.DataFrame]], path: str, fmt: str | None = None) -> None:
    path = os.path.expanduser(path)
    ext = Path(path).suffix.lower()
    fmt = fmt or ("xlsx" if ext in EXCEL_EXT else "tsv" if ext in (".tsv", ".tab") else "csv")
    if fmt == "xlsx":
        with pd.ExcelWriter(path, engine="xlsxwriter") as xw:
            used: set[str] = set()
            for name, df in frames:
                sheet = "".join(ch for ch in name if ch not in "[]:*?/\\")[:31] or "Sheet"
                base, n = sheet, 2
                while sheet.lower() in used:
                    sheet = f"{base[:28]} {n}"
                    n += 1
                used.add(sheet.lower())
                df.to_excel(xw, sheet_name=sheet, index=False)
        return
    if len(frames) != 1:
        raise FileError("CSV and TSV files hold one table; choose XLSX to export several.")
    frames[0][1].to_csv(path, index=False, sep="\t" if fmt == "tsv" else ",")


def norm(path: str) -> str:
    """Paths sent to the interface use forward slashes on every system (C:/Users/…);
    Python accepts them on Windows too."""
    return path.replace("\\", "/") if os.name == "nt" else path


def list_dir(path: str | None, show_hidden: bool = False) -> dict:
    path = os.path.abspath(os.path.expanduser(path or "~"))
    if os.path.isfile(path):
        path = os.path.dirname(path)
    if not os.path.isdir(path):
        raise FileError(f"No such folder: {path}")
    entries = []
    try:
        with os.scandir(path) as it:
            items = list(it)
    except OSError as ex:
        raise FileError(f"Cannot open {path}: {ex.strerror or ex}") from None
    for e in items:
        if e.name.startswith(".") and not show_hidden:
            continue
        try:
            is_dir = e.is_dir()
            st = e.stat()
        except OSError:
            continue
        entries.append({"name": e.name, "dir": is_dir, "size": None if is_dir else st.st_size,
                        "mtime": st.st_mtime})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    parent = os.path.dirname(path)
    return {"path": norm(path), "parent": norm(parent) if parent != path else None, "entries": entries}


def places() -> list[dict]:
    """Folders for the file dialog's sidebar."""
    home = os.path.expanduser("~")
    out = [{"name": "Home", "path": home}]
    for sub in ("Desktop", "Documents", "Downloads"):
        p = os.path.join(home, sub)
        if os.path.isdir(p):
            out.append({"name": sub, "path": p})
    samples = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "samples")
    if os.path.isdir(samples):
        out.append({"name": "Samples", "path": samples})
    if os.name == "nt":
        import string
        for letter in string.ascii_uppercase:
            drive = f"{letter}:/"
            if os.path.exists(drive):
                out.append({"name": f"{letter}:", "path": drive})
    else:
        out.append({"name": "Computer", "path": os.path.abspath(os.sep)})
    return [{**p, "path": norm(p["path"])} for p in out]


def path_info(path: str) -> dict:
    p = os.path.abspath(os.path.expanduser(path))
    return {"path": norm(p), "exists": os.path.exists(p), "dir": os.path.isdir(p)}


_ = io
