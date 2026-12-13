/* Service worker do launcher: cache só do shell estático.
   NUNCA cacheia chamadas à RunPod nem o zip do pacote. */
const CACHE = "beyond-launcher-v1";
const SHELL = ["./", "index.html", "styles.css", "logic.js", "app.js",
               "manifest.json", "icon-192.png", "icon-512.png"];
self.addEventListener("install", (ev) => {
  ev.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))
    .then(() => self.skipWaiting()));
});
self.addEventListener("activate", (ev) => {
  ev.waitUntil(caches.keys()
    .then((ks) => Promise.all(ks.filter((k) => k !== CACHE)
      .map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (ev) => {
  const url = new URL(ev.request.url);
  if (url.origin !== location.origin
      || url.pathname.endsWith("beyond-studio-ai.zip")) return;
  ev.respondWith(
    fetch(ev.request)
      .then((r) => {
        const copy = r.clone();
        caches.open(CACHE).then((c) => c.put(ev.request, copy));
        return r;
      })
      .catch(() => caches.match(ev.request)));
});
