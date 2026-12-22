import argparse
import logging
from pathlib import Path

from .config import Settings


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="docsrag", description="Ask questions about a folder of documents."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="read the docs folder and rebuild the index")
    ingest.add_argument(
        "folder", nargs="?", type=Path, help="defaults to DOCS_DIR, the sample handbook"
    )
    serve = commands.add_parser("serve", help="start the web page and API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    ask = commands.add_parser("ask", help="ask one question in the terminal")
    ask.add_argument("question")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")

    if args.command == "serve":
        import uvicorn

        uvicorn.run("docsrag.api:create_app", factory=True, host=args.host, port=args.port)
        return

    from .pipeline import build_pipeline

    settings = Settings()
    if args.command == "ingest" and args.folder:
        settings = settings.model_copy(update={"docs_dir": args.folder})
    pipeline = build_pipeline(settings)

    if args.command == "ingest":
        documents, chunks = pipeline.ingest()
        print(f"Indexed {documents} documents as {chunks} chunks.")
        return

    if pipeline.index.count() == 0:
        pipeline.ingest()
    answer = pipeline.ask(args.question)
    if answer.notice:
        print(f"{answer.notice}\n")
    if not answer.claims:
        print("I could not find an answer to that in the documents.")
    for claim in answer.claims:
        marks = "".join(f"[{n}]" for n in sorted({c.source for c in claim.citations}))
        print(f"{claim.text} {marks}")
    cited = {c.source for claim in answer.claims for c in claim.citations}
    for number, item in enumerate(answer.sources, start=1):
        if number in cited:
            print(f"\n[{number}] {item.chunk.breadcrumb}\n    {item.chunk.doc_id}")
