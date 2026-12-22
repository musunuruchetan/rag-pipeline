"""Is the final answer right, and does the system admit when the documents do not say?

    uv run python evals/answer_eval.py            # whatever writer .env selects
    uv run python evals/answer_eval.py --tune     # show how min_relevance changes refusals

An answer counts as correct if one of its quotes comes from a chunk passage that contains
the expected phrase. This is a strict, model-free check. It cannot judge wording.
"""

import argparse
import re

from common import Question, load_questions, save

from docsrag.citations import normalize
from docsrag.config import Settings
from docsrag.pipeline import Answer, build_pipeline


def is_correct(question: Question, answer: Answer) -> bool:
    """A quote and the expected phrase must overlap: one contains the other."""
    quotes = [normalize(c.quote) for claim in answer.claims for c in claim.citations]
    phrases = [normalize(phrase) for phrase in question.evidence]
    return any(p in q or q in p for q in quotes for p in phrases)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tune", action="store_true")
    args = parser.parse_args()

    settings = Settings()
    pipeline = build_pipeline(settings)
    if pipeline.index.count() == 0:
        pipeline.ingest()
    questions = load_questions()

    if args.tune:
        tune(pipeline, [q for q in questions if q.split == "dev"])
        return

    results = {}
    for split in ("dev", "test"):
        part = [q for q in questions if q.split == split]
        answers = [(q, pipeline.ask(q.question)) for q in part]
        answerable = [(q, a) for q, a in answers if q.evidence]
        unanswerable = [(q, a) for q, a in answers if not q.evidence]
        results[split] = {
            "answerable": len(answerable),
            "correct": sum(is_correct(q, a) for q, a in answerable),
            "wrongly_refused": sum(not a.claims for _, a in answerable),
            "unanswerable": len(unanswerable),
            "correctly_refused": sum(not a.claims for _, a in unanswerable),
            "claims_removed_by_checks": sum(len(a.rejected) for _, a in answers),
            "writer_failures": sum(a.notice is not None for _, a in answers),
        }
        print(split, results[split])
        for q, a in answers:
            if bool(a.claims) != bool(q.evidence) or (a.claims and not is_correct(q, a)):
                text = " / ".join(claim.text for claim in a.claims) or a.status
                print(f"  {q.id}: {q.question}\n    -> {text[:200]}")
    name = re.sub(r"[^\w.-]+", "_", pipeline.writer.name)
    save(
        f"answers-{name}.json",
        {
            "writer": pipeline.writer.name,
            "min_relevance": settings.relevance_threshold(),
            "results": results,
        },
    )


def tune(pipeline, questions: list[Question]) -> None:
    scored = [(q, pipeline.retrieve(q.question)[0].score) for q in questions]
    print("min_relevance  answerable kept  unanswerable refused")
    for threshold in range(-8, 7):
        kept = [score >= threshold for q, score in scored if q.evidence]
        refused = [score < threshold for q, score in scored if not q.evidence]
        print(f"{threshold:>13}  {sum(kept):>8}/{len(kept)}  {sum(refused):>15}/{len(refused)}")


if __name__ == "__main__":
    main()
