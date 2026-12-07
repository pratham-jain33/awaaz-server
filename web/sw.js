// Network-first service worker: you always get the latest files when online; cache only as offline fallback.
// Bump nothing to update the app: just edit files and reload. API calls are never cached.

// Inside the Capacitor WebView a service worker serves a stale shell and causes
// white screens. Registration is skipped in app.js; this is the second line of
// defence for a worker that was installed by an earlier browser session.
// `window` does not exist in a worker scope, so this checks the global object.
if (typeof self !== "undefined" && self.Capacitor) {
  self.registration.unregister();
} else {
  const CACHE = "awaaz-shell";
  self.addEventListener("install", () => self.skipWaiting());
  self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener("fetch", (e) => {
    const url = new URL(e.request.url);
    if (e.request.method !== "GET" || url.pathname.startsWith("/api")) return;
    e.respondWith(
      fetch(e.request).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return res;
      }).catch(() => caches.match(e.request))
    );
  });
}
