// iOS Safari records only audio/mp4; Chrome and Firefox prefer webm with opus.
const MIME_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];

function pickType() {
  return MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type)) ?? "";
}

function stopTracks(stream) {
  stream.getTracks().forEach((track) => track.stop());
}

export function holdToSpeak(button, { onRecording, onBlob, onError }) {
  const idleLabel = button.textContent;
  let recorder = null;
  let held = false;

  function setRecording(on) {
    button.classList.toggle("recording", on);
    button.setAttribute("aria-pressed", String(on));
    button.textContent = on ? "Release to stop" : idleLabel;
  }

  function record(stream) {
    const type = pickType();
    const chunks = [];
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    recorder.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data);
    };
    recorder.onstop = () => {
      stopTracks(stream);
      const blob = new Blob(chunks, { type: recorder.mimeType || type });
      recorder = null;
      setRecording(false);
      if (blob.size) onBlob(blob);
      else onError(new Error("Nothing was recorded. Hold the button while you speak."));
    };
    recorder.start();
    setRecording(true);
    onRecording();
  }

  async function start(event) {
    event.preventDefault();
    if (held || recorder) return;
    if (!window.isSecureContext || !navigator.mediaDevices || !window.MediaRecorder) {
      onError(new Error("Recording needs the HTTPS address from the pairing QR code."));
      return;
    }
    held = true;
    button.setPointerCapture(event.pointerId);
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      held = false;
      onError(new Error(`Microphone unavailable: ${err.name}: ${err.message}`));
      return;
    }
    // The finger may lift while the permission prompt is still open.
    if (!held) {
      stopTracks(stream);
      return;
    }
    try {
      record(stream);
    } catch (err) {
      stopTracks(stream);
      held = false;
      recorder = null;
      onError(new Error(`Recorder failed to start: ${err.name}: ${err.message}`));
    }
  }

  function stop(event) {
    event.preventDefault();
    held = false;
    if (recorder && recorder.state === "recording") recorder.stop();
  }

  button.addEventListener("pointerdown", start);
  button.addEventListener("pointerup", stop);
  button.addEventListener("pointercancel", stop);
  button.addEventListener("contextmenu", (event) => event.preventDefault());
}
