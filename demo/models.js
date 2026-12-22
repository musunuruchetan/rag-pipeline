// The same two models as the Python version, in their 8-bit form to keep the download small.
const EMBEDDER = ["Xenova/bge-small-en-v1.5", "ea104dacec62c0de699686887e3f920caeb4f3e3"];
const RERANKER = ["Xenova/ms-marco-MiniLM-L-6-v2", "a09144355adeed5f58c8ed011d209bf8ee5a1fec"];
const BATCH = 8;

/** Takes the library as an argument, so that check.mjs can run this file in Node. */
export async function loadModels(library, onDownload = () => {}) {
  const files = new Map();
  const progress_callback = ({ status, file, name, loaded, total }) => {
    if (status !== "progress" || !file.endsWith(".onnx")) return;
    files.set(name + file, { loaded, total });
    if (files.size < 2) return; // the total is only known once both have started
    const all = [...files.values()];
    onDownload(all.reduce((sum, f) => sum + f.loaded, 0), all.reduce((sum, f) => sum + f.total, 0));
  };
  const settings = ([, revision]) => ({ revision, dtype: "q8", progress_callback });

  const words = ([name, revision]) => library.AutoTokenizer.from_pretrained(name, { revision });

  const [splitQuestion, embedder, splitPair, reranker] = await Promise.all([
    words(EMBEDDER),
    library.AutoModel.from_pretrained(EMBEDDER[0], settings(EMBEDDER)),
    words(RERANKER),
    library.AutoModelForSequenceClassification.from_pretrained(RERANKER[0], settings(RERANKER)),
  ]);

  return {
    async embed(text) {
      const { last_hidden_state: output } = await embedder(splitQuestion(text, { truncation: true }));
      const vector = output.data.slice(0, output.dims[2]); // the first token stands for the text
      const length = Math.hypot(...vector);
      return vector.map((value) => value / length);
    },
    async score(question, texts) {
      // Texts of similar length go together, because short ones are padded to the longest.
      const order = texts.map((_, i) => i).sort((a, b) => texts[a].length - texts[b].length);
      const scores = new Array(texts.length);
      for (let start = 0; start < order.length; start += BATCH) {
        const batch = order.slice(start, start + BATCH);
        const inputs = splitPair(batch.map(() => question), {
          text_pair: batch.map((i) => texts[i]), padding: true, truncation: true,
        });
        const { logits } = await reranker(inputs);
        batch.forEach((i, n) => { scores[i] = logits.data[n]; });
      }
      return scores;
    },
  };
}
