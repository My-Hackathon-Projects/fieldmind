export const IDLE = "idle";
export const LISTENING = "listening";
export const THINKING = "thinking";
export const SPEAKING = "speaking";
export const AWAY = "away";
export const GREETING = "greeting";
// Idle before Travis has said hello: the hello is shown, and the first tap says it.
export const HELLO_VIEW = "hello";
export const VIEWS = [IDLE, HELLO_VIEW, GREETING, LISTENING, THINKING, SPEAKING, AWAY];
export const HELLO = "Hi, I\u2019m Travis. How can I help you?";
export const START = Object.freeze({ phase: IDLE, away: false, greeted: false });

export const RECORD = "record";
export const STOP = "stop";
export const CANCEL = "cancel";
export const TRANSCRIBE = "transcribe";
export const ASK = "ask";
export const SPEAK = "speak";
export const HUSH = "hush";
export const CHECK = "check";
export const UNHEARD = "unheard";
export const GREET = "greet";

const TEXT = {
  [IDLE]: { label: "Ask Travis by voice", caption: "Tap Travis and ask a question" },
  [HELLO_VIEW]: { label: "Tap to meet Travis", caption: HELLO },
  [GREETING]: { label: "Travis is saying hello. Tap to ask", caption: HELLO },
  [LISTENING]: {
    label: "Travis is listening. Tap to ask", caption: "Listening. Tap Travis when you are done.",
  },
  [THINKING]: {
    label: "Travis is finding the answer", caption: "Travis is looking through past reports",
  },
  [SPEAKING]: { label: "Travis is answering. Tap to stop", caption: "Answering. Tap Travis to stop." },
  [AWAY]: { label: "Travis is waiting for the laptop", caption: "Travis is waiting for the laptop" },
};
const LEVEL_DIGITS = 3;
const BYTE_MIDPOINT = 128;
// Speech fills a small part of the microphone's range; this brings a normal voice near the top.
const MIC_GAIN = 4;
const FFT_SIZE = 512;
const FRAME_MS = 50;
const MS_PER_S = 1000;
const DECODE_RATE = 22050;

export const orbText = (view) => TEXT[view];

export function viewOf({ phase, away, greeted }) {
  if (phase !== IDLE) return phase;
  if (away) return AWAY;
  return greeted ? IDLE : HELLO_VIEW;
}

const step = (state, effect = null) => ({ state, effect });
const into = (state, phase, effect = null) => step({ ...state, phase }, effect);

const greet = (state) => into({ ...state, greeted: true }, GREETING, GREET);

// One tap control: the first tap has Travis say hello inside the tap, so the browser lets him
// speak, and he listens when he has said it; then a tap listens and the next asks, and a tap
// while he speaks stops him. With the laptop away a tap has him say that he needs it. A
// transcript and an answer only move the orb on in the phase that waits for them.
export function transition(state, event) {
  const { phase } = state;
  switch (event.type) {
    case "tap":
      if (phase === IDLE && !state.greeted && !state.away) return greet(state);
      if (phase === IDLE) {
        return state.away ? into(state, SPEAKING, CHECK) : into(state, LISTENING, RECORD);
      }
      if (phase === GREETING) {
        return state.away ? into(state, IDLE, HUSH) : into(state, LISTENING, RECORD);
      }
      if (phase === LISTENING) return into(state, THINKING, STOP);
      if (phase === SPEAKING) return into(state, IDLE, HUSH);
      return step(state);
    case "recorded":
      return phase === LISTENING || phase === THINKING
        ? into(state, THINKING, TRANSCRIBE) : step(state);
    case "heard":
      if (phase !== THINKING) return step(state);
      return event.text.trim() ? step(state, ASK) : into(state, SPEAKING, UNHEARD);
    case "typed":
      return [IDLE, GREETING, SPEAKING].includes(phase) ? into(state, THINKING, ASK) : step(state);
    case "answered":
      return phase === THINKING ? into(state, SPEAKING, SPEAK) : step(state);
    case "ended":
      if (phase === GREETING && !state.away) return into(state, LISTENING, RECORD);
      return phase === SPEAKING || phase === GREETING ? into(state, IDLE) : step(state);
    // Travis says what went wrong, then waits.
    case "explain":
      return phase === SPEAKING || phase === GREETING ? step(state) : into(state, SPEAKING, SPEAK);
    case "away": {
      const away = { ...state, away: true };
      return phase === LISTENING ? into(away, IDLE, CANCEL) : step(away);
    }
    case "back":
      return step({ ...state, away: false });
    default:
      return step(state);
  }
}

// Root mean square of 8-bit time-domain samples, from 0 for silence up to 1.
export function levelOf(samples) {
  if (!samples.length) return 0;
  const sum = samples.reduce(
    (total, byte) => total + ((byte - BYTE_MIDPOINT) / BYTE_MIDPOINT) ** 2, 0);
  return Math.min(1, Math.sqrt(sum / samples.length) * MIC_GAIN);
}

// One loudness value per frame of decoded audio, scaled so the loudest frame is 1.
export function envelope(samples, sampleRate, frameMs = FRAME_MS) {
  const size = Math.max(1, Math.round((sampleRate * frameMs) / MS_PER_S));
  const frames = [];
  for (let start = 0; start < samples.length; start += size) {
    const frame = samples.subarray(start, start + size);
    frames.push(Math.sqrt(frame.reduce((total, x) => total + x * x, 0) / frame.length));
  }
  const peak = Math.max(0, ...frames);
  const scale = 10 ** LEVEL_DIGITS;
  return frames.map((rms) => (peak ? Math.round((rms / peak) * scale) / scale : 0));
}

export function levelAt(frames, seconds) {
  return frames[Math.floor((seconds * MS_PER_S) / FRAME_MS)] ?? 0;
}

// sphere draws the orb (sphere.js): it is told the view and the live loudness.
export function createOrbView(button, caption, sphere) {
  return {
    show(shown) {
      const { label, caption: text } = orbText(shown);
      button.dataset.state = shown;
      button.setAttribute("aria-label", label);
      caption.textContent = text;
      sphere.setView(shown);
    },
    level: (value) => sphere.setLevel(value),
  };
}

// Shows read() on the orb once a frame until the returned function is called.
export function followLevel(orb, read) {
  let frame = 0;
  const tick = () => {
    orb.level(read());
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
  return () => {
    cancelAnimationFrame(frame);
    orb.level(0);
  };
}

// The microphone level needs an audio context, which iOS lets run only if made or resumed in a
// tap; without one the orb keeps its own gentle pulse.
export function createMicrophoneLevel() {
  let context = null;
  return {
    wake() {
      if (!window.AudioContext) return;
      context ||= new AudioContext();
      if (context.state === "suspended") {
        context.resume().catch((err) => console.warn("The orb cannot follow the microphone", err));
      }
    },
    follow(stream) {
      if (!context) return null;
      const source = context.createMediaStreamSource(stream);
      const analyser = context.createAnalyser();
      analyser.fftSize = FFT_SIZE;
      source.connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      return {
        read() {
          analyser.getByteTimeDomainData(samples);
          return levelOf(samples);
        },
        close: () => source.disconnect(),
      };
    },
  };
}

// The spoken answer's loudness is read from the WAV itself, not by routing the audio element
// through an audio context: on iOS a context that is not running would silence the answer.
export async function spokenLevels(wav) {
  if (!window.OfflineAudioContext) return null;
  const decoder = new OfflineAudioContext(1, 1, DECODE_RATE);
  const audio = await decoder.decodeAudioData(await wav.arrayBuffer());
  return envelope(audio.getChannelData(0), audio.sampleRate);
}
