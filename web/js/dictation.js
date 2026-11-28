import { UNREACHABLE, transcribe } from "./api.js";
import { holdToSpeak } from "./recorder.js";
import { formatMs, showError, showStatus } from "./ui.js";

export function bindDictation(button, textbox, message) {
  holdToSpeak(button, {
    onRecording() {
      showStatus(message, "Listening. Release to stop.");
    },
    async onBlob(blob) {
      showStatus(message, "Transcribing...");
      try {
        const { text, ms } = await transcribe(blob);
        textbox.value = [textbox.value.trim(), text.trim()].filter(Boolean).join(" ");
        showStatus(message, `Transcribed in ${formatMs(ms)}. Edit the text if needed.`);
      } catch (err) {
        showError(message, err.status === UNREACHABLE
          ? new Error("Voice needs the laptop. Without it, use the microphone key on the "
            + "phone's keyboard to dictate.")
          : err);
      }
    },
    onError(err) {
      showError(message, err);
    },
  });
}
