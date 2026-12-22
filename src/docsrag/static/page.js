const EXAMPLES = [
  "What is the hotel limit per night?",
  "My company laptop was stolen, who do I tell?",
  "How long do we have to fix a medium severity vulnerability?",
  "What is the pet insurance reimbursement limit?",
];
const STEP_MS = 1900;
const $ = (id) => document.getElementById(id);
const still = matchMedia("(prefers-reduced-motion: reduce)");
const path = (chunk) => [chunk.title, ...chunk.section].join(" > ");

let map = null; // stays null if the browser cannot draw it. Everything else still works.
let timers = [];

// Document text is only ever added as text, never as HTML.
function element(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

for (const example of EXAMPLES) {
  const button = element("button", example);
  button.type = "button";
  button.onclick = () => {
    $("question").value = example;
    ask(example);
  };
  $("examples").append(button);
}

$("form").onsubmit = (event) => {
  event.preventDefault();
  ask($("question").value.trim());
};

fetch("/api/health").then((r) => r.json()).then(({ writer }) => {
  if (writer === "extractive")
    $("about").textContent = "No AI key is set, so answers are the closest quotes from the documents.";
}).catch(() => {});

async function ask(question) {
  $("submit").disabled = true;
  $("sources").replaceChildren();
  $("answer").replaceChildren(element("p", "Searching the documents…", "soft"));
  read(null);
  leaveSearch();
  try {
    const response = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, trace: map !== null }),
    });
    if (!response.ok) throw new Error(response.status);
    const result = await response.json();
    show(result);
    if (map && result.trace) showSearch(result);
  } catch (error) {
    console.error(error);
    $("answer").replaceChildren(
      element("p", "The question could not be answered. Check that the server is running, then ask again.", "warn"));
  } finally {
    $("submit").disabled = false;
  }
}

// ---- Answer and sources

function show(result) {
  const answer = $("answer");
  answer.replaceChildren();
  if (result.notice) answer.append(element("p", result.notice, "warn"));
  if (result.status === "no_evidence") {
    answer.append(element("p", "The documents do not answer this. The closest pages are below."));
  } else if (result.status === "failed_checks") {
    answer.append(element("p", "An answer was written, but it did not match its sources, so it is not shown."));
  }
  for (const claim of result.claims) {
    const line = element("p", claim.text + " ");
    for (const number of new Set(claim.citations.map((c) => c.source))) {
      const button = element("button", number, "cite");
      button.setAttribute("aria-label", `Open source ${number}`);
      button.onclick = () => {
        const source = $(`source-${number}`);
        source.open = true;
        source.scrollIntoView({ block: "nearest" });
      };
      line.append(button);
    }
    answer.append(line);
  }
  if (result.rejected.length && result.claims.length) {
    const count = result.rejected.length;
    answer.append(element("p", `${count} ${count === 1 ? "sentence was" : "sentences were"} removed because the source did not support it.`, "soft"));
  }

  const quotes = quotesBySource(result);
  const cited = result.sources.filter((s) => quotes[s.number]);
  const shown = cited.length ? cited : result.sources.slice(0, 3);
  if (!shown.length) return;
  $("sources").append(element("h2", cited.length ? "Sources" : "Closest pages"));
  for (const source of shown) {
    const details = element("details");
    details.id = `source-${source.number}`;
    details.append(element("summary", `${source.number}. ${path(source)}`));
    const body = element("div", "", "body");
    highlight(body, source.text, quotes[source.number] ?? []);
    body.append(element("div", source.document, "path"));
    details.append(body);
    $("sources").append(details);
  }
}

function quotesBySource(result) {
  const quotes = {};
  for (const claim of result.claims)
    for (const c of claim.citations) (quotes[c.source] ??= []).push(c.quote);
  return quotes;
}

function highlight(node, text, quotes) {
  const ranges = quotes.map((q) => [text.indexOf(q), q.length])
    .filter(([start]) => start >= 0).sort((a, b) => a[0] - b[0]);
  let position = 0;
  for (const [start, length] of ranges) {
    if (start < position) continue;
    node.append(text.slice(position, start), element("mark", text.slice(start, start + length)));
    position = start + length;
  }
  node.append(text.slice(position));
}

