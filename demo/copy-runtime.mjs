// The WebAssembly program that runs the models is a separate file next to the bundle.
import { copyFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const runtime = dirname(createRequire(createRequire(import.meta.url).resolve("@huggingface/transformers"))
  .resolve("onnxruntime-web"));
const target = new URL("../_site/runtime/", import.meta.url).pathname;
mkdirSync(target, { recursive: true });
for (const name of ["ort-wasm-simd-threaded.mjs", "ort-wasm-simd-threaded.wasm"])
  copyFileSync(join(runtime, name), join(target, name));
