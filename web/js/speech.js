export const LAPTOP = "laptop";
export const DEVICE = "device";
export const SILENT = "silent";
const ENGLISH = /^en([-_]|$)/i;
const AMERICAN = /^en[-_]US$/i;
const QUALITY = /\((Enhanced|Premium)\)/;
// Old macOS novelty and Eloquence voices sound robotic or comic; Travis never uses them.
export const NOVELTY_VOICES = ["Fred", "Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles",
  "Cellos", "Good News", "Jester", "Junior", "Kathy", "Organ", "Ralph", "Superstar", "Trinoids",
  "Whisper", "Wobble", "Zarvox", "Eddy", "Flo", "Grandma", "Grandpa", "Reed", "Rocko", "Sandy",
  "Shelley"];
// Travis is a man, as the laptop's voice is: male system voices, by the start of their names,
// American first, then the British, Australian and Indian ones iPhones carry. The Microsoft
// ones are online voices.
export const MALE_VOICES = ["Aaron", "Evan", "Nathan", "Tom", "Alex", "Arthur", "Daniel",
  "Oliver", "Gordon", "Lee", "Rishi", "Google UK English Male", "Microsoft Guy",
  "Microsoft Andrew", "Microsoft Christopher", "Microsoft Eric"];
const LANGUAGE = "en-US";
const RATE = 1;
const PITCH = 1;

// The laptop's voice while it answers; the browser's own voice when the laptop is away or its
// voice failed, so Travis is always heard where the device can speak at all.
export function speechRoute({ reachable, laptopFailed, onDevice }) {
  if (reachable && !laptopFailed) return LAPTOP;
  return onDevice ? DEVICE : SILENT;
}

const named = (voice, names) => names.some((name) => voice.name.startsWith(name));

// An Enhanced or Premium voice first, then a natural male one, then any American voice, then any
// English one; a voice that needs the network only while there is one.
export function chooseVoice(voices, { online = true } = {}) {
  const usable = voices.filter((voice) => ENGLISH.test(voice.lang)
    && !named(voice, NOVELTY_VOICES) && (voice.localService || online));
  // A male voice always beats a better-sounding female one; among male voices an Enhanced or
  // Premium one comes first.
  const male = (list) => MALE_VOICES
    .map((name) => list.find((voice) => voice.name.startsWith(name))).find(Boolean);
  const quality = usable.filter((voice) => QUALITY.test(voice.name));
  return male(quality) ?? male(usable) ?? quality[0]
    ?? usable.find((voice) => AMERICAN.test(voice.lang)) ?? usable[0] ?? null;
}

// The browser's speech synthesis. say() settles when the speech ends or is stopped, and reports
// each spoken word to onWord, which is the only loudness cue the browser gives.
export function createDeviceVoice(synthesis = window.speechSynthesis) {
  let unlocked = false;
  return {
    available: () => Boolean(synthesis),
    // iOS speaks from script only after speech has started inside a tap.
    unlock() {
      if (!synthesis || unlocked) return;
      unlocked = true;
      synthesis.speak(new SpeechSynthesisUtterance(""));
    },
    say(text, { onWord = () => {} } = {}) {
      return new Promise((resolve, reject) => {
        const utterance = new SpeechSynthesisUtterance(text);
        utterance.lang = LANGUAGE;
        utterance.voice = chooseVoice(synthesis.getVoices(), { online: navigator.onLine });
        utterance.rate = RATE;
        utterance.pitch = PITCH;
        utterance.onboundary = onWord;
        utterance.onend = resolve;
        utterance.onerror = (event) => {
          // Stopping on purpose reports an error; it is the end of the speech, not a failure.
          if (event.error === "canceled" || event.error === "interrupted") resolve();
          else reject(new Error(`The device could not speak: ${event.error}`));
        };
        // Cancelling when nothing is queued can drop the next utterance on iOS.
        if (synthesis.speaking || synthesis.pending) synthesis.cancel();
        synthesis.speak(utterance);
      });
    },
    stop: () => synthesis?.cancel(),
  };
}
