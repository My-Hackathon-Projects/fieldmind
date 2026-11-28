import { UNREACHABLE, isLaptopReachable, transcribe } from "./api.js";
import { tapToSpeak } from "./recorder.js";
import { checkHealth } from "./status.js";
import { VOICE_AWAY, formatMs, showError, showStatus } from "./ui.js";

export function bindDictation(button, textbox, message) {
  tapToSpeak(button, {
    // Speech is transcribed on the laptop, so nothing is recorded while it is away. The check
    // also notices the laptop coming back, for the next tap.
    canStart() {
      if (isLaptopReachable()) return true;
      showStatus(message, VOICE_AWAY);
      checkHealth();
      return false;
    },
    onRecording() {
      showStatus(message, "Listening. Tap again to stop.");
    },
    async onBlob(blob) {
      showStatus(message, "Transcribing...");
      try {
        const { text, ms } = await transcribe(blob);
        textbox.value = [textbox.value.trim(), text.trim()].filter(Boolean).join(" ");
        showStatus(message, `Transcribed in ${formatMs(ms)}. Edit the text if needed.`);
      } catch (err) {
        if (err.status === UNREACHABLE) showStatus(message, VOICE_AWAY);
        else showError(message, err);
      }
    },
    onError(err) {
      showError(message, err);
    },
  });
}
