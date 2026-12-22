import json
from dataclasses import dataclass
from pathlib import Path

from docsrag.chunking import Chunk
from docsrag.citations import normalize

HERE = Path(__file__).parent
RESULTS = HERE / "results"


@dataclass(frozen=True)
class Question:
    id: str
    split: str  # settings are tuned on "dev" and reported on "test"
    kind: str
    question: str
    doc: str | None
    evidence: list[str]  # any one of these phrases answers the question

    def answered_by(self, chunk: Chunk) -> bool:
        text = normalize(chunk.indexed_text)
        return any(normalize(phrase) in text for phrase in self.evidence)


def load_questions() -> list[Question]:
    with (HERE / "questions.jsonl").open(encoding="utf-8") as lines:
        return [Question(**json.loads(line)) for line in lines]


def save(name: str, data: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
