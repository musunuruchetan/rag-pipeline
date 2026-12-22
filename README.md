# RAG pipeline with hybrid search

Ask a question about a folder of company documents. The answer comes back with citations, and
every citation is checked against the document before it is shown. If the documents do not
answer the question, the aim is to say so instead of guessing.

The sample documents are 40 pages of [GitLab's public handbook](https://gitlab.com/gitlab-com/content-sites/handbook)
(travel, benefits, security, incidents and so on, about 121,000 words). It runs without any API
key. Without a key it answers with exact quotes. With an Anthropic or OpenAI key it writes a
proper answer.

![A question about vulnerability deadlines, with lines to the 30 passages that the search found, colored by how they were found](docs/screenshot.png)

The map shows every passage as a sheet of paper in 3D. Ask a question and it plays the search:
what was found by meaning, by keywords or by both, what the reranker kept, and what the answer
quotes. Drag to turn it, and click a sheet to read it.

**[Try it in your browser](https://musunuruchetan.github.io/rag-pipeline/)**, with nothing to install.

## Run it

**With [uv](https://docs.astral.sh/uv/)** (Windows: `winget install astral-sh.uv`, then open a new terminal):

```
uv run docsrag serve
```

**Or with Docker:**

```
docker compose up --build
```

Then open http://localhost:8000. The first start installs packages, downloads two small models
(about 150 MB) and indexes the documents, so give it several minutes. Later starts are quick.

To get written answers, copy `.env.example` to `.env` and add one key. The `.env` file is in
`.gitignore`. Claude Opus 5.6, the default Anthropic model, requires 30-day data retention.

To use your own documents (`.md`, `.docx`, `.html`, or PDFs that contain real text), stop the
server, set `DOCS_DIR` in `.env` and run `uv run docsrag ingest`. You can also ask from the
terminal: `uv run docsrag ask "What is the hotel limit per night?"`

## How it works

```mermaid
flowchart LR
  D[Documents] --> P[Parse with Unstructured] --> C[Chunk by heading] --> Q[(Qdrant)]
  U[Question] --> V[Vector search] & B[BM25 keyword search]
  Q --- V & B
  V & B --> F[Merge the rankings] --> R[Rerank] --> T{Relevant enough?}
  T -- no --> N[No answer found]
  T -- yes --> W[Write an answer with quotes] --> K{Quotes really in the source?} --> A[Answer]
```

| Step | What it does | Code |
|---|---|---|
| Chunking | Splits at headings, up to 120 words, never through a table row. Each chunk is indexed with its page and section names, so "limit: $300" is still findable under "Hotels". | `chunking.py` |
| Hybrid search | Vector search finds the same meaning in other words. BM25 finds exact terms. Qdrant merges the two rankings by position (reciprocal rank fusion), because their scores are not comparable. | `index.py`, `bm25.py` |
| Reranking | A cross-encoder reads the question and each of the top 30 chunks together and keeps the best 6. Slower than search, more accurate. | `models.py` |
| 3D map | Reduces each passage's vector to three numbers (principal component analysis) for drawing. This keeps about 19% of the variation, so closeness on the map is only a rough guide. The search uses the full vectors. | `map.py`, `static/map.js` |
| Citation check | The writer must return a word-for-word quote for every sentence. Plain code, not another model, checks that the quote is in the source and that numbers in the sentence are in the quote. Sentences that fail are dropped. | `citations.py` |

## Results

Measured on 66 questions written for these pages: 52 with an answer in the documents and 14
without. Rerun with `uv run python evals/retrieval_eval.py` and `uv run python evals/answer_eval.py`.

### Search

| Search | Chunks by | Top 1 | Top 5 | Time |
|---|---|---|---|---|
| BM25 keywords | heading | 42% | 67% | 3 ms |
| BM25 keywords + reranking | heading | 65% | 81% | 448 ms |
| Vectors | heading | 60% | 92% | 32 ms |
| Vectors + reranking | heading | 69% | 88% | 570 ms |
| Hybrid | heading | 48% | 83% | 40 ms |
| **Hybrid + reranking (default)** | **heading** | **67%** | **88%** | **567 ms** |
| BM25 keywords | fixed size | 46% | 71% | 3 ms |
| BM25 keywords + reranking | fixed size | 60% | 81% | 366 ms |
| Vectors | fixed size | 50% | 92% | 8 ms |
| Vectors + reranking | fixed size | 62% | 87% | 434 ms |
| Hybrid | fixed size | 56% | 83% | 11 ms |
| Hybrid + reranking | fixed size | 62% | 87% | 485 ms |

*Top 1 / top 5: how often a chunk containing the answer is ranked there. Time is the median per
question on a 4-core machine.*

What this shows:

- **Reranking helps put the right chunk first**: top 1 went from 48% to 67% for hybrid search. It
  costs about half a second.
- **Hybrid search did not beat vector search here.** With 52 questions, the difference between
  hybrid with reranking and vector search alone is within noise in the top 5 (95% interval -15
  to +6 points). It clearly beat BM25 alone (+10 to +33 points). BM25 found all 14 exact-term
  questions and vector search 13 of 14, which is the case for keeping both, but one question is
  thin evidence.
- **Splitting by heading instead of fixed size** also made no clear difference in the top 5.

### Answers without an API key

| | Development half | Other half |
|---|---|---|
| Answerable, and a correct passage was quoted | 17 of 26 | 16 of 26 |
| Answerable, but wrongly said "not found" | 5 of 26 | 4 of 26 |
| Not in the documents, and said so | 5 of 7 | 6 of 7 |

Quote mode picks sentences that look like the question. It is often off target on questions
worded very differently from the documents, and that is the job a language model does better.

### Not measured

- **Answers written by Claude or GPT.** The code for both is tested against a local stand-in
  for their APIs, but no real answers have been scored.
- **Ragas scores** (faithfulness and context precision). `evals/ragas_eval.py` is ready and
  needs a key: `uv sync --group ragas`, then `uv run python evals/ragas_eval.py --limit 5`. It
  makes paid calls.

### How far to trust these numbers

- The questions are few, and were written for this project rather than collected from real users.
- Chunk size and the relevance cutoff were chosen on the development half. Search
  results for the other half were already visible when chunk size was chosen, so it is not a
  fully clean test.
- One label was corrected after a first run: a second passage also stated the hotel limit.

## The public demo

The demo is a static website on GitHub Pages, so it costs nothing to run and needs no key. The
documents are prepared with the Python code (`demo/build.py`). The browser then embeds the
question, searches, reranks and quotes by itself, with a JavaScript version of the search
(`demo/search.js`) and 8-bit copies of the same two models, about 60 MB, downloaded from
Hugging Face with the first question. Questions stay in the browser. On a
Windows laptop the first answer took 21 seconds, download included, and later ones 2 to 3.

On the 66 test questions it does nearly as well as the Python version:

| | Python | Demo |
|---|---|---|
| Top 1 | 35 of 52 | 34 of 52 |
| Top 5 | 46 of 52 | 45 of 52 |
| Correct passage quoted | 33 of 52 | 33 of 52 |
| Unanswerable, and said so | 11 of 14 | 11 of 14 |

`.github/workflows/pages.yml` rebuilds it on every push. To build it yourself:

```
uv run python demo/build.py
cd demo && npm ci && npm run bundle && npm run check
```

## Known limits

- The citation check proves that a quote is real and its numbers match. It cannot prove that the
  sentence means the same as the quote.
- The relevance cutoff is a weak signal: raising it refuses more bad questions but also more
  good ones. A language model gets a looser cutoff because it can also decline by itself.
- Scanned PDFs are not read, and there is no login or per-document access control. Add both
  before using it on private documents. The server listens on your own machine only by default.
- With a key set, the retrieved passages are sent to that provider.
- The map draws at most 5,000 passages. Without WebGL the page works without the map.
- `ingest` rebuilds the whole index. That takes a few minutes for this set and would need to
  become incremental for a large one.

## Development

```
uv run pytest
uv run ruff check .
```

The tests use a real in-memory Qdrant and small fake models, so they need no downloads or keys.

## Licence

The code is under the [MIT licence](LICENSE). The pages in `data/handbook` are unmodified copies
from GitLab's handbook, copyright GitLab B.V., under [its own MIT licence](data/handbook/LICENSE).
See [data/NOTICE.md](data/NOTICE.md).
`static/three.min.js` is a reduced build of [Three.js](https://threejs.org) 0.188, MIT licence. This project is not connected to GitLab.
