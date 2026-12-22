"""Turn files into a flat list of headings, paragraphs, list items and tables."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal

SUFFIXES = {".md", ".docx", ".html", ".pdf"}


@dataclass(frozen=True)
class Block:
    kind: Literal["heading", "text", "list", "table"]
    text: str
    level: int = 0  # heading depth, 1 is the top


@dataclass(frozen=True)
class Document:
    doc_id: str  # path relative to the docs folder
    title: str
    blocks: list[Block]


def load_folder(folder: Path) -> Iterator[Document]:
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() in SUFFIXES:
            yield load_file(path, path.relative_to(folder).as_posix())


def load_file(path: Path, doc_id: str) -> Document:
    suffix = path.suffix.lower()
    title = None
    if suffix == ".pdf":
        blocks = _pdf_blocks(path)
    else:
        # Imported here because Unstructured takes several seconds to load.
        if suffix == ".md":
            from unstructured.partition.md import partition_md

            text, title = clean_markdown(path.read_text(encoding="utf-8"))
            elements = partition_md(text=text, languages=["eng"])
        elif suffix == ".docx":
            from unstructured.partition.docx import partition_docx

            elements = partition_docx(filename=str(path), languages=["eng"])
        elif suffix == ".html":
            from unstructured.partition.html import partition_html

            elements = partition_html(filename=str(path), languages=["eng"])
        else:
            raise ValueError(f"Unsupported file type: {path}")
        blocks = [block for element in elements if (block := _to_block(element))]

    if not title:
        title = next((b.text for b in blocks if b.kind == "heading"), None)
    return Document(doc_id, title or path.stem.replace("-", " ").title(), blocks)


FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
SHORTCODE = re.compile(r"\{\{[<%].*?[>%]\}\}", re.DOTALL)
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# Markdown inside these tags is silently dropped by the parser, so the tags are removed.
WRAPPER_TAG = re.compile(r"</?(?:details|summary|div|section|figure|center)\b[^>]*>", re.IGNORECASE)
ATTRIBUTES = re.compile(r"\{(?:[.#][\w-]|style=)[^}\n]*\}")


def clean_markdown(text: str) -> tuple[str, str | None]:
    """Drop site-generator syntax that is not content. Returns the text and its title."""
    title = None
    text = text.replace("\r\n", "\n")
    if match := FRONT_MATTER.match(text):
        text = text[match.end() :]
        if found := re.search(r"^title:\s*(.+)$", match[1], re.MULTILINE):
            title = found[1].strip().strip("\"'")
    for pattern in (COMMENT, SHORTCODE, ATTRIBUTES):
        text = pattern.sub("", text)
    text = WRAPPER_TAG.sub("\n\n", text)
    return text, title


def _to_block(element) -> Block | None:
    text = " ".join(element.text.split())
    if not text or text == "[TOC]":
        return None
    category = element.category
    if category == "Title":
        return Block("heading", text, (element.metadata.category_depth or 0) + 1)
    if category == "Table":
        html = element.metadata.text_as_html
        return Block("table", table_to_text(html) if html else text)
    if category == "ListItem":
        return Block("list", text)
    if category in {"Header", "Footer", "PageBreak", "Image"}:
        return None
    return Block("text", text)


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in {"td", "th"} and self.rows:
            self.rows[-1].append("")
        elif tag == "br":
            self.handle_data(" ")

    def handle_data(self, data):
        if self.rows and self.rows[-1]:
            self.rows[-1][-1] += data


def table_to_text(html: str) -> str:
    """One line per row, cells separated by pipes, header first."""
    parser = _TableParser()
    parser.feed(html)
    rows = [[" ".join(cell.split()) for cell in row] for row in parser.rows]
    return "\n".join(" | ".join(row) for row in rows if any(row))


def _pdf_blocks(path: Path) -> list[Block]:
    """Text-based PDFs only. Scanned pages have no text layer and come out empty."""
    from pypdf import PdfReader

    blocks = []
    for number, page in enumerate(PdfReader(path).pages, start=1):
        text = page.extract_text().strip()
        if text:
            blocks.append(Block("heading", f"Page {number}", 1))
            paragraphs = re.split(r"\n\s*\n", text)
            blocks.extend(Block("text", " ".join(p.split())) for p in paragraphs if p.strip())
    return blocks
