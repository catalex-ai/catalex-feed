// Offline for the research feed: the page shell, the day's cards and their screenshots.
// API reads are network-first with the cache as fallback; screenshots are cache-first.
// POSTs are never cached here: the page queues marks in IndexedDB while offline.
const SHELL = "feed-shell-v31";
const DATA = "feed-data-v1";
const KEEP_DAYS = 7;
const FILES = ["./", "index.html", "feed.css", "marked.min.js", "purify.min.js", "util.js", "feed.js", "manifest.webmanifest", "icon.svg", "icon-192.png", "icon-512.png"];
const scoped = f => new URL(f, self.registration.scope).href;

self.addEventListener("install", e => {
  e.waitUntil(caches.open(SHELL).then(c => Promise.all(FILES.map(f => c.add(scoped(f)).catch(() => {})))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (![SHELL, DATA].includes(k)) await caches.delete(k);
    const cutoff = new Date(Date.now() - KEEP_DAYS * 864e5).toISOString().slice(0, 10);
    const c = await caches.open(DATA);
    for (const req of await c.keys()) {
      const m = new URL(req.url).pathname.match(/^\/shots\/(\d{4}-\d{2}-\d{2})\//) || new URL(req.url).search.match(/day=(\d{4}-\d{2}-\d{2})/);
      if (m && m[1] < cutoff) await c.delete(req);
    }
    await self.clients.claim();
  })());
});

// One cache entry per profile: the same URL gives each reader their own saves and seen marks.
function cardsKey(req) {
  const u = new URL(req.url);
  u.searchParams.set("_p", req.headers.get("X-Feed-Profile") || "");
  return u.href;
}

async function prefetchShots(res, token) {
  try {
    const cards = await res.json();
    const list = Array.isArray(cards) ? cards : (cards && cards.cards) || [];
    const urls = new Set();
    for (const c of list) {
      if (c.shot_url) urls.add(c.shot_url);
      for (const r of c.related || []) if (r.shot_url) urls.add(r.shot_url);
    }
    const cache = await caches.open(DATA);
    for (const u of urls) {
      const href = new URL(u + (u.includes("?") ? "&" : "?") + "t=" + encodeURIComponent(token), self.location.origin).href;
      if (await cache.match(href)) continue;
      try { const r = await fetch(href); if (r.ok) await cache.put(href, r); } catch {}
    }
  } catch {}
}

async function networkFirst(req, key, onFresh) {
  const cache = await caches.open(DATA);
  try {
    const res = await fetch(req);
    if (res.ok) { await cache.put(key, res.clone()); if (onFresh) onFresh(res.clone()); }
    return res;
  } catch {
    const hit = await cache.match(key);
    return hit || new Response(JSON.stringify({ error: "offline" }), { status: 503, headers: { "Content-Type": "application/json" } });
  }
}

async function cacheFirst(req, name) {
  const cache = await caches.open(name);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok || res.type === "opaque") await cache.put(req, res.clone());
  return res;
}

async function shell(req) {
  const cache = await caches.open(SHELL);
  try {
    const res = await fetch(req);
    if (res.ok) await cache.put(req.mode === "navigate" ? scoped("./") : req, res.clone());
    return res;
  } catch {
    return (await cache.match(req.mode === "navigate" ? scoped("./") : req, { ignoreSearch: req.mode === "navigate" }))
      || (await cache.match(scoped("index.html"))) || Response.error();
  }
}

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const u = new URL(req.url);
  if (u.origin === self.location.origin) {
    if (u.pathname === "/api/cards") {
      const token = req.headers.get("X-Feed-Token") || "";
      e.respondWith(networkFirst(req, cardsKey(req), res => e.waitUntil(prefetchShots(res, token))));
    } else if (u.pathname === "/api/profiles" || u.pathname === "/api/collections") {
      e.respondWith(networkFirst(req, req.url));
    } else if (u.pathname.startsWith("/api/")) {
      return; // jobs need the laptop: no cache
    } else if (u.pathname.startsWith("/shots/")) {
      e.respondWith(cacheFirst(req, DATA));
    } else {
      e.respondWith(shell(req));
    }
  } else if (/^fonts\.(googleapis|gstatic)\.com$/.test(u.hostname)) {
    e.respondWith(cacheFirst(req, SHELL).catch(() => Response.error()));
  }
});
