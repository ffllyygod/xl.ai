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
from openpyxl.utils.exceptions import InvalidFileException

from .documents import read_pages
from .tables import MAX_BYTES, MAX_ROWS, Table, read_table

TABLES = (".csv", ".tsv", ".xlsx")
DOCUMENTS = (".pdf", ".txt", ".md")
MAX_SHEETS = 10
MAX_UNPACKED = 60 * 1024 * 1024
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
    if name.casefold().endswith(".xlsx"):
        tables = _sheets(name, content)
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("This file is not UTF-8. In Excel, save it as “CSV UTF-8” or as XLSX.") from None
        tables = [read_table(name, text)]
    return Upload(name, max(len(content), sum(len(to_csv(t.rows)) for t in tables)), tables=tables)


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


def _open(content, values):
    return load_workbook(io.BytesIO(content), read_only=True, data_only=values, keep_links=False)


def _sheets(name, content):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as packed:
            if sum(item.file_size for item in packed.infolist()) > MAX_UNPACKED:
                raise Refused("This workbook is too large when unpacked. Split it into smaller files.")
        book = _open(content, values=True)
        sheets = [s for s in book.worksheets if s.sheet_state == "visible"]
        if len(sheets) > MAX_SHEETS:
            raise Refused(f"Use a workbook with at most {MAX_SHEETS} visible sheets.")
        found = [(sheet.title, rows) for sheet in sheets if (rows := _rows(sheet))]
        _refuse_uncalculated(content, {sheet.title for sheet in sheets})
    except Refused:
        raise
    except (zipfile.BadZipFile, InvalidFileException, ValueError, KeyError, TypeError, AttributeError, IndexError,
            SyntaxError, OSError, RuntimeError, NotImplementedError):
        # Openpyxl reports damage in many ways. SyntaxError covers damaged XML, ValueError forbidden XML entities.
        raise Refused("Could not read this workbook. It may be damaged or password protected.") from None
    if not found:
        raise Refused("This workbook has no visible sheet with data.")
    tables = []
    for title, rows in found:
        label = name if len(found) == 1 else f"{name}, {title}"
        source = name if len(found) == 1 else f"{PurePath(name).stem} {title}.xlsx"
        try:
            tables.append(replace(read_table(source, to_csv(rows), ","), source=label))
        except ValueError as error:
            raise Refused(f"Sheet “{title}”: {error}") from None
    return tables


def _rows(sheet):
    """Rows as text. The first row with content holds the column names."""
    rows, width, size = [], 0, 0
    for number, values in enumerate(sheet.iter_rows(values_only=True), 1):
        cells = [_cell(v) for v in values]
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            if number > 2 * MAX_ROWS:
                break
            continue
        if not rows:
            width = len(cells)
        elif len(cells) > width:
            raise Refused(f"Sheet “{sheet.title}”: row {number} is wider than the first row. "
                             "The first row must hold the column names.")
        size += sum(map(len, cells))
        if len(rows) > MAX_ROWS or size > MAX_BYTES:
            raise Refused(f"Sheet “{sheet.title}”: use at most 100,000 rows and 4 MB of text.")
        rows.append(cells + [""] * (width - len(cells)))
    return rows


def _refuse_uncalculated(content, titles):
    """Files written by other programs can hold formulas without results. Those cells would look empty."""
    formulas = {}
    for sheet in _open(content, values=False).worksheets:
        if sheet.title in titles:
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        formulas.setdefault(sheet.title, set()).add((cell.row, cell.column))
    if not formulas:
        return
    for sheet in _open(content, values=True).worksheets:
        cells = formulas.get(sheet.title)
        if cells and not any(cell.value is not None and (cell.row, cell.column) in cells
                             for row in sheet.iter_rows() for cell in row):
            raise Refused(f"Sheet “{sheet.title}” has formulas without saved results. Open it in Excel, save it and try again.")
