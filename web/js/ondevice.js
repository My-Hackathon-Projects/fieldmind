import { Wllama } from "/vendor/wllama/index.js";

const ASSETS = { default: "/vendor/wllama/wllama.wasm" };
// Safari has neither JSPI nor wasm relaxed SIMD, so it needs the compat build.
const COMPAT = { wasm: "/vendor/wllama/compat/wllama.wasm" };
// The longest test entry with the activity prompt is about 1,240 tokens; every token of
// context costs KV cache memory, which a phone tab cannot spare.
const CONTEXT_TOKENS = 2048;
const NO_EARLIER = "none";
const REPLY_EXCERPT_CHARS = 200;
// The chosen token's log probability comes from the logits before the grammar, but is only
// reported with at least one alternative. One keeps the list to the most likely token: the longer
// lists the laptop reads can hold partial UTF-8 tokens, which wllama 4.0 fails to serialise.
const ALTERNATIVES = 1;
const PROBLEM_LABEL = "problem";
// The matcher below is a port of server/safety.py; both read the same term file, and a test runs
// the same cases through both.
const MODEL_REASON = "crew-convention model";
const SAFETY_REASON = "safety term";
const TOKEN = /([0-9]+(?:[.,][0-9]+)?)|([a-z]+)|([.;!?,\n])/g;
const BLANK = "";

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

function labelBody(system, user, label) {
  return { ...requestBody(system, user, [label]), logprobs: true, top_logprobs: ALTERNATIVES };
}

// P(label) from each label's first-token log probability, as the laptop computes it from its
// list of alternatives.
export function labelProbability(logprobs, label) {
  const total = Object.values(logprobs).reduce((sum, lp) => sum + Math.exp(lp), 0);
  if (!(total > 0)) throw new Error("The on-device model gave no label any probability");
  return Math.exp(logprobs[label]) / total;
}

export function clauses(text) {
  const result = [[]];
  for (const [, number, word, mark] of text.toLowerCase().matchAll(TOKEN)) {
    if (mark !== undefined) {
      if (result.at(-1).length) result.push([]);
    } else {
      result.at(-1).push(number ?? word);
    }
  }
  return result.filter((clause) => clause.length);
}

function phrase(text) {
  const tokens = clauses(text).flat();
  if (!tokens.length) throw new Error(`Safety phrase "${text}" has no words`);
  return tokens;
}

function term(item) {
  return { name: item.name, phrases: item.phrases.map(phrase), unless: new Set(item.unless ?? []) };
}

export function parseTerms(data) {
  const { negation, overpull } = data;
  return {
    before: new Set(negation.before),
    after: new Set(negation.after),
    window: negation.window,
    ignored: data.ignored.map(phrase),
    terms: data.terms.map(term),
    overpull: {
      term: term(overpull),
      units: new Set(overpull.units),
      minTonnes: overpull.min_tonnes,
    },
  };
}

function starts(clause, tokens) {
  const found = [];
  for (let i = 0; i + tokens.length <= clause.length; i += 1) {
    if (tokens.every((token, k) => clause[i + k] === token)) found.push(i);
  }
  return found;
}

function blankIgnored(clause, ignored) {
  const blanked = [...clause];
  for (const tokens of ignored) {
    for (const start of starts(blanked, tokens)) blanked.fill(BLANK, start, start + tokens.length);
  }
  return blanked;
}

function negated(clause, start, size, terms) {
  const ahead = clause.slice(Math.max(0, start - terms.window), start);
  const behind = clause.slice(start + size, start + size + terms.window);
  return ahead.some((t) => terms.before.has(t)) || behind.some((t) => terms.after.has(t));
}

function hits(clause, { phrases }, terms) {
  return phrases.flatMap((tokens) => starts(clause, tokens)
    .filter((start) => !negated(clause, start, tokens.length, terms)));
}

function tonnes(clause, units) {
  let most = 0;
  for (let i = 0; i + 1 < clause.length; i += 1) {
    if (/^[0-9]/.test(clause[i]) && units.has(clause[i + 1])) {
      most = Math.max(most, Number(clause[i].replace(",", ".")));
    }
  }
  return most;
}

