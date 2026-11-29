import {
  LAPTOP_EVENT, UNREACHABLE, isLaptopReachable, postJson, request, transcribe,
} from "./api.js";
import {
  ASK, CANCEL, CHECK, HUSH, LISTENING, RECORD, SPEAK, SPEAKING, START, STOP, THINKING, TRANSCRIBE,
  UNHEARD,
  createMicrophoneLevel, createOrbView, followLevel, levelAt, spokenLevels, transition, viewOf,
} from "./orb.js";
import { NOTHING_RECORDED, createRecorder } from "./recorder.js";
import { checkHealth } from "./status.js";
import {
  ASK_AWAY, SPEECH_AWAY, byId, entryItem, formatMs, showError, showStatus,
} from "./ui.js";

const CITATION = /\[(\d+)\]/g;
const MAX_TTS_CHARS = 1200;
const SILENCE_RATE_HZ = 8000;
const SILENCE_SAMPLES = 800;
const SOURCE_PREFIX = "source";
const MIC_BLOCKED = "The microphone is blocked for FieldMind. Allow it in the browser settings, "
  + "or type the question.";
const NO_SPEECH = "Travis heard no clear speech. Tap Travis and speak, or type the question.";
const DENIED = "NotAllowedError";
// The laptop answers a recording without usable speech with 422 Unprocessable Content.
const UNUSABLE_RECORDING = 422;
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

export function renderAnswer(result) {
  const numbers = new Set(result.sources.map((source) => source.n));
  byId("ask-answer").replaceChildren(
    ...citationParts(result.answer).map((part) => citationNode(part, numbers)));
  byId("ask-sources").replaceChildren(...result.sources.map((source) => sourceItem(source)));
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
  return wav;
}

// The orb and the Ask button share one state machine (orb.js); this wires its effects to the
// recorder, the laptop and the audio element.
export function initAsk() {
  const textbox = byId("ask-text");
  const send = byId("ask-send");
  const message = byId("ask-message");
  const audio = byId("ask-audio");
  const away = byId("ask-away");
  const orb = createOrbView(byId("ask-speak"), byId("orb-caption"));
  const microphone = createMicrophoneLevel();
  let state = START;
  let stopLevel = () => {};

  function follow(read, close = () => {}) {
    stopLevel();
    const stop = followLevel(orb, read);
    stopLevel = () => {
      stop();
      close();
      stopLevel = () => {};
    };
  }

  function dispatch(event) {
    const next = transition(state, event);
    state = next.state;
    orb.show(viewOf(state));
    send.disabled = state.phase === LISTENING || state.phase === THINKING;
    if (state.phase !== LISTENING && state.phase !== SPEAKING) stopLevel();
    if (next.effect) effects[next.effect](event);
  }

  function recordingFailed(err) {
    if (err.cause?.name === DENIED) showStatus(message, MIC_BLOCKED);
    else if (err.message === NOTHING_RECORDED) showStatus(message, NO_SPEECH);
    else showError(message, err);
    dispatch({ type: "failed" });
  }

  const recorder = createRecorder({
    onBlob: (blob) => dispatch({ type: "recorded", blob }),
    onError: recordingFailed,
    onStart(stream) {
      const level = microphone.follow(stream);
      if (level) follow(level.read, level.close);
    },
  });

  async function heard(blob) {
    showStatus(message, "Transcribing...");
    try {
      const { text } = await transcribe(blob);
      if (text.trim()) textbox.value = text.trim();
      dispatch({ type: "heard", text });
    } catch (err) {
      const calm = { [UNREACHABLE]: ASK_AWAY, [UNUSABLE_RECORDING]: NO_SPEECH }[err.status];
      if (calm) {
        console.warn("The spoken question was not transcribed", err);
        showStatus(message, calm);
      } else {
        showError(message, err);
      }
      dispatch({ type: "failed" });
    }
  }

  async function ask(question) {
    audio.pause();
    clearResult(audio);
    showStatus(message, "Travis is searching past reports...");
    try {
      const result = await postJson("/api/ask", { question, wellbore: null });
      renderAnswer(result);
      dispatch({ type: "answered", result });
    } catch (err) {
      if (err.status === UNREACHABLE) showStatus(message, ASK_AWAY);
      else showError(message, err);
      dispatch({ type: "failed" });
    }
  }

  function pulse(wav) {
    spokenLevels(wav)
      .then((frames) => {
        if (frames && state.phase === SPEAKING) follow(() => levelAt(frames, audio.currentTime));
      })
      .catch((err) => console.warn("The orb pulses without the answer's loudness", err));
  }

  async function say(result) {
    const answered = `Answered in ${formatMs(result.ms)}.`;
    showStatus(message, `${answered} Preparing the spoken answer...`);
    try {
      const wav = await speak(audio, result.answer);
      if (state.phase !== SPEAKING) {
        audio.pause();
        return;
      }
      showStatus(message, answered);
      if (!wav || audio.paused) {
        dispatch({ type: "ended" });
        return;
      }
      // Pausing ends the answer as playing to the end does: every way out of speaking pauses.
      audio.addEventListener("pause", () => dispatch({ type: "ended" }), { once: true });
      pulse(wav);
    } catch (err) {
      if (err.status === UNREACHABLE) {
        console.warn("The answer was not spoken", err);
        showStatus(message, `${answered} ${SPEECH_AWAY}`);
      } else {
        showError(message, new Error(`${answered} The spoken answer failed: ${err.message}`));
      }
      dispatch({ type: "ended" });
    }
  }

  const effects = {
    [RECORD]: () => {
      microphone.wake();
      unlockAudio(audio);
      showStatus(message, "");
      recorder.start();
    },
    [STOP]: () => recorder.stop(),
    [CANCEL]: () => recorder.cancel(),
    [TRANSCRIBE]: (event) => heard(event.blob),
    [ASK]: (event) => ask(event.text.trim()),
    [SPEAK]: (event) => say(event.result),
    [HUSH]: () => audio.pause(),
    [CHECK]: () => {
      showStatus(message, ASK_AWAY);
      checkHealth();
    },
    [UNHEARD]: () => showStatus(message, NO_SPEECH),
  };

  away.hidden = isLaptopReachable();
  dispatch({ type: away.hidden ? "back" : "away" });
  window.addEventListener(LAPTOP_EVENT, (event) => {
    away.hidden = event.detail.reachable;
    dispatch({ type: event.detail.reachable ? "back" : "away" });
    if (event.detail.reachable && message.textContent === ASK_AWAY) {
      showStatus(message, "");
    }
  });

  byId("ask-speak").addEventListener("click", () => {
    if (!recorder.isStarting()) dispatch({ type: "tap" });
  });

  send.addEventListener("click", () => {
    const question = textbox.value.trim();
    if (!question) {
      showError(message, new Error("Type or speak a question first."));
      return;
    }
    dispatch({ type: "typed", text: question });
    // After the ask has stopped any answer still playing, inside the tap for iOS.
    unlockAudio(audio);
  });
}
