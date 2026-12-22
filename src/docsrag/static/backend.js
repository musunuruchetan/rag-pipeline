// Where the page gets its answers: the API of this server. The public demo swaps this file
// for demo/backend.js, which does the same work inside the browser.
export const FAILED =
  "The question could not be answered. Check that the server is running, then ask again.";

async function call(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

export async function about() {
  const { writer } = await call("/api/health");
  if (writer !== "extractive") return null;
  return "No AI key is set, so answers are the closest quotes from the documents.";
}

export const map = () => call("/api/map");

export const ask = (question) => call("/api/ask", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ question, trace: true }),
});
