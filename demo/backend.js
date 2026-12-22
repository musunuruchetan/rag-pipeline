// Answers questions inside the browser. The work happens in worker.js, so the map keeps moving.
export const FAILED =
  "The question could not be answered. Check your connection, reload the page and ask again.";

const data = fetch("./data.json").then((response) => {
  if (!response.ok) throw new Error(response.status);
  return response.json();
});
const waiting = new Map();
let worker = null;
let asked = 0;

function start() {
  worker = new Worker("./worker.js", { type: "module" });
  worker.onmessage = ({ data: { id, progress, result, error } }) => {
    const request = waiting.get(id);
    if (!request) return;
    if (progress) return request.onProgress(progress);
    waiting.delete(id);
    if (error) request.reject(new Error(error));
    else request.resolve(result);
  };
  worker.onerror = (event) => {
    for (const request of waiting.values()) request.reject(new Error(event.message));
    waiting.clear();
    worker = null; // the next question tries again
  };
}

export const about = async () =>
  "This demo runs inside your browser and shows the closest quotes. Your first question downloads two small models (about 60 MB).";

export const map = () => data;

export function ask(question, onProgress) {
  if (!worker) start();
  const id = ++asked;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject, onProgress });
    worker.postMessage({ id, question });
  });
}
