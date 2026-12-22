import pytest

from docsrag.chunking import Chunk
from docsrag.citations import Citation, Claim, check_claims

SOURCES = [
    Chunk("1", "a.md", "Travel", ("Hotels",), "Hotels are paid up to $1,500 USD per week."),
    Chunk("2", "b.md", "Bugs", (), "Severity | Deadline\nHigh | 30 days"),
]


def check(text, *citations):
    claim = Claim(text=text, citations=[Citation(source=s, quote=q) for s, q in citations])
    return check_claims([claim], SOURCES)


@pytest.mark.parametrize(
    "text, source, quote",
    [
        ("Hotels cost up to $1500 a week.", 1, "up to $1,500 USD per week"),
        ("Hotels cost up to $1,500.", 1, "HOTELS are  paid up to $1,500"),
        ("High bugs have 30 days.", 2, "High | 30 days"),
    ],
)
def test_good_claims_are_kept(text, source, quote):
    kept, rejected = check(text, (source, quote))
    assert len(kept) == 1 and not rejected


@pytest.mark.parametrize(
    "source, quote",
    [
        (1, "Hotels are always free of charge"),  # invented
        (2, "Hotels are paid up to $1,500"),  # real words, wrong source
        (9, "Hotels are paid up to $1,500"),  # source does not exist
        (0, "High | 30 days"),  # must not wrap around to the last source
        (1, "Hotels"),  # too short to prove anything
        (2, "30"),  # a number alone matches almost anything
        (1, ""),
    ],
)
def test_bad_quotes_are_rejected(source, quote):
    kept, rejected = check("Hotels are paid.", (source, quote))
    assert not kept
    assert "quote" in rejected[0].reason


def test_number_that_is_not_in_the_quote_is_rejected():
    kept, rejected = check("Hotels cost up to $2,000.", (1, "Hotels are paid up to $1,500"))
    assert not kept
    assert rejected[0].reason == "Not in the quoted text: 2000."


def test_bad_citation_is_dropped_but_a_good_one_saves_the_claim():
    kept, _ = check("High bugs have 30 days.", (1, "made up words here"), (2, "High | 30 days"))
    assert [c.source for c in kept[0].citations] == [2]


def test_claim_without_citations_is_rejected():
    kept, rejected = check("Trust me.")
    assert not kept and rejected
