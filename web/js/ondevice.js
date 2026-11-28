import { Wllama } from "/vendor/wllama/index.js";

const ASSETS = { default: "/vendor/wllama/wllama.wasm" };
// Safari has neither JSPI nor wasm relaxed SIMD, so it needs the compat build.
const COMPAT = { wasm: "/vendor/wllama/compat/wllama.wasm" };
// The longest test entry with the activity prompt is about 1,240 tokens; every token of
// context costs KV cache memory, which a phone tab cannot spare.
const CONTEXT_TOKENS = 2048;
const NO_EARLIER = "none";
const REPLY_EXCERPT_CHARS = 200;
// As in pipeline/inference/chat.py: the first token's alternatives come from the logits before
// the grammar, so both labels appear even when the grammar forces one.
const TOP_LOGPROBS = 20;
export const PROBLEM_LABEL = "problem";
// The matcher below is a port of server/safety.py; both read the same term file, and a test runs
// the same cases through both.
export const MODEL_REASON = "crew-convention model";
export const SAFETY_REASON = "safety term";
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

export function scoredRequestBody(system, user, labels) {
  return { ...requestBody(system, user, labels), logprobs: true, top_logprobs: TOP_LOGPROBS };
}

export function labelProbability(reply, label, labels) {
  const top = reply?.choices?.[0]?.logprobs?.content?.[0]?.top_logprobs;
  if (!Array.isArray(top)) {
    throw new Error("The on-device model sent no first-token probabilities");
  }
  const mass = Object.fromEntries(labels.map((name) => [name, 0]));
  for (const { token, logprob } of top) {
    const owner = labels.find((name) => token && name.startsWith(token));
    if (owner !== undefined) mass[owner] += Math.exp(logprob);
  }
  const total = Object.values(mass).reduce((sum, value) => sum + value, 0);
  if (total === 0) {
    throw new Error(`No first-token candidate starts any of the labels ${labels.join(", ")}`);
  }
  return mass[label] / total;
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
      const reply = await wllama.createChatCompletion(scoredRequestBody(system, input, labels));
      const label = (reply.choices[0]?.message?.content ?? "").trim();
      if (!labels.includes(label)) {
        throw new Error(
          `On-device model returned "${label.slice(0, REPLY_EXCERPT_CHARS)}", not one of its labels`);
      }
      const probability = labelProbability(reply, PROBLEM_LABEL, labels);
      return { label, probability, ms: performance.now() - begun };
    },
    unload: () => wllama.exit(),
  };
}
