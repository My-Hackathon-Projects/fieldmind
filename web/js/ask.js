import { LAPTOP_EVENT, UNREACHABLE, isLaptopReachable, postJson, request } from "./api.js";
import { bindDictation } from "./dictation.js";
import {
  ASK_AWAY, SPEECH_AWAY, byId, entryItem, formatMs, showError, showStatus,
} from "./ui.js";

const CITATION = /\[(\d+)\]/g;
const MAX_TTS_CHARS = 1200;
const SILENCE_RATE_HZ = 8000;
const SILENCE_SAMPLES = 800;
const SOURCE_PREFIX = "source";
let silenceUrl = "";
const spokenUrls = new WeakMap();

// A 16-bit mono PCM WAV of silence. CSP forbids data: media, so it is played from a blob URL.
function silentWav() {
  const headerBytes = 44;
  const fmtChunkBytes = 16;
  const pcmFormat = 1;
  const channels = 1;
  const bytesPerSample = 2;
  const bitsPerByte = 8;
  const dataBytes = SILENCE_SAMPLES * bytesPerSample;
  const view = new DataView(new ArrayBuffer(headerBytes + dataBytes));
  const ascii = (offset, text) => {
    [...text].forEach((char, i) => view.setUint8(offset + i, char.charCodeAt(0)));
  };
  ascii(0, "RIFF");
  view.setUint32(4, headerBytes - 8 + dataBytes, true);
  ascii(8, "WAVEfmt ");
  view.setUint32(16, fmtChunkBytes, true);
  view.setUint16(20, pcmFormat, true);
  view.setUint16(22, channels, true);
  view.setUint32(24, SILENCE_RATE_HZ, true);
  view.setUint32(28, SILENCE_RATE_HZ * bytesPerSample, true);
  view.setUint16(32, bytesPerSample, true);
  view.setUint16(34, bytesPerSample * bitsPerByte, true);
  ascii(36, "data");
  view.setUint32(40, dataBytes, true);
  return new Blob([view], { type: "audio/wav" });
}

// iOS Safari lets a media element play from script only after it has played inside a tap.
// The spoken answer arrives after several awaits, so the element plays silence here first.
export function unlockAudio(audio) {
  silenceUrl ||= URL.createObjectURL(silentWav());
  audio.src = silenceUrl;
  audio.play().catch((err) => console.warn("Audio unlock did not play", err));
}

export function citationParts(answer) {
  return answer.split(CITATION)
    .map((part, i) => (i % 2 ? { n: Number(part) } : { text: part }))
    .filter((part) => part.text !== "");
}

// prefix keeps the anchors of two cited answers on one page apart.
export function citationNode(part, numbers, prefix = SOURCE_PREFIX) {
  if (part.text !== undefined) return part.text;
  const cited = numbers.has(part.n);
  const node = document.createElement(cited ? "a" : "span");
  node.textContent = `[${part.n}]`;
  if (cited) {
    node.href = `#${prefix}-${part.n}`;
  } else {
    node.className = "cite-missing";
    node.title = "No source with this number";
  }
  return node;
}

export function sourceItem(source, prefix = SOURCE_PREFIX) {
  const item = entryItem(source);
  item.id = `${prefix}-${source.n}`;
  const number = document.createElement("span");
  number.className = "cite-number";
  number.textContent = `[${source.n}]`;
  item.firstChild.prepend(number, " ");
  return item;
}

function render(result) {
  const numbers = new Set(result.sources.map((source) => source.n));
  byId("ask-answer").replaceChildren(
    ...citationParts(result.answer).map((part) => citationNode(part, numbers)));
  byId("ask-sources").replaceChildren(...result.sources.map(sourceItem));
  byId("ask-result").hidden = false;
}

function clearResult(audio) {
  byId("ask-result").hidden = true;
  byId("ask-answer").replaceChildren();
  byId("ask-sources").replaceChildren();
  silence(audio);
}

export function silence(audio) {
  audio.hidden = true;
  const url = spokenUrls.get(audio);
  if (url) URL.revokeObjectURL(url);
  spokenUrls.delete(audio);
}

export async function speak(audio, answer) {
  const spoken = answer.replace(CITATION, "").trim().slice(0, MAX_TTS_CHARS);
  if (!spoken) return;
  const wav = await request("/api/tts", { method: "POST", json: { text: spoken }, as: "blob" });
  silence(audio);
  const url = URL.createObjectURL(wav);
  spokenUrls.set(audio, url);
  audio.src = url;
  audio.hidden = false;
  await audio.play();
}

export function initAsk() {
  const textbox = byId("ask-text");
  const send = byId("ask-send");
  const message = byId("ask-message");
  const audio = byId("ask-audio");
  const away = byId("ask-away");

  bindDictation(byId("ask-speak"), textbox, message);
  away.hidden = isLaptopReachable();
  window.addEventListener(LAPTOP_EVENT, (event) => {
    away.hidden = event.detail.reachable;
  });

  send.addEventListener("click", async () => {
    const question = textbox.value.trim();
    if (!question) {
      showError(message, new Error("Type or speak a question first."));
      return;
    }
    clearResult(audio);
    unlockAudio(audio);
    send.disabled = true;
    showStatus(message, "Searching past reports...");
    let answered = "";
    try {
      const result = await postJson("/api/ask", { question, wellbore: null });
      render(result);
      answered = `Answered in ${formatMs(result.ms)}.`;
      showStatus(message, `${answered} Preparing the spoken answer...`);
      await speak(audio, result.answer);
      showStatus(message, answered);
    } catch (err) {
      if (err.status === UNREACHABLE) {
        showStatus(message, answered ? `${answered} ${SPEECH_AWAY}` : ASK_AWAY);
      } else {
        const prefix = answered ? `${answered} The spoken answer failed: ` : "";
        showError(message, new Error(prefix + err.message));
      }
    } finally {
      send.disabled = false;
    }
  });
}
