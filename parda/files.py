"""Reading and writing each file type. Every function takes bytes and returns bytes."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time as dtime
from decimal import Decimal
from pathlib import PurePath

from .core import Key, Masker, Restorer

TABLE_TYPES = {".csv", ".tsv"}
EXCEL_TYPES = {".xlsx", ".xlsm"}
TEXT_TYPES = {".txt", ".md", ".json", ".html", ".htm", ".xml", ".log", ".eml"}
SUPPORTED = TABLE_TYPES | EXCEL_TYPES | TEXT_TYPES | {".pdf", ".docx"}


class UnsupportedFile(ValueError):
    pass


def _ext(name: str) -> str:
    return PurePath(name).suffix.lower()


def _out_name(name: str, tag: str, ext: str | None = None) -> str:
    p = PurePath(name)
    stem = re.sub(r"\.(masked|restored)$", "", p.stem)
    return f"{stem}.{tag}{ext or p.suffix}"


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _is_texty(v) -> bool:
    return isinstance(v, str) and v.strip() != "" and not re.fullmatch(r"[\s\d.,()₹\-/]+", v)


def _header_index(rows: list[list]) -> int:
    for i, row in enumerate(rows[:15]):
        filled = [c for c in row if c not in (None, "")]
        texty = [c for c in filled if _is_texty(c)]
        if len(texty) >= 2 and len(texty) >= 0.5 * len(filled):
            return i
    return -1


# ------------------------------------------------------------------ CSV

def _guess_delimiter(text: str) -> str:
    """Pick the delimiter that splits most lines into the same number of columns.

    csv.Sniffer gets confused by title rows above the header, which bank exports often have.
    """
    lines = [l for l in text.splitlines()[:200] if l.strip()]
    best, best_score = ",", -1
    for d in [",", ";", "\t", "|"]:
        counts = [len(next(csv.reader([l], delimiter=d))) for l in lines]
        multi = [c for c in counts if c > 1]
        if not multi:
            continue
        common = max(set(multi), key=multi.count)
        score = multi.count(common) * common
        if score > best_score:
            best, best_score = d, score
    return best


class _Dialect(csv.excel):
    pass


def _read_csv(data: bytes, ext: str):
    text = _decode(data)
    dialect = _Dialect
    dialect.delimiter = "\t" if ext == ".tsv" else _guess_delimiter(text)
    return list(csv.reader(io.StringIO(text), dialect)), dialect


def _write_csv(rows, dialect) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=dialect.delimiter, quotechar='"', lineterminator="\n")
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def _mask_rows(rows: list[list], m: Masker, key: Key, sheet: str = ""):
    h = _header_index(rows)
    headers = rows[h] if h >= 0 else []
    roles = [m.column_role(x) if isinstance(x, str) else None for x in headers]
    for col, role in enumerate(roles):
        if role == "money":
            key.money_columns.append(str(headers[col]).strip())
            m.report["scaled_columns"].append((sheet + ": " if sheet else "") + str(headers[col]).strip())
    return h, roles


# ------------------------------------------------------------------ public: mask

def mask_file(name: str, data: bytes, strict: bool = False):
    """Returns (masked_file_name, masked_bytes, key, report)."""
    ext = _ext(name)
    if ext not in SUPPORTED:
        raise UnsupportedFile(f"{ext or 'This file type'} isn't supported yet. Try CSV, Excel, text, PDF or Word.")
    key = Key.new(PurePath(name).name)
    m = Masker(key, strict=strict)

    if ext in TABLE_TYPES:
        rows, dialect = _read_csv(data, ext)
        h, roles = _mask_rows(rows, m, key)
        _learn_rows(rows, h, roles, m)
        out = []
        for i, row in enumerate(rows):
            if i <= h:
                out.append([m.mask_text(c) if i < h else c for c in row])
            else:
                out.append([m.mask_cell_text(c, roles[j] if j < len(roles) else None) for j, c in enumerate(row)])
        result = _out_name(name, "masked"), _write_csv(out, dialect)

    elif ext in EXCEL_TYPES:
        result = _out_name(name, "masked"), _mask_excel(data, m, key)

    elif ext == ".pdf":
        text = _pdf_text(data)
        m.learn_text(text)
        result = _out_name(name, "masked", ".txt"), m.mask_text(text).encode("utf-8")

    elif ext == ".docx":
        result = _out_name(name, "masked"), _mask_docx(data, m)
        key.money_columns = sorted(set(key.money_columns))

    else:
        text = _decode(data)
        m.learn_text(text)
        result = _out_name(name, "masked"), m.mask_text(text).encode("utf-8")

    key.save()
    return result[0], result[1], key, _summary(m)


def mask_pasted_text(text: str, strict: bool = False):
    key = Key.new("pasted text")
    m = Masker(key, strict=strict)
    m.learn_text(text)
    out = m.mask_text(text)
    key.save()
    return out, key, _summary(m)


def _learn_rows(rows, h, roles, m: Masker):
    for i, row in enumerate(rows):
        for j, c in enumerate(row):
            if not isinstance(c, str) or not c.strip():
                continue
            role = roles[j] if i > h and j < len(roles) else None
            if role == "name":
                m.learn_name(c)
            elif role is None:
                m.learn_text(c)


def _summary(m: Masker) -> dict:
    r = m.report
    return {
        "masked": r["counts"],
        "scaled_columns": sorted(set(r["scaled_columns"])),
        "amounts_scaled": r["amounts_scaled"],
        "possible_misses": r["possible_misses"],
    }


# ------------------------------------------------------------------ Excel

def _sheet_rows(ws):
    return [[c.value for c in row] for row in ws.iter_rows()]


def _mask_excel(data: bytes, m: Masker, key: Key) -> bytes:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data))
    plans = []
    for ws in wb.worksheets:
        rows = _sheet_rows(ws)
        h, roles = _mask_rows(rows, m, key, ws.title)
        _learn_rows([[v if isinstance(v, str) and not v.startswith("=") else None for v in r] for r in rows],
                    h, roles, m)
        plans.append((ws, h, roles))
    for ws, h, roles in plans:
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                i, j = cell.row - 1, cell.column - 1
                role = roles[j] if i > h and j < len(roles) else None
                if isinstance(v, bool) or v is None or isinstance(v, (datetime, date, dtime)):
                    continue
                if isinstance(v, (int, float)):
                    if role == "money":
                        cell.value = float(m.scale(Decimal(str(v)), str(v)))
                    elif role in ("account", "aadhaar", "idnum"):
                        cell.value = m.mask_cell_text(str(int(v)) if float(v).is_integer() else str(v), role)
                    continue
                if isinstance(v, str) and not v.startswith("="):
                    cell.value = m.mask_cell_text(v, role) if i > h else (m.mask_text(v) if i < h else v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _restore_excel(data: bytes, r: Restorer) -> bytes:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data))
    for ws in wb.worksheets:
        rows = _sheet_rows(ws)
        h = _header_index(rows)
        headers = rows[h] if h >= 0 else []
        money = [isinstance(x, str) and r.is_money_header(x) for x in headers]
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                i, j = cell.row - 1, cell.column - 1
                is_money = i > h and j < len(money) and money[j]
                if isinstance(v, bool) or v is None:
                    continue
                if isinstance(v, (int, float)) and is_money:
                    cell.value = float(r.unscale(Decimal(str(v))))
                elif isinstance(v, str) and not v.startswith("="):
                    cell.value = r.restore_cell_text(v, is_money)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF and Word

def _pdf_text(data: bytes) -> str:
    try:
        import pdfplumber
    except ImportError as e:
        raise UnsupportedFile("PDF support needs one extra package: pip install pdfplumber") from e
    pages = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text() or "")
    text = "\n\n".join(pages)
    if not text.strip():
        raise UnsupportedFile("This PDF has no text layer (it's probably a scan), so it can't be read yet.")
    return text


def _docx_paragraphs(doc):
    for p in doc.paragraphs:
        yield p
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def _rewrite_paragraph(p, fn):
    old = p.text
    new = fn(old)
    if new != old and p.runs:
        p.runs[0].text = new
        for run in p.runs[1:]:
            run.text = ""


def _set_cell_text(cell, text):
    paras = cell.paragraphs
    if not paras:
        return
    _rewrite_paragraph(paras[0], lambda _old: text)
    for p in paras[1:]:
        _rewrite_paragraph(p, lambda _old: "")


def _body_paragraphs(doc):
    yield from doc.paragraphs


def _mask_docx(data: bytes, m: Masker) -> bytes:
    try:
        import docx
    except ImportError as e:
        raise UnsupportedFile("Word support needs one extra package: pip install python-docx") from e
    d = docx.Document(io.BytesIO(data))
    tables = []
    for t in d.tables:
        rows = [[c.text for c in r.cells] for r in t.rows]
        h, roles = _mask_rows(rows, m, m.key, "table")
        tables.append((t, rows, h, roles))
        _learn_rows(rows, h, roles, m)
    for p in _body_paragraphs(d):
        m.learn_text(p.text)
    for p in _body_paragraphs(d):
        _rewrite_paragraph(p, m.mask_text)
    for t, rows, h, roles in tables:
        for i, r in enumerate(t.rows):
            if i == h:
                continue
            for j, cell in enumerate(r.cells):
                old = rows[i][j]
                new = m.mask_cell_text(old, roles[j] if i > h and j < len(roles) else None) if i > h else m.mask_text(old)
                if new != old:
                    _set_cell_text(cell, new)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _restore_docx(data: bytes, r: Restorer) -> bytes:
    import docx
    d = docx.Document(io.BytesIO(data))
    for p in _body_paragraphs(d):
        _rewrite_paragraph(p, r.restore_text)
    for t in d.tables:
        rows = [[c.text for c in row.cells] for row in t.rows]
        h = _header_index(rows)
        money = [r.is_money_header(x) for x in (rows[h] if h >= 0 else [])]
        for i, row in enumerate(t.rows):
            for j, cell in enumerate(row.cells):
                old = rows[i][j]
                new = r.restore_cell_text(old, i > h and j < len(money) and money[j])
                if new != old:
                    _set_cell_text(cell, new)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ public: restore

def restore_file(name: str, data: bytes, key: Key):
    """Returns (restored_file_name, restored_bytes, report)."""
    ext = _ext(name)
    r = Restorer(key)
    if ext in TABLE_TYPES:
        rows, dialect = _read_csv(data, ext)
        h = _header_index(rows)
        headers = rows[h] if h >= 0 else []
        money = [r.is_money_header(x) for x in headers]
        out = []
        for i, row in enumerate(rows):
            out.append([r.restore_cell_text(c, i > h and j < len(money) and money[j]) for j, c in enumerate(row)])
        result = _out_name(name, "restored"), _write_csv(out, dialect)
    elif ext in EXCEL_TYPES:
        result = _out_name(name, "restored"), _restore_excel(data, r)
    elif ext == ".docx":
        result = _out_name(name, "restored"), _restore_docx(data, r)
    elif ext == ".pdf":
        result = _out_name(name, "restored", ".txt"), r.restore_text(_pdf_text(data)).encode("utf-8")
    else:
        result = _out_name(name if ext else name + ".txt", "restored"), r.restore_text(_decode(data)).encode("utf-8")
    return result[0], result[1], r.report


def restore_pasted_text(text: str, key: Key, all_numbers: bool = False):
    r = Restorer(key)
    return r.restore_text(text, all_numbers=all_numbers), r.report
