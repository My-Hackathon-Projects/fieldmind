const CACHE = "fieldmind-shell-v4";
// Long enough for the laptop on a busy Wi-Fi, short enough that offline starts stay quick.
const SHELL_TIMEOUT_MS = 4000;
const VENDOR = "/vendor/";
const SHELL = [
  "/",
  "/style.css",
  "/manifest.webmanifest",
  "/icon-192.png",
  "/icon-512.png",
  "/js/api.js",
  "/js/ask.js",
  "/js/dashboard.js",
  "/js/dictation.js",
  "/js/log.js",
  "/js/main.js",
  "/js/ondevice.js",
  "/js/phonemode.js",
  "/js/recorder.js",
  "/js/status.js",
  "/js/tabs.js",
  "/js/ui.js",
  "/vendor/wllama/index.js",
  "/vendor/wllama/wllama.wasm",
  "/vendor/wllama/compat/wllama.wasm",
  "/vendor/wllama/LICENCE",
  "/vendor/wllama/LICENSE-llama.cpp",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))),
  );
});

// The shell comes from the laptop whenever it answers, so every file of a page is from one
// version (a cached old module next to a new one stops the app from starting). Without the
// laptop the cached copy starts the app. /api/, /models/ and other requests are not handled.
async function fromShell(event) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(event.request, { signal: AbortSignal.timeout(SHELL_TIMEOUT_MS) });
    if (response.ok) event.waitUntil(cache.put(event.request, response.clone()));
    return response;
  } catch (err) {
    const cached = await cache.match(event.request, { ignoreSearch: true });
    if (cached) return cached;
    throw err;
  }
}

// The vendored runtime changes only together with CACHE, so a refresh would download its 10 to
// 17 MB wasm files again on every start for nothing.
async function fromVendor(event) {
  const cache = await caches.open(CACHE);
  const cached = await cache.match(event.request, { ignoreSearch: true });
  if (cached) return cached;
  const response = await fetch(event.request);
  if (response.ok) event.waitUntil(cache.put(event.request, response.clone()));
  return response;
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  const isShell = url.origin === self.location.origin && SHELL.includes(url.pathname);
  if (event.request.method !== "GET" || !isShell) return;
  event.respondWith(url.pathname.startsWith(VENDOR) ? fromVendor(event) : fromShell(event));
});
