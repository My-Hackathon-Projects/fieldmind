// iOS Safari records only audio/mp4; Chrome and Firefox prefer webm with opus.
const MIME_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];

function pickType() {
  return MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type)) ?? "";
}

function stopTracks(stream) {
  stream.getTracks().forEach((track) => track.stop());
}

// A forgotten recording stops on its own well before the 5 MB upload limit.
const MAX_RECORDING_MS = 60000;

// Tap once to record and tap again to stop: easier than holding, for example with gloves on.
// canStart() is asked before each recording; false leaves the button idle.
export function tapToSpeak(button, { onRecording, onBlob, onError, canStart = () => true }) {
  const idleLabel = button.textContent;
  let recorder = null;
  let starting = false;
  let limit = null;

  function setRecording(on) {
    button.classList.toggle("recording", on);
    button.setAttribute("aria-pressed", String(on));
    button.textContent = on ? "Tap to stop" : idleLabel;
  }

  function record(stream) {
    const type = pickType();
    const chunks = [];
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    recorder.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data);
    };
    recorder.onstop = () => {
      clearTimeout(limit);
      stopTracks(stream);
      const blob = new Blob(chunks, { type: recorder.mimeType || type });
      recorder = null;
      setRecording(false);
      if (blob.size) onBlob(blob);
      else onError(new Error("Nothing was recorded. Tap, speak, then tap again."));
    };
    recorder.start();
    limit = setTimeout(stop, MAX_RECORDING_MS);
    setRecording(true);
    onRecording();
  }

  function stop() {
    if (recorder && recorder.state === "recording") recorder.stop();
  }

  async function start() {
    if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
      onError(new Error("Recording needs the HTTPS address from the pairing QR code."));
      return;
    }
    starting = true;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      onError(new Error(`Microphone unavailable: ${err.name}: ${err.message}`));
      return;
    } finally {
      starting = false;
    }
    try {
      record(stream);
    } catch (err) {
      stopTracks(stream);
      recorder = null;
      onError(new Error(`Recorder failed to start: ${err.name}: ${err.message}`));
    }
  }

  button.addEventListener("click", () => {
    if (starting) return;
    if (recorder) stop();
    else if (canStart()) start();
  });
}
