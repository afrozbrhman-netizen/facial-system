const CACHE_NAME = "attendance-studio-v2-4";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/css/style.css",
  "/static/js/api.js",
  "/static/js/auth.js",
  "/static/js/scanner.js",
  "/static/js/dashboard.js",
  "/static/js/employees.js",
  "/static/js/records.js",
  "/static/js/settings.js",
  "/static/js/features.js",
  "/static/js/app.js",
  "/static/icons/icon-192.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Always hit network directly for API calls and uploads
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/uploads/") || event.request.method !== "GET") {
    return;
  }
  event.respondWith(
    fetch(event.request)
      .then((res) => {
        if (res && res.status === 200 && res.type === "basic") {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(event.request).then((cached) => cached || caches.match("/")))
  );
});