function byPosition(a, b) {
  for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

// Names of the safety terms in the text, each once, in the order they first appear.
export function matchedTerms(text, terms) {
  const first = new Map();
  const split = clauses(text);
  const words = new Set(split.flat());
  split.forEach((raw, c) => {
    const clause = blankIgnored(raw, terms.ignored);
    const found = terms.terms.map((item) => [item, hits(clause, item, terms)]);
    const { overpull } = terms;
    if (tonnes(clause, overpull.units) >= overpull.minTonnes) {
      found.push([overpull.term, hits(clause, overpull.term, terms)]);
    }
    found.forEach(([item, at], order) => {
      const excluded = [...item.unless].some((word) => words.has(word));
      if (at.length && !first.has(item.name) && !excluded) {
        first.set(item.name, [c, Math.min(...at), order]);
      }
    });
  });
  return [...first.keys()].sort((a, b) => byPosition(first.get(a), first.get(b)));
}

// rules: { threshold, terms } where terms come from parseTerms.
export function decideProblem(probability, text, rules) {
  const terms = matchedTerms(text, rules.terms);
  const reasons = [
    ...(probability >= rules.threshold ? [MODEL_REASON] : []),
    ...(terms.length ? [SAFETY_REASON] : []),
  ];
  return { problem: reasons.length > 0, confidence: probability, reasons, terms };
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
// onDownloaded is called once the file is in the cache, just before it is loaded into memory.
// chat sends one chat request, in the shape the laptop sends to llama-server, to this model.
export async function loadModel(source, { onDownloaded = () => {}, ...options } = {}) {
  const wllama = new Wllama(ASSETS, { allowOffline: true });
  wllama.setCompat(COMPAT);
  const params = loadParams(options);
  const started = performance.now();
  try {
    if (typeof source === "string") {
      // What wllama's loadModelFromUrl does, in two steps, so the caller sees where they meet.
      const cached = await wllama.modelManager.getModelOrDownload({ url: source }, params);
      onDownloaded();
      await wllama.loadModel(cached, params);
    } else {
      onDownloaded();
      await wllama.loadModel([source], params);
    }
  } catch (err) {
    // A phone has little memory: free the workers before a retry loads a second copy.
    await wllama.exit();
    throw new Error(`Could not load the on-device model: ${err.message}`, { cause: err });
  }
  return {
    loadMs: performance.now() - started,
    threads: wllama.getNumThreads(),
    chat: (body) => wllama.createChatCompletion(body),
    unload: () => wllama.exit(),
  };
}

function excerpt(value) {
  return JSON.stringify(value).slice(0, REPLY_EXCERPT_CHARS);
}

// The label as the laptop reads it (server/llm.py): the reply text, which must be a label.
export function replyLabel(reply, labels) {
  const message = reply?.choices?.[0]?.message;
  if (!message) throw new Error(`The on-device model sent no reply: ${excerpt(reply)}`);
  const label = String(message.content ?? "").trim();
  if (!labels.includes(label)) {
    throw new Error(`The on-device model returned "${label}", which is not one of its labels`);
  }
  return label;
}

// model is { system, labels } from /api/ondevice; chat is a loaded model's chat.
export async function activityLabel(chat, model, input) {
  return replyLabel(await chat(requestBody(model.system, input, model.labels)), model.labels);
}

export async function problemProbability(chat, model, input) {
  const logprobs = {};
  for (const label of model.labels) {
    const reply = await chat(labelBody(model.system, input, label));
    const first = reply.choices?.[0]?.logprobs?.content?.[0];
    if (!first || !label.startsWith(first.token) || typeof first.logprob !== "number") {
      throw new Error(`On-device model sent no log probability for "${label}": `
        + `${excerpt(first ?? reply)}`);
    }
    logprobs[label] = first.logprob;
  }
  return labelProbability(logprobs, PROBLEM_LABEL);
}
