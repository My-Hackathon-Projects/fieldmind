import {
  LAPTOP_EVENT, UNREACHABLE, isLaptopReachable, postJson, request, transcribe,
} from "./api.js";
import {
  ASK, CANCEL, CHECK, GREET, GREETING, HELLO, HUSH, LISTENING, RECORD, SPEAK, SPEAKING, START, STOP,
  THINKING, TRANSCRIBE, UNHEARD,
  createMicrophoneLevel, createOrbView, followLevel, levelAt, spokenLevels, transition, viewOf,
} from "./orb.js";
import { NOTHING_RECORDED, createRecorder } from "./recorder.js";
import { DEVICE, LAPTOP, SILENT, createDeviceVoice, speechRoute } from "./speech.js";
import { createSphere } from "./sphere.js";
import { checkHealth } from "./status.js";
import {
  SPEECH_AWAY, byId, entryItem, formatMs, showError, showStatus,
} from "./ui.js";

const CITATION = /\[(\d+)\]/g;
const MAX_TTS_CHARS = 1200;
const SILENCE_RATE_HZ = 8000;
const SILENCE_SAMPLES = 800;
const SOURCE_PREFIX = "source";
// What Travis says, on screen and aloud, when a turn does not end in an answer.
const MIC_BLOCKED = "I can't hear you: the microphone is blocked for FieldMind. Allow it in the "
  + "browser settings, or type your question.";
const NO_MICROPHONE = "I can't use the microphone here. Type your question instead.";
const DIDNT_CATCH = "Sorry, I didn't catch that. Tap me and try again.";
const NOT_TRANSCRIBED = "I couldn't make out the recording. Tap me and try again.";
const MODEL_DOWN = "I can't reach my answer model on the laptop right now. Start FieldMind on the "
  + "laptop and ask me again.";
const NOT_ANSWERED = "Something went wrong while I looked through the reports. Please ask me "
  + "again.";
// The answer model runs on the laptop, so without it Travis can only say so.
const NEEDS_LAPTOP = "I need the laptop to look through the reports. Connect to its Wi-Fi and "
  + "ask me again.";
const DENIED = "NotAllowedError";
const AUTOPLAY_REFUSED = "NotAllowedError";
// The laptop answers a recording without usable speech with 422 Unprocessable Content, and a
// model server that is not running with 503 Service Unavailable.
const UNUSABLE_RECORDING = 422;
const SERVICE_UNAVAILABLE = 503;
const VOICE_KEY = "fieldmind.travis.voice";
const VOICE_OFF = "off";
// The device voice reports only word boundaries: each word lifts the orb, which then settles.
const WORD_LEVEL = 0.6;
const WORD_DECAY = 0.92;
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
// iOS can reject play() while the clip goes on playing, for example when an earlier play() of
// the same element is interrupted. Audio that started is the laptop's voice speaking, so the
// device voice must not say the line again.
export function laptopAudioStarted(audio) {
  return !audio.paused || audio.currentTime > 0;
}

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

const spokenText = (text) => text.replace(CITATION, "").trim().slice(0, MAX_TTS_CHARS);

