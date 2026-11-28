const btn = document.getElementById("rec");
const statusEl = document.getElementById("status");
const player = document.getElementById("player");
let recorder = null;
let chunks = [];

function pickType() {
  for (const type of ["audio/webm", "audio/mp4"]) {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(type)) return type;
  }
  return "";
}

async function start(event) {
  event.preventDefault();
  if (recorder) return;
  if (!window.isSecureContext || !navigator.mediaDevices) {
    statusEl.textContent = "Not a secure context: open this page over HTTPS or on localhost.";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const type = pickType();
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    chunks = [];
    recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(chunks, { type: recorder.mimeType });
      if (player.src) URL.revokeObjectURL(player.src);
      player.src = URL.createObjectURL(blob);
      player.hidden = false;
      statusEl.textContent = `Recorded ${blob.size} bytes as ${blob.type || "unknown type"}.`;
      recorder = null;
      player.play().catch(() => {});
    };
    recorder.start();
    btn.textContent = "Recording... release to stop";
    statusEl.textContent = `Recording (${recorder.mimeType || "default type"}).`;
  } catch (err) {
    statusEl.textContent = `Microphone error: ${err.name}: ${err.message}`;
    recorder = null;
  }
}

function stop(event) {
  event.preventDefault();
  if (recorder && recorder.state === "recording") recorder.stop();
  btn.textContent = "Hold to record";
}

btn.addEventListener("pointerdown", start);
btn.addEventListener("pointerup", stop);
btn.addEventListener("pointerleave", stop);
btn.addEventListener("pointercancel", stop);
