export const LAPTOP = "laptop";
export const DEVICE = "device";
export const SILENT = "silent";
const ENGLISH = /^en([-_]|$)/i;
const LANGUAGE = "en-US";

// The laptop's voice while it answers; the browser's own voice when the laptop is away or its
// voice failed, so Travis is always heard where the device can speak at all.
export function speechRoute({ reachable, laptopFailed, onDevice }) {
  if (reachable && !laptopFailed) return LAPTOP;
  return onDevice ? DEVICE : SILENT;
}

// An English voice on the device first: iOS and macOS speak those without a network.
export function chooseVoice(voices) {
  const english = voices.filter((voice) => ENGLISH.test(voice.lang));
  return english.find((voice) => voice.localService) ?? english[0] ?? null;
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
