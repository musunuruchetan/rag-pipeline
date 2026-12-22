// Scores the demo's search on the test questions, the same way as evals/ does for Python.
//
//     uv run python demo/build.py
//     cd demo && npm ci && npm run check
import { readFileSync, writeFileSync } from "node:fs";
import * as library from "@huggingface/transformers";
import snowball from "snowball-stemmers";
import { loadModels } from "./models.js";
import { createSearch } from "./search.js";

const file = (path) => readFileSync(new URL(`../${path}`, import.meta.url));
const data = JSON.parse(file("_site/data.json"));
const vectors = new Int8Array(file("_site/vectors.bin"));
const questions = file("evals/questions.jsonl").toString().trim().split("\n").map((line) => JSON.parse(line));
const ask = createSearch({
  data, vectors, stem: snowball.newStemmer("english").stem, ...(await loadModels(library)),
});

// The same comparison as normalize() in citations.py.
const normalize = (text) => text
  .replace(/[’‘]/g, "'").replace(/[“”]/g, '"').replace(/[–—‑]/g, "-")
  .toLowerCase().replace(/[|*_`]/g, " ").split(/\s+/).filter(Boolean).join(" ");
const labels = new Map(data.points.map((p) => [p.id, p]));
const fullText = (p) => normalize(`${[p.title, ...p.section].join(" > ")} (${p.label})\n${p.text}`);

const total = { answerable: 0, hit_at_1: 0, hit_at_5: 0, correct: 0, wrongly_refused: 0, unanswerable: 0, correctly_refused: 0 };
const answers = [];
for (const { id, question, evidence } of questions) {
  const result = await ask(question);
  answers.push({ id, sources: result.sources.map((s) => s.id), claims: result.claims.map((c) => c.text) });
  if (!evidence.length) {
    total.unanswerable++;
    total.correctly_refused += !result.claims.length;
    continue;
  }
  const phrases = evidence.map(normalize);
  const rank = result.trace.candidates.findIndex((c) => phrases.some((p) => fullText(labels.get(c.id)).includes(p)));
  const quotes = result.claims.flatMap((c) => c.citations.map((q) => normalize(q.quote)));
  total.answerable++;
  total.hit_at_1 += rank === 0;
  total.hit_at_5 += rank >= 0 && rank < 5;
  total.correct += quotes.some((q) => phrases.some((p) => p.includes(q) || q.includes(p)));
  total.wrongly_refused += !result.claims.length;
}
console.log(total);
writeFileSync(new URL("../evals/results/demo.json", import.meta.url), JSON.stringify(total, null, 2) + "\n");
if (process.argv[2]) writeFileSync(process.argv[2], JSON.stringify(answers));
