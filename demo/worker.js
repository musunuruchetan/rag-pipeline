// Loads the two models and answers questions with search.js.
import {
  AutoModel, AutoModelForSequenceClassification, AutoTokenizer, env,
} from "@huggingface/transformers";
import snowball from "snowball-stemmers";
import { createSearch } from "./search.js";
import { loadModels } from "./models.js";

env.backends.onnx.wasm.wasmPaths = {
  mjs: new URL("./runtime/ort-wasm-simd-threaded.mjs", import.meta.url).href,
  wasm: new URL("./runtime/ort-wasm-simd-threaded.wasm", import.meta.url).href,
};

const get = async (path) => {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response;
};

let current = null; // the question that is being answered, for progress messages
const tell = (progress) => postMessage({ id: current, progress });

async function load() {
  const [data, vectors, models] = await Promise.all([
    get("./data.json").then((r) => r.json()),
    get("./vectors.bin").then((r) => r.arrayBuffer()),
    loadModels({ AutoModel, AutoModelForSequenceClassification, AutoTokenizer }, (done, total) =>
      tell(`Downloading the search models, ${Math.round(done / 1e6)} of ${Math.round(total / 1e6)} MB. This happens once.`)),
  ]);
  const { stem } = snowball.newStemmer("english");
  return createSearch({ data, vectors: new Int8Array(vectors), stem, ...models });
}

let ready = null;
let queue = Promise.resolve();
onmessage = ({ data: { id, question } }) => {
  queue = queue.then(async () => {
    current = id;
    try {
      ready ??= load();
      const ask = await ready;
      tell("Reading the closest passages…");
      postMessage({ id, result: await ask(question) });
    } catch (error) {
      ready = null; // so that a failed download can be tried again
      postMessage({ id, error: String(error) });
    }
  });
};