export async function speak(audio, answer) {
  const spoken = spokenText(answer);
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
// recorder, the laptop, the audio element and the device voice.
export function initAsk() {
  const textbox = byId("ask-text");
  const send = byId("ask-send");
  const message = byId("ask-message");
  const audio = byId("ask-audio");
  const away = byId("ask-away");
  const asked = byId("ask-question");
  const voiceToggle = byId("ask-voice");
  const sphere = createSphere(byId("orb-canvas"),
    { reducedMotion: window.matchMedia("(prefers-reduced-motion: reduce)").matches });
  const orb = createOrbView(byId("ask-speak"), byId("orb-caption"), sphere);
  const microphone = createMicrophoneLevel();
  const device = createDeviceVoice();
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
    if (![LISTENING, SPEAKING, GREETING].includes(state.phase)) stopLevel();
    if (next.effect) effects[next.effect](event);
  }

  // Every turn that ends without an answer ends with Travis saying why, calmly.
  function explain(line, err) {
    console.warn(line, err);
    showStatus(message, line);
    dispatch({ type: "explain", line });
  }

  function recordingFailed(err) {
    if (err.cause?.name === DENIED) explain(MIC_BLOCKED, err);
    else if (err.message === NOTHING_RECORDED) explain(DIDNT_CATCH, err);
    else explain(NO_MICROPHONE, err);
  }

  const recorder = createRecorder({
    onBlob: (blob) => dispatch({ type: "recorded", blob }),
    onError: recordingFailed,
    onStart(stream) {
      const level = microphone.follow(stream);
      if (level) follow(level.read, level.close);
    },
  });

  // A spoken question is shown above the answer, never written into the typed question box.
  async function heard(blob) {
    showStatus(message, "Transcribing...");
    try {
      const { text } = await transcribe(blob);
      dispatch({ type: "heard", text });
    } catch (err) {
      if (err.status === UNREACHABLE) explain(NEEDS_LAPTOP, err);
      else if (err.status === UNUSABLE_RECORDING) explain(DIDNT_CATCH, err);
      else explain(NOT_TRANSCRIBED, err);
    }
  }

  async function ask(question) {
    hush();
    clearResult(audio);
    asked.textContent = `You asked: ${question}`;
    asked.hidden = false;
    showStatus(message, "Travis is searching past reports...");
    try {
      const result = await postJson("/api/ask", { question, wellbore: null });
      renderAnswer(result);
      dispatch({ type: "answered", result });
    } catch (err) {
      if (err.status === UNREACHABLE) explain(NEEDS_LAPTOP, err);
      else if (err.status === SERVICE_UNAVAILABLE) explain(MODEL_DOWN, err);
      else explain(NOT_ANSWERED, err);
    }
  }

  function pulse(wav) {
    spokenLevels(wav)
      .then((frames) => {
        if (frames && state.phase === SPEAKING) follow(() => levelAt(frames, audio.currentTime));
      })
      .catch((err) => console.warn("The orb pulses without the answer's loudness", err));
  }

  const speaking = () => state.phase === SPEAKING || state.phase === GREETING;
  const voiceOn = () => localStorage.getItem(VOICE_KEY) !== VOICE_OFF;
  const ended = () => dispatch({ type: "ended" });

  function onDevice(text) {
    let level = 0;
    follow(() => {
      level *= WORD_DECAY;
      return level;
    });
    return device.say(spokenText(text), {
      onWord: () => {
        level = WORD_LEVEL;
      },
    });
  }

  // Says text in the laptop's voice, or the device's when the laptop is away or its voice fails,
  // and ends the speaking phase when done. onStart is told once the speech has begun.
  async function voice(text, onStart = () => {}) {
    if (!voiceOn()) {
      ended();
      return SILENT;
    }
    let laptopFailed = false;
    const route = () => speechRoute({ reachable: isLaptopReachable(), laptopFailed,
      onDevice: device.available() });
    if (route() === LAPTOP) {
      try {
        const wav = await speak(audio, text);
        if (!speaking()) {
          audio.pause();
          return LAPTOP;
        }
        onStart();
        if (!wav || audio.paused) {
          ended();
          return LAPTOP;
        }
        // Pausing ends the speech as playing to the end does: every way out of speaking pauses.
        audio.addEventListener("pause", ended, { once: true });
        pulse(wav);
        return LAPTOP;
      } catch (err) {
        // A browser that refuses to play outside a tap has not lost the laptop's voice: the next
        // tap plays it.
        if (err.name === AUTOPLAY_REFUSED) {
          console.warn("The browser held Travis's voice until the next tap", err);
          ended();
          return LAPTOP;
        }
        if (laptopAudioStarted(audio)) {
          console.warn("The laptop voice reported an error but is playing; not repeating it", err);
          if (audio.paused) ended();
          else audio.addEventListener("pause", ended, { once: true });
          return LAPTOP;
        }
        console.warn("Travis speaks with the device voice: the laptop voice failed", err);
        laptopFailed = true;
        if (!speaking()) return LAPTOP;
      }
    }
    const chosen = route();
    try {
      if (chosen === DEVICE) {
        onStart();
        await onDevice(text);
      }
    } finally {
      ended();
    }
    return chosen;
  }

  async function sayAnswer(result) {
    const answered = `Answered in ${formatMs(result.ms)}.`;
    showStatus(message, `${answered} Preparing the spoken answer...`);
    try {
      const route = await voice(result.answer, () => showStatus(message, answered));
      if (route === SILENT && voiceOn()) showStatus(message, `${answered} ${SPEECH_AWAY}`);
    } catch (err) {
      console.warn("The answer was not spoken", err);
      showStatus(message, `${answered} The spoken answer failed: ${err.message}`);
    }
  }

  function sayLine(text) {
    voice(text).catch((err) => console.warn(`Travis could not say: ${text}`, err));
  }

  // Inside a tap: iOS lets the audio element and the device voice speak later only then.
  function unlock() {
    unlockAudio(audio);
    device.unlock();
  }

  function hush() {
    audio.pause();
    device.stop();
  }

  const effects = {
    [GREET]: () => {
      unlock();
      microphone.wake();
      sayLine(HELLO);
    },
    [RECORD]: () => {
      hush();
      microphone.wake();
      unlock();
      showStatus(message, "");
      recorder.start();
    },
    [STOP]: () => recorder.stop(),
    [CANCEL]: () => recorder.cancel(),
    [TRANSCRIBE]: (event) => heard(event.blob),
    [ASK]: (event) => ask(event.text.trim()),
    [SPEAK]: (event) => (event.result ? sayAnswer(event.result) : sayLine(event.line)),
    [HUSH]: hush,
    [CHECK]: () => {
      unlock();
      showStatus(message, NEEDS_LAPTOP);
      sayLine(NEEDS_LAPTOP);
      checkHealth();
    },
    [UNHEARD]: () => {
      showStatus(message, DIDNT_CATCH);
      sayLine(DIDNT_CATCH);
    },
  };

  away.hidden = isLaptopReachable();
  dispatch({ type: away.hidden ? "back" : "away" });
  window.addEventListener(LAPTOP_EVENT, (event) => {
    away.hidden = event.detail.reachable;
    dispatch({ type: event.detail.reachable ? "back" : "away" });
    if (event.detail.reachable && message.textContent === NEEDS_LAPTOP) {
      showStatus(message, "");
    }
  });

  const showVoice = () => voiceToggle.setAttribute("aria-pressed", String(voiceOn()));
  showVoice();
  voiceToggle.addEventListener("click", () => {
    const on = voiceToggle.getAttribute("aria-pressed") === "true";
    localStorage.setItem(VOICE_KEY, on ? VOICE_OFF : "");
    if (on) hush();
    showVoice();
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
    hush();
    dispatch({ type: "typed", text: question });
    unlock();
  });
}
