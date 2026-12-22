// The search of the Python version, step for step, for the public demo.
// Python is the original. demo/check.mjs measures how closely this follows it.
const RRF_K = 60; // index.py
const WORD = /[a-z0-9]+(?:[._-][a-z0-9]+)*/g; // bm25.py
const SENTENCE_END = /(?<=[.!?])\s+(?=[A-Z0-9"'(])/; // chunking.py
const QUOTED_CHUNKS = 3; // writers.py
const MAX_GAP = 1.5;

const breadcrumb = (chunk) => [chunk.title, ...chunk.section].join(" > ");
const indexedText = (chunk) => `${breadcrumb(chunk)} (${chunk.label})\n${chunk.text}`;

function best(scores, limit) {
  return [...scores].sort((a, b) => b[1] - a[1]).slice(0, limit).map(([index]) => index);
}

export function createSearch({ data, vectors, stem, embed, score }) {
  const { points, terms, settings, mean, axes, scale } = data;
  const stopwords = new Set(data.stopwords);
  const width = vectors.length / points.length;
  const lengths = points.map((_, i) => Math.hypot(...vectors.subarray(i * width, (i + 1) * width)));

  function tokenize(text) {
    const tokens = [];
    for (const [word] of text.toLowerCase().replace(/[’']/g, "").matchAll(WORD)) {
      const parts = word.split(/[._-]/);
      for (const part of parts.length > 1 ? [word, ...parts] : [word])
        if (!stopwords.has(part)) tokens.push(stem(part));
    }
    return tokens;
  }

  function searchKeywords(question) {
    const scores = new Map();
    for (const term of new Set(tokenize(question))) {
      const found = Object.hasOwn(terms, term) ? terms[term] : []; // index, weight, index, weight...
      const count = found.length / 2;
      const rarity = Math.log((points.length - count + 0.5) / (count + 0.5) + 1);
      for (let i = 0; i < found.length; i += 2)
        scores.set(found[i], (scores.get(found[i]) ?? 0) + rarity * found[i + 1]);
    }
    return best(scores, settings.candidates);
  }

  function searchMeaning(vector) {
    const scores = points.map((_, i) => {
      let sum = 0;
      for (let d = 0; d < width; d++) sum += vector[d] * vectors[i * width + d];
      return [i, sum / lengths[i]];
    });
    return best(scores, settings.candidates);
  }

  function merge(...lists) {
    const scores = new Map();
    for (const list of lists)
      list.forEach((index, rank) => scores.set(index, (scores.get(index) ?? 0) + 1 / (RRF_K + rank)));
    return best(scores, settings.candidates);
  }

  async function rank(question, items, text) {
    const scores = await score(question, items.map(text));
    return items.map((item, i) => ({ item, score: scores[i] })).sort((a, b) => b.score - a.score);
  }

  const place = (vector) => axes.map((axis) =>
    axis.reduce((sum, value, d) => sum + value * (vector[d] - mean[d]), 0) / scale);

  return async function ask(question) {
    const vector = await embed(question);
    const meaning = searchMeaning(vector);
    const keyword = searchKeywords(question);
    const candidates = await rank(question, merge(meaning, keyword), (i) => indexedText(points[i]));
    const kept = candidates.slice(0, settings.top_k);
    const position = (list, index) => (list.includes(index) ? list.indexOf(index) + 1 : null);

    let claims = [];
    if (kept.length && kept[0].score >= settings.min_relevance) {
      const options = kept.slice(0, QUOTED_CHUNKS).flatMap(({ item }, n) =>
        passages(points[item].text, n + 1).map((claim) => ({ claim, chunk: points[item] })));
      const ranked = await rank(question, options, (o) => `${breadcrumb(o.chunk)}\n${o.claim.text}`);
      claims = ranked.slice(0, 2).filter((r) => ranked[0].score - r.score <= MAX_GAP)
        .map((r) => r.item.claim);
    }
    return {
      status: claims.length ? "answered" : "no_evidence",
      claims,
      rejected: [], // every claim is copied from its source, so there is nothing to reject
      notice: null,
      sources: kept.map(({ item, score }, n) => ({ ...points[item], number: n + 1, score })),
      trace: {
        question: place(vector),
        searched: new Set([...meaning, ...keyword]).size,
        candidates: candidates.map(({ item }, n) => ({
          id: points[item].id,
          meaning_rank: position(meaning, item),
          keyword_rank: position(keyword, item),
          final_rank: n + 1,
        })),
      },
    };
  };
}

/** Sentences, list items and table rows, each as a claim that cites itself. */
function passages(text, source) {
  const claims = [];
  let header = null;
  for (const line of text.split("\n")) {
    if (line.includes(" | ")) {
      if (header === null) {
        header = line;
        continue;
      }
      const values = line.split(" | ");
      const cells = header.split(" | ").slice(0, values.length).map((name, i) => `${name}: ${values[i]}`);
      claims.push({ text: cells.join("; "), citations: [header, line].map((quote) => ({ source, quote })) });
    } else {
      header = null;
      for (const sentence of line.replace(/^- /, "").split(SENTENCE_END))
        if (sentence.trim().split(/\s+/).length >= 4)
          claims.push({ text: sentence, citations: [{ source, quote: sentence }] });
    }
  }
  return claims;
}
