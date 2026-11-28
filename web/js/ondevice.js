import { Wllama } from "/vendor/wllama/index.js";

const ASSETS = { default: "/vendor/wllama/wllama.wasm" };
// Safari has neither JSPI nor wasm relaxed SIMD, so it needs the compat build.
const COMPAT = { wasm: "/vendor/wllama/compat/wllama.wasm" };
// The longest test entry with the activity prompt is about 1,240 tokens; every token of
// context costs KV cache memory, which a phone tab cannot spare.
const CONTEXT_TOKENS = 2048;
const NO_EARLIER = "none";
const REPLY_EXCERPT_CHARS = 200;

export function grammar(labels) {
  return `root ::= ${labels.map((label) => `"${label}"`).join(" | ")}`;
}

export function modelInput(comment, earlier) {
  const lines = earlier.filter(Boolean).map((text, i) => `${i + 1}. ${text}`);
  const history = lines.length ? lines.join("\n") : NO_EARLIER;
  return `Earlier entries in this report:\n${history}\n\nEntry to classify:\n${comment}`;
}

export function requestBody(system, user, labels) {
  return {
    messages: [{ role: "system", content: system }, { role: "user", content: user }],
    temperature: 0,
    max_tokens: Math.max(...labels.map((label) => label.length)),
    chat_template_kwargs: { enable_thinking: false },
    grammar: grammar(labels),
  };
}

function loadParams({ threads, gpuLayers = 0, onProgress }) {
  return {
    n_ctx: CONTEXT_TOKENS,
    n_parallel: 1,
    n_gpu_layers: gpuLayers,
    jinja: true,
    ...(threads ? { n_threads: threads } : {}),
    ...(onProgress ? { progressCallback: onProgress } : {}),
  };
}

// source is a URL ending in .gguf (cached in OPFS after the first download) or a Blob or File.
export async function loadClassifier(source, { system, labels, ...options }) {
  const wllama = new Wllama(ASSETS, { allowOffline: true });
  wllama.setCompat(COMPAT);
  const params = loadParams(options);
  const started = performance.now();
  try {
    if (typeof source === "string") await wllama.loadModelFromUrl(source, params);
    else await wllama.loadModel([source], params);
  } catch (err) {
    // A phone has little memory: free the workers before a retry loads a second copy.
    await wllama.exit();
    throw new Error(`Could not load the on-device model: ${err.message}`, { cause: err });
  }
  return {
    loadMs: performance.now() - started,
    threads: wllama.getNumThreads(),
    async classify(input) {
      const begun = performance.now();
      const reply = await wllama.createChatCompletion(requestBody(system, input, labels));
      const label = (reply.choices[0]?.message?.content ?? "").trim();
      if (!labels.includes(label)) {
        throw new Error(
          `On-device model returned "${label.slice(0, REPLY_EXCERPT_CHARS)}", not one of its labels`);
      }
      return { label, ms: performance.now() - begun };
    },
    unload: () => wllama.exit(),
  };
}
