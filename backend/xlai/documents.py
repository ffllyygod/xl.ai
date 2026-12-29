"""Turn PDF, TXT and Markdown files into page-numbered passages."""
import io
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_BYTES = 4 * 1024 * 1024
MAX_PAGES = 200
PASSAGE = 1200


@dataclass(frozen=True)
class Passage:
    page: int
    text: str


def _tidy(text):
    text = text.encode("utf-8", "ignore").decode()  # Some PDFs yield half characters that Postgres refuses.
    text = re.sub(r"[ \t]+", " ", text.replace("\r\n", "\n").replace("\0", ""))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line.strip() for line in text.split("\n"))).strip()


def read_pages(filename, content):
    """Return the text of each page or raise ValueError with a message for the user."""
    if not content or len(content) > MAX_BYTES:
        raise ValueError("Provide a nonempty document up to 4 MB.")
    if not filename.casefold().endswith(".pdf"):
        try:
            text = _tidy(content.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise ValueError("Could not read UTF-8 text from this file.") from None
        if not text:
            raise ValueError("This document contains no text.")
        return [text]
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise ValueError("This PDF is password protected. Remove the password and try again.")
        if len(reader.pages) > MAX_PAGES:
            raise ValueError(f"Use a PDF with at most {MAX_PAGES} pages.")
        pages = [_tidy(page.extract_text()) for page in reader.pages]
    except ValueError:
        raise
    except (PyPdfError, KeyError, TypeError, AttributeError, RecursionError):
        raise ValueError("Could not read this PDF. The file may be damaged.") from None
    if not any(pages):
        raise ValueError("This PDF contains only images. Scanned documents are not supported yet.")
    return pages


def passages(pages, size=PASSAGE):
    """Split pages at line breaks, then sentences. A passage never crosses a page, so its citation stays exact."""
    found = []
    for number, page in enumerate(pages, 1):
        current = ""
        for piece in (p for line in page.split("\n") for p in _fit(line, size)):
            if current and len(current) + len(piece) + 1 > size:
                found.append(Passage(number, current))
                current = ""
            current = f"{current}\n{piece}" if current else piece
        if current.strip():
            found.append(Passage(number, current.strip()))
    return found


def _fit(line, size):
    while len(line) > size:
        cut = max(line.rfind(". ", 0, size) + 1, 0) or max(line.rfind(" ", 0, size), 0) or size
        yield line[:cut].strip()
        line = line[cut:].strip()
    yield line
