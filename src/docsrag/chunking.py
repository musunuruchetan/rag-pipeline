"""Split documents into chunks along their own structure.

Rules, in order:
1. A chunk never crosses a heading, so it is about one thing.
2. Blocks are packed together up to MAX_WORDS. A paragraph or table that is larger than
   that is split between sentences or between rows, never in the middle of one.
3. Every piece of a split table repeats the header row, so its numbers keep their meaning.
4. Each chunk knows its breadcrumb ("Expenses > Meals"), which is indexed with the text.
   "Limit is set at $150 per quarter" is unfindable without it.
"""

import re
import uuid
from dataclasses import dataclass
from pathlib import PurePosixPath

from .loading import Block, Document

# 80, 120 and 220 words were compared on the "dev" questions in evals/. In larger chunks the
# one sentence that matters is diluted by its neighbours and the reranker scores it low.
MAX_WORDS = 120
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: tuple[str, ...]
    text: str

    @property
    def breadcrumb(self) -> str:
        return " > ".join((self.title, *self.section))

    @property
    def indexed_text(self) -> str:
        return f"{self.breadcrumb} ({self.file_label})\n{self.text}"

    @property
    def file_label(self) -> str:
        """The file name often says what the title leaves out, such as the country."""
        path = PurePosixPath(self.doc_id)
        name = path.parent.name if path.stem in {"index", "_index", "README"} else path.stem
        return re.sub(r"[-_]+", " ", name)


def chunk_document(document: Document, max_words: int = MAX_WORDS) -> list[Chunk]:
    chunks: list[Chunk] = []
    headings: list[Block] = []
    pending: list[str] = []

    def flush() -> None:
        if pending:
            section = tuple(h.text for h in headings if h.text != document.title)
            chunks.append(make_chunk(document, section, "\n".join(pending), len(chunks)))
            pending.clear()

    for block in document.blocks:
        if block.kind == "heading":
            flush()
            headings = [h for h in headings if h.level < block.level] + [block]
            continue
        for piece in split_block(block, max_words):
            if pending and word_count("\n".join(pending)) + word_count(piece) > max_words:
                flush()
            pending.append(piece)
    flush()
    return chunks


def make_chunk(document: Document, section: tuple[str, ...], text: str, index: int) -> Chunk:
    chunk_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{document.doc_id}#{index}#{text}"))
    return Chunk(chunk_id, document.doc_id, document.title, section, text)


def split_block(block: Block, max_words: int) -> list[str]:
    prefix = "- " if block.kind == "list" else ""
    if word_count(block.text) <= max_words:
        return [prefix + block.text]
    if block.kind == "table":
        header, *rows = block.text.split("\n")
        budget = max(max_words - word_count(header), 1)
        return [f"{header}\n{part}" for part in pack(rows, budget, "\n")]
    return [prefix + part for part in pack(split_sentences(block.text), max_words, " ")]


def split_sentences(text: str) -> list[str]:
    return [s for s in SENTENCE_END.split(text) if s.strip()]


def pack(parts: list[str], max_words: int, joiner: str) -> list[str]:
    packed: list[str] = []
    current: list[str] = []
    for part in parts:
        if current and word_count(joiner.join(current)) + word_count(part) > max_words:
            packed.append(joiner.join(current))
            current = []
        current.append(part)
    if current:
        packed.append(joiner.join(current))
    return packed


def word_count(text: str) -> int:
    return len(text.split())
