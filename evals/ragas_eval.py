"""Ragas scores from a language model acting as judge. Needs a key and costs money.

    uv sync --group ragas
    uv run python evals/ragas_eval.py --limit 5

Faithfulness: is every statement in the answer supported by the retrieved text?
Context precision: are the useful chunks ranked first?

These cover what the string checks in docsrag/citations.py cannot: meaning.
"""

import argparse
import asyncio
import os
import statistics

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")

import anthropic
import openai
from common import load_questions, save
from ragas.llms import llm_factory
from ragas.metrics.collections import ContextPrecisionWithReference, Faithfulness

from docsrag.config import Settings
from docsrag.pipeline import build_pipeline


def create_judge(settings: Settings):
    provider = settings.resolved_provider()
    options = {"max_tokens": 8000}
    if provider == "anthropic":
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        return llm_factory(settings.anthropic_model, provider="anthropic", client=client, **options)
    if provider == "openai":
        client = openai.AsyncOpenAI(api_key=settings.openai_api_key)
        return llm_factory(settings.openai_model, client=client, **options)
    raise SystemExit("Set ANTHROPIC_API_KEY or OPENAI_API_KEY in .env first.")


async def run(limit: int) -> None:
    settings = Settings()
    judge = create_judge(settings)
    pipeline = build_pipeline(settings)
    if pipeline.index.count() == 0:
        pipeline.ingest()
    faithfulness = Faithfulness(llm=judge)
    precision = ContextPrecisionWithReference(llm=judge)

    rows = []
    questions = [q for q in load_questions() if q.evidence and q.split == "test"][:limit]
    for question in questions:
        answer = pipeline.ask(question.question)
        if not answer.claims:
            continue
        contexts = [item.chunk.indexed_text for item in answer.sources]
        response = " ".join(claim.text for claim in answer.claims)
        faithful = await faithfulness.ascore(
            user_input=question.question, response=response, retrieved_contexts=contexts
        )
        precise = await precision.ascore(
            user_input=question.question,
            reference=question.evidence[0],
            retrieved_contexts=contexts,
        )
        rows.append(
            {
                "id": question.id,
                "faithfulness": faithful.value,
                "context_precision": precise.value,
            }
        )
        print(rows[-1])
    if not rows:
        raise SystemExit("No questions were answered, so there is nothing to score.")
    means = {
        name: statistics.fmean(row[name] for row in rows)
        for name in ("faithfulness", "context_precision")
    }
    print(means)
    save(
        "ragas.json",
        {"writer": pipeline.writer.name, "asked": len(questions), "mean": means, "rows": rows},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10, help="questions to score")
    asyncio.run(run(parser.parse_args().limit))
