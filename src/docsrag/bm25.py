"""BM25 as sparse vectors.

BM25 scores a document as: sum over query words of IDF(word) * TF(word, document).
The TF part depends only on the document, so it is computed here and stored as a sparse
vector. The IDF part changes whenever documents are added, so Qdrant applies it at query
time (the collection sets modifier=IDF).
"""

import hashlib
import re
from collections import Counter

from py_rust_stemmers import SnowballStemmer

K1 = 1.2  # how quickly repeating a word stops helping
B = 0.75  # how strongly long chunks are penalised

WORD = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*")
STOPWORDS = frozenset(
    "a an and any are as at be been but by can could did do does for from had has have how i if "
    "in into is it its me my no not of on or our should so than that the their them then there "
    "these they this to was we were what when where which who whom why will with would you your "
    "much many".split()
)

SparseVector = tuple[list[int], list[float]]


class BM25:
    def __init__(self) -> None:
        self._stemmer = SnowballStemmer("english")

    def tokenize(self, text: str) -> list[str]:
        tokens = []
        for word in WORD.findall(text.lower().replace("’", "").replace("'", "")):
            parts = re.split(r"[._-]", word)
            # Keep "sha-256" as one exact term and also index its parts.
            candidates = [word, *parts] if len(parts) > 1 else [word]
            tokens += [self._stemmer.stem_word(w) for w in candidates if w not in STOPWORDS]
        return tokens

    def weigh(self, texts: list[str]) -> list[dict[str, float]]:
        """The TF part of the score, for every word of every document."""
        tokenized = [self.tokenize(text) for text in texts]
        average_length = sum(map(len, tokenized)) / max(len(tokenized), 1) or 1
        weights = []
        for tokens in tokenized:
            length_penalty = K1 * (1 - B + B * len(tokens) / average_length)
            weights.append(
                {
                    term: count * (K1 + 1) / (count + length_penalty)
                    for term, count in Counter(tokens).items()
                }
            )
        return weights

    def encode_documents(self, texts: list[str]) -> list[SparseVector]:
        vectors = []
        for weights in self.weigh(texts):
            by_id = {_term_id(term): weight for term, weight in weights.items()}
            vectors.append((list(by_id), list(by_id.values())))
        return vectors

    def encode_query(self, text: str) -> SparseVector:
        ids = sorted({_term_id(term) for term in self.tokenize(text)})
        return ids, [1.0] * len(ids)


def _term_id(term: str) -> int:
    """Qdrant wants integer dimensions, so each word becomes a 32-bit hash."""
    return int.from_bytes(hashlib.blake2b(term.encode(), digest_size=4).digest(), "big")
