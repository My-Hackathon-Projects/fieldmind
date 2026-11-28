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
async function fromShell(event, url) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(url.href, { signal: AbortSignal.timeout(SHELL_TIMEOUT_MS) });
    if (response.ok) event.waitUntil(cache.put(url.href, response.clone()));
    return response;
  } catch (err) {
    const cached = await cache.match(url.href, { ignoreSearch: true });
    if (cached) return cached;
    throw err;
  }
}

// The vendored runtime changes only together with CACHE, so a refresh would download its 10 to
// 17 MB wasm files again on every start for nothing.
async function fromVendor(event, url) {
  const cache = await caches.open(CACHE);
  const cached = await cache.match(url.href, { ignoreSearch: true });
  if (cached) return cached;
  const response = await fetch(url.href);
  if (response.ok) event.waitUntil(cache.put(url.href, response.clone()));
  return response;
}

// The worker only ever fetches the app's own shell files from the laptop that served it, by a URL
// checked here. A request to any other origin is refused; /api/ and /models/ on the laptop pass
// straight to the network without the worker.
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) {
    event.respondWith(Response.error());
    return;
  }
  if (event.request.method !== "GET" || !SHELL.includes(url.pathname)) return;
  event.respondWith(url.pathname.startsWith(VENDOR) ? fromVendor(event, url) : fromShell(event, url));
});
