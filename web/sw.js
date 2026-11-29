const CACHE = "fieldmind-shell-v10";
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
  "/js/brief.js",
  "/js/dashboard.js",
  "/js/dictation.js",
  "/js/hidden.js",
  "/js/incidents.js",
  "/js/log.js",
  "/js/main.js",
  "/js/nav.js",
  "/js/ondevice.js",
  "/js/orb.js",
  "/js/outbox.js",
  "/js/phonemode.js",
  "/js/recorder.js",
  "/js/speech.js",
  "/js/sphere.js",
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
const fromShell = async (event, path) => {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(path, { signal: AbortSignal.timeout(SHELL_TIMEOUT_MS) });
    if (response.ok) event.waitUntil(cache.put(path, response.clone()));
    return response;
  } catch (err) {
    const cached = await cache.match(path, { ignoreSearch: true });
    if (cached) return cached;
    throw err;
  }
};

// The vendored runtime changes only together with CACHE, so a refresh would download its 10 to
// 17 MB wasm files again on every start for nothing.
const fromVendor = async (event, path) => {
  const cache = await caches.open(CACHE);
  const cached = await cache.match(path, { ignoreSearch: true });
  if (cached) return cached;
  const response = await fetch(path);
  if (response.ok) event.waitUntil(cache.put(path, response.clone()));
  return response;
};

// The worker only ever fetches the app's own shell files, and only by a path taken from the SHELL
// list itself, so nothing from the request reaches fetch. A request to any other origin is
// refused; /api/ and /models/ on the laptop pass straight to the network without the worker.
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) {
    event.respondWith(Response.error());
    return;
  }
  const path = SHELL.find((entry) => entry === url.pathname);
  if (event.request.method !== "GET" || path === undefined) return;
  event.respondWith(path.startsWith(VENDOR) ? fromVendor(event, path) : fromShell(event, path));
});
