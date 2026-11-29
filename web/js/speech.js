export const LAPTOP = "laptop";
export const DEVICE = "device";
export const SILENT = "silent";
const ENGLISH = /^en([-_]|$)/i;
// Travis is an American man, as the laptop's voice is: system voices known to be male, by the
// start of their names, American ones first, then British, in order of preference.
export const MALE_VOICES = ["Aaron", "Alex", "Fred", "Microsoft Guy", "Microsoft Andrew",
  "Microsoft Christopher", "Microsoft Eric", "Daniel", "Arthur", "Oliver",
  "Google UK English Male", "Rishi", "Gordon"];
const LANGUAGE = "en-US";

// The laptop's voice while it answers; the browser's own voice when the laptop is away or its
// voice failed, so Travis is always heard where the device can speak at all.
export function speechRoute({ reachable, laptopFailed, onDevice }) {
  if (reachable && !laptopFailed) return LAPTOP;
  return onDevice ? DEVICE : SILENT;
}

// The first male English voice in the order of MALE_VOICES, then any English one; a voice on
// the device comes before a network one, since iOS and macOS speak those without a network.
export function chooseVoice(voices) {
  const english = voices.filter((voice) => ENGLISH.test(voice.lang));
  const local = (list) => list.find((voice) => voice.localService);
  for (const name of MALE_VOICES) {
    const named = english.filter((voice) => voice.name.startsWith(name));
    if (named.length) return local(named) ?? named[0];
  }
  return local(english) ?? english[0] ?? null;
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
        utterance.voice = chooseVoice(synthesis.getVoices());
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
