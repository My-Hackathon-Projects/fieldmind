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

export const NOTHING_RECORDED = "Nothing was recorded. Tap, speak, then tap again.";

// One recording at a time. onStart(stream) is told when it begins and onStop() when it ends; the
// recording goes to onBlob unless cancel() dropped it. A stop() before the microphone opens
// counts as nothing recorded.
export function createRecorder({ onBlob, onError, onStart = () => {}, onStop = () => {} }) {
  let recorder = null;
  let starting = false;
  let wanted = false;
  let discard = false;
  let limit = null;

  function finish(blob) {
    if (discard) discard = false;
    else if (blob.size) onBlob(blob);
    else onError(new Error(NOTHING_RECORDED));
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
      onStop();
      finish(blob);
    };
    recorder.start();
    limit = setTimeout(stop, MAX_RECORDING_MS);
    onStart(stream);
  }

  function stop() {
    wanted = false;
    if (recorder && recorder.state === "recording") recorder.stop();
  }

  async function start() {
    if (starting || recorder) return;
    if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
      onError(new Error("Recording needs the HTTPS address from the pairing QR code."));
      return;
    }
    starting = true;
    wanted = true;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      onError(new Error(`Microphone unavailable: ${err.name}: ${err.message}`, { cause: err }));
      return;
    } finally {
      starting = false;
    }
    if (!wanted) {
      stopTracks(stream);
      finish(new Blob());
      return;
    }
    try {
      record(stream);
    } catch (err) {
      stopTracks(stream);
      recorder = null;
      onError(new Error(`Recorder failed to start: ${err.name}: ${err.message}`));
    }
  }

  return {
    start,
    stop,
    cancel() {
      if (starting || recorder) discard = true;
      stop();
    },
    isStarting: () => starting,
    isRecording: () => recorder !== null,
  };
}

// Tap once to record and tap again to stop: easier than holding, for example with gloves on.
// canStart() is asked before each recording; false leaves the button idle.
export function tapToSpeak(button, { onRecording, onBlob, onError, canStart = () => true }) {
  const idleLabel = button.textContent;

  function setRecording(on) {
    button.classList.toggle("recording", on);
    button.setAttribute("aria-pressed", String(on));
    button.textContent = on ? "Tap to stop" : idleLabel;
  }

  const recorder = createRecorder({
    onBlob,
    onError,
    onStart() {
      setRecording(true);
      onRecording();
    },
    onStop: () => setRecording(false),
  });

  button.addEventListener("click", () => {
    if (recorder.isStarting()) return;
    if (recorder.isRecording()) recorder.stop();
    else if (canStart()) recorder.start();
  });
}
