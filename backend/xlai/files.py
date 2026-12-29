"""Turn an uploaded file into tables or document pages."""
import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import PurePath

import duckdb
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from .documents import read_pages
from .tables import MAX_BYTES, MAX_ROWS, Table, read_table

TABLES = (".csv", ".tsv", ".xlsx")
DOCUMENTS = (".pdf", ".txt", ".md")
MAX_SHEETS = 60
MAX_UNPACKED = 60 * 1024 * 1024
MAX_TEXT = 12 * 1024 * 1024
HEADER_WITHIN = 20
# Looked for in the raw XML, because parsing every sheet a second time doubles the time for a large workbook.
FORMULA = re.compile(rb"<(?!xm:)(?:\w+:)?f[\s>/]")
RESULT = re.compile(rb"(?:</(?:\w+:)?f>|<(?!xm:)(?:\w+:)?f\s[^>]*/>)\s*<(?:\w+:)?v(?:\s[^>]*)?>[^<]")
RESERVED = {row[0] for row in duckdb.connect(":memory:").execute(
    "SELECT keyword_name FROM duckdb_keywords() WHERE keyword_category = 'reserved'").fetchall()}


class Refused(ValueError):
    """Our own message for the user, as opposed to an error from inside the Excel library."""


@dataclass(frozen=True)
class Upload:
    name: str
    size: int
    pages: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def clean_name(name):
    """A display name without folders or invisible characters."""
    name = PurePath(unicodedata.normalize("NFC", name).replace("\\", "/")).name
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    if not name.casefold().endswith(TABLES + DOCUMENTS) or len(name) > 120:
        raise ValueError("Use a CSV, TSV, XLSX, PDF, TXT or MD file with a name of at most 120 characters.")
    return name


def read_file(name, content):
    """Return an Upload or raise ValueError with a message for the user."""
    name = clean_name(name)
    if not content or len(content) > MAX_BYTES:
        raise ValueError("Use a file that is not empty and at most 4 MB.")
    if name.casefold().endswith(DOCUMENTS):
        return Upload(name, len(content), pages=read_pages(name, content))
    notes = []
    if name.casefold().endswith(".xlsx"):
        tables, notes = _sheets(name, content)
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("This file is not UTF-8. In Excel, save it as “CSV UTF-8” or as XLSX.") from None
        tables = [read_table(name, text)]
    return Upload(name, max(len(content), sum(len(to_csv(t.rows)) for t in tables)), tables=tables, notes=notes)


def unique_names(tables, taken):
    """Give every table a name that is free in the workspace and is not an SQL keyword."""
    taken, renamed = set(taken), []
    for table in tables:
        base = f"t_{table.name}" if table.name in RESERVED else table.name
        name, number = base, 2
        while name in taken:
            name, number = f"{base}_{number}", number + 1
        taken.add(name)
        renamed.append(replace(table, name=name))
    return renamed


def to_csv(rows):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n", quoting=csv.QUOTE_ALL).writerows(rows)
    return out.getvalue()


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        # Excel itself shows 15 digits. This turns 0.30000000000000004 back into 0.3.
        return format(Decimal(format(value, ".15g")), "f")
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat(" ", "seconds")
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value).replace("\0", "").strip()


def _sheets(name, content):
    """Return (tables, notes). A sheet that cannot be used is skipped and named in the notes."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as packed:
            if sum(item.file_size for item in packed.infolist()) > MAX_UNPACKED:
                raise Refused("This workbook is too large when unpacked. Split it into smaller files.")
        sheets = [s for s in load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False).worksheets
                  if s.sheet_state == "visible"]
        if len(sheets) > MAX_SHEETS:
            raise Refused(f"This workbook has {len(sheets)} visible sheets. Use at most {MAX_SHEETS}, or hide the ones you do not need.")
        found, notes, size = [], [], 0
        for sheet in sheets:
            if _uncalculated(sheet):
                notes.append(f"Sheet “{sheet.title}” was skipped. It has formulas without saved results. Open the file in Excel, "
                             "save it and add it again.")
                continue
            try:
                rows, start = _rows(sheet)
            except Refused as error:
                notes.append(f"Sheet “{sheet.title}” was skipped. {error}")
                continue
            if len(rows) < 2:
                if rows:
                    notes.append(f"Sheet “{sheet.title}” was skipped. It has no rows below the column names.")
                continue
            size += sum(len(cell) for row in rows for cell in row)
            if size > MAX_TEXT:
                raise Refused("This workbook holds more than 12 MB of text. Split it into smaller files.")
            if start > 1:
                notes.append(f"Sheet “{sheet.title}”: column names were taken from row {start}.")
            found.append((sheet.title, rows))
    except Refused:
        raise
    except (zipfile.BadZipFile, InvalidFileException, ValueError, KeyError, TypeError, AttributeError, IndexError,
            SyntaxError, OSError, RuntimeError, NotImplementedError):
        # Openpyxl reports damage in many ways. SyntaxError covers damaged XML, ValueError forbidden XML entities.
        raise Refused("Could not read this workbook. It may be damaged or password protected.") from None
    if not found:
        raise Refused(" ".join(["This workbook has no visible sheet with a table.", *notes[:3]]))
    tables = []
    for title, rows in found:
        label = name if len(found) == 1 else f"{name}, {title}"
        source = name if len(found) == 1 else f"{PurePath(name).stem} {title}.xlsx"
        tables.append(replace(read_table(source, to_csv(rows), ","), source=label))
    return tables, notes


def _rows(sheet):
    """Return (rows as text, number of the row with the column names). The names come first."""
    sheet.reset_dimensions()  # Some programs save a wrong size, which would cut off rows.
    kept, numbers, size = [], [], 0
    for number, values in enumerate(sheet.iter_rows(values_only=True), 1):
        cells = [_cell(v) for v in values]
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            if number > 2 * MAX_ROWS:
                break
            continue
        size += sum(map(len, cells))
        if len(kept) > MAX_ROWS or size > MAX_BYTES:
            raise Refused("It has more than 100,000 rows or 4 MB of text.")
        kept.append(cells)
        numbers.append(number)
    if not kept:
        return [], 1
    header = _header(kept[:HEADER_WITHIN])
    kept, start = kept[header:], numbers[header]
    width = max(map(len, kept))
    filled = [i for i in range(width) if any(i < len(row) and row[i] for row in kept)]
    if len(filled) > 200:
        raise Refused("It has more than 200 columns.")
    names = _names([kept[0][i] if i < len(kept[0]) else "" for i in filled], filled)
    return [names, *([row[i] if i < len(row) else "" for i in filled] for row in kept[1:])], start


def _header(rows):
    """Index of the row with the column names: the first one that is about as full as the fullest row near the top.

    Titles and notes above a table fill only one or two cells.
    """
    counts = [sum(1 for cell in row if cell) for row in rows]
    return next(i for i, count in enumerate(counts) if count * 4 >= max(counts) * 3)


def _names(cells, positions):
    names, taken = [], set()
    for cell, position in zip(cells, positions):
        base = " ".join(cell.split())[:120] or f"Column {get_column_letter(position + 1)}"
        name, number = base, 2
        while name.casefold() in taken:
            name, number = f"{base} {number}", number + 1
        taken.add(name.casefold())
        names.append(name)
    return names


def _uncalculated(sheet):
    """Whether the sheet has formulas but no saved results. Other programs write such files, and the cells would look empty."""
    with sheet._get_source() as source:
        xml = source.read()
    return bool(FORMULA.search(xml)) and not RESULT.search(xml)
