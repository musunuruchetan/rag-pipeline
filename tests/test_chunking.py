from docsrag.chunking import chunk_document, word_count
from docsrag.loading import Block, Document


def chunks_of(*blocks, max_words=220, doc_id="a.md"):
    return chunk_document(Document(doc_id, "Policy", list(blocks)), max_words)


def test_chunks_follow_headings_and_keep_the_breadcrumb():
    chunks = chunks_of(
        Block("heading", "Travel", 1),
        Block("heading", "Hotels", 2),
        Block("text", "Up to $300."),
        Block("heading", "Flights", 2),
        Block("text", "Economy only."),
        Block("heading", "Security", 1),
        Block("text", "Lock your screen."),
    )
    assert [c.breadcrumb for c in chunks] == [
        "Policy > Travel > Hotels",
        "Policy > Travel > Flights",
        "Policy > Security",
    ]


def test_long_text_splits_between_sentences_without_losing_any():
    sentences = [f"Rule number {n} applies to everyone." for n in range(40)]
    chunks = chunks_of(Block("text", " ".join(sentences)), max_words=30)
    assert len(chunks) > 1
    assert all(word_count(c.text) <= 30 for c in chunks)
    assert " ".join(c.text for c in chunks) == " ".join(sentences)


def test_split_table_repeats_its_header():
    rows = "\n".join(f"Level {n} | {n} days" for n in range(30))
    chunks = chunks_of(Block("table", f"Severity | Deadline\n{rows}"), max_words=40)
    assert len(chunks) > 1
    assert all(c.text.startswith("Severity | Deadline\n") for c in chunks)


def test_ids_are_stable_and_unique():
    blocks = [Block("text", "Same."), Block("heading", "B", 1), Block("text", "Same.")]
    first, second = chunks_of(*blocks), chunks_of(*blocks)
    assert first == second
    assert len({c.chunk_id for c in first}) == 2


def test_file_name_is_indexed():
    [chunk] = chunks_of(Block("text", "12% of salary."), doc_id="benefits/pty-australia.md")
    assert "pty australia" in chunk.indexed_text
    [chunk] = chunks_of(Block("text", "Call this number."), doc_id="finance/travel/_index.md")
    assert "travel" in chunk.indexed_text
