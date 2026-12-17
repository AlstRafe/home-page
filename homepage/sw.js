// The portal's service worker (/sw.js, registered by every portal page; scope: the whole origin).
// It does two things only:
//  - a page that cannot be reached at all (the VM or the visitor's connection is down) gets the offline
//    page (/offline.html: what happened, the backup site on GitHub Pages) instead of the browser's error;
//  - the portal's versioned files (/portal.css?v=..., the icons) come from its cache.
// Everything else goes to the network as before (navigation preload: no extra wait for pages); answers
// from the server, 404 and 503 included, are shown as they are.
"use strict";

const CACHE = "portal-1";
const OFFLINE = "/offline.html";
const KEPT = /^\/(portal\.css|favicon\.svg|icon-192\.png|apple-touch-icon\.png)$/;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.add(new Request(OFFLINE, { cache: "reload" })))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) {
        if (name !== CACHE) await caches.delete(name);
      }
      if (self.registration.navigationPreload) await self.registration.navigationPreload.enable();
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (request.mode === "navigate") {
    event.respondWith(
      (async () => {
        try {
          const preloaded = await event.preloadResponse;
          return preloaded || (await fetch(request));
        } catch {
          return (await caches.match(OFFLINE)) || Response.error();
        }
      })(),
    );
    return;
  }
  if (KEPT.test(url.pathname) && url.searchParams.has("v")) {
    event.respondWith(
      (async () => {
        const cache = await caches.open(CACHE);
        const kept = await cache.match(request);
        if (kept) return kept;
        const answer = await fetch(request);
        if (answer.ok) {
          // one version of each file: the older ones go
          for (const old of await cache.keys()) {
            if (new URL(old.url).pathname === url.pathname) await cache.delete(old);
          }
          await cache.put(request, answer.clone());
        }
        return answer;
      })(),
    );
  }
});
