"""Check every claim against the text it cites before anyone sees it.

A claim is kept only if at least one of its quotes really appears in the source it names,
and every number in the claim appears in those quotes. These checks are plain string
comparisons: cheap, repeatable, and impossible for a model to talk its way past.

They do not prove that a quote *means* what the claim says. That needs a model, and is
measured offline with Ragas faithfulness (evals/ragas_eval.py).
"""

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

from .chunking import Chunk

MIN_QUOTE_WORDS = 3
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
TYPOGRAPHY = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "‑": "-"})


class Citation(BaseModel):
    source: int = Field(description="Number of the source, as given in its id attribute")
    quote: str = Field(description="Words copied exactly from that source")


class Claim(BaseModel):
    text: str = Field(description="One sentence of the answer")
    citations: list[Citation]


class Draft(BaseModel):
    """What a language model returns, before it has been checked."""

    answerable: bool = Field(description="False if the sources do not contain the answer")
    claims: list[Claim]


@dataclass(frozen=True)
class RejectedClaim:
    text: str
    reason: str


def check_claims(
    claims: list[Claim], sources: list[Chunk]
) -> tuple[list[Claim], list[RejectedClaim]]:
    kept, rejected = [], []
    for claim in claims:
        valid = [c for c in claim.citations if quote_is_real(c, sources)]
        if not valid:
            rejected.append(RejectedClaim(claim.text, "Its quote is not in the source it cites."))
            continue
        quoted = set().union(*(numbers(c.quote) for c in valid))
        if missing := numbers(claim.text) - quoted:
            listed = ", ".join(f"{n:g}" for n in sorted(missing))
            rejected.append(RejectedClaim(claim.text, f"Not in the quoted text: {listed}."))
            continue
        kept.append(Claim(text=claim.text, citations=valid))
    return kept, rejected


def quote_is_real(citation: Citation, sources: list[Chunk]) -> bool:
    if not 1 <= citation.source <= len(sources):
        return False
    quote = normalize(citation.quote)
    # Short table rows such as "International | $150" are fine. A lone word or number is not.
    minimum = MIN_QUOTE_WORDS - 1 if numbers(quote) else MIN_QUOTE_WORDS
    if len(quote.split()) < minimum:
        return False
    return quote in normalize(sources[citation.source - 1].indexed_text)


def normalize(text: str) -> str:
    """Ignore differences in case, spacing, quote marks and table or Markdown symbols."""
    return " ".join(re.sub(r"[|*_`]", " ", text.translate(TYPOGRAPHY).lower()).split())


def numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}