// ---- The search, step by step on the map

function showSearch(result) {
  const { question, searched, candidates } = result.trace;
  const numbers = new Map(result.sources.map((s) => [s.id, s.number]));
  const quotes = quotesBySource(result);
  const items = candidates.map((c) => ({
    id: c.id,
    kind: c.meaning_rank && c.keyword_rank ? "both" : c.meaning_rank ? "meaning" : "keyword",
    source: numbers.get(c.id) ?? null,
    quoted: Boolean(quotes[numbers.get(c.id)]),
  }));
  const quoted = items.filter((item) => item.quoted).length;
  const captions = {
    found: `Two searches found ${searched} different passages. These ${items.length} ranked best when the lists were merged.`,
    kept: `A second model read the question with each passage and kept the best ${numbers.size}.`,
    quoted: quoted
      ? `The answer quotes ${quoted} of them. Each quote was checked against its passage.`
      : "None of them was good enough to quote, so no answer is given.",
  };
  const counts = { found: items.length, kept: numbers.size, quoted };

  map.show(question, items);
  for (const kind of ["both", "meaning", "keyword"])
    $(`count-${kind}`).textContent = items.filter((item) => item.kind === kind).length;
  for (const button of document.querySelectorAll("#steps [data-step]")) {
    button.querySelector("b").textContent = counts[button.dataset.step];
    button.onclick = () => {
      stopSteps();
      step(button.dataset.step);
    };
  }
  $("search").hidden = false;
  $("hint").hidden = true;

  function step(name) {
    map.setStage(name);
    $("caption").textContent = captions[name];
    for (const button of document.querySelectorAll("#steps [data-step]"))
      button.setAttribute("aria-pressed", button.dataset.step === name);
  }
  if (still.matches) return step("quoted");
  step("found");
  timers = [setTimeout(step, STEP_MS, "kept"), setTimeout(step, STEP_MS * 2, "quoted")];
}

function stopSteps() {
  timers.forEach(clearTimeout);
  timers = [];
}

function leaveSearch() {
  stopSteps();
  map?.clear();
  $("search").hidden = true;
  $("hint").hidden = false;
}

// ---- Pointing at a sheet and reading it

function point(chunk, event) {
  const tip = $("tip");
  tip.hidden = !chunk;
  if (!chunk) return;
  tip.textContent = path(chunk);
  const box = $("view").getBoundingClientRect();
  const left = Math.min(event.clientX - box.left + 14, box.width - tip.offsetWidth - 8);
  const below = event.clientY - box.top + 16;
  const fits = below + tip.offsetHeight < box.height;
  tip.style.left = `${Math.max(8, left)}px`;
  tip.style.top = `${fits ? below : event.clientY - box.top - tip.offsetHeight - 10}px`;
}

function read(chunk) {
  $("reader").hidden = !chunk;
  if (!map) return;
  map.select(chunk?.id);
  if (!chunk) return;
  $("reader-title").textContent = path(chunk);
  $("reader-text").textContent = chunk.text;
  $("reader-text").scrollTop = 0;
  $("reader-path").textContent = chunk.document;
}

$("reader-close").onclick = () => read(null);
$("clear").onclick = () => {
  leaveSearch();
  map.reset();
};
$("reset").onclick = () => map.reset();
addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !$("reader").hidden) read(null);
});

async function startMap() {
  const [{ createMap }, response] = await Promise.all([import("./map.js"), fetch("/api/map")]);
  if (!response.ok) throw new Error(response.status);
  const { kept, points } = await response.json();
  document.body.classList.add("with-map");
  map = createMap({
    container: $("view"), labels: $("labels"), points, onHover: point, onSelect: read,
  });
  $("hint").textContent =
    `Each sheet is one of ${points.length.toLocaleString("en")} passages, placed by meaning. ` +
    `Three dimensions show ${Math.round(kept * 100)}% of the detail that the search uses. ` +
    "Drag to turn, scroll or pinch to zoom, click a sheet to read it.";
}

startMap().catch((error) => {
  console.warn("The map is not available:", error);
  map = null;
  document.body.classList.remove("with-map");
});
