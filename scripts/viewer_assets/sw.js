// @ts-check
/* Mac Ops service worker (served by scripts/job_viewer.py at /<token>/sw.js, scope /<token>/).

Network first: when the Mac answers, the page is live and a copy is saved. When it doesn't answer
(asleep, lid closed, offline) within TIMEOUT_MS, the saved copy is shown with an "Offline · saved …"
bar on top. Knows nothing about particular jobs, so new jobs and pages need no change here.
Bump VERSION when this file changes in a way that needs old caches dropped. */
const VERSION = "macops-v1";
const TIMEOUT_MS = 4000; // a sleeping Mac makes requests hang, not fail, so give up after 4 s
const SCOPE = new URL(/** @type {any} */ (self).registration.scope).pathname; // "/<token>/"
const sw = /** @type {ServiceWorkerGlobalScope} */ (/** @type {unknown} */ (self));

sw.addEventListener("install", () => sw.skipWaiting());
sw.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== VERSION) await caches.delete(k);
  await sw.clients.claim();
})()));

/** Fetch with a timeout; rejects if the Mac doesn't answer in time. */
function fetchLive(req) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  return fetch(req, { signal: ctl.signal, cache: "no-store" }).finally(() => clearTimeout(t));
}

/** Save a copy of a live page, stamped with when it was saved. */
async function save(url, res) {
  if (!res.ok || !(res.headers.get("content-type") || "").includes("text/html")) return;
  const body = await res.clone().arrayBuffer();
  const h = new Headers(res.headers);
  h.set("x-saved-at", new Date().toISOString());
  const cache = await caches.open(VERSION);
  await cache.put(url, new Response(body, { status: 200, headers: h }));
}

function ago(d) {
  const m = Math.round((Date.now() - d.getTime()) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
}

function stamp(d) {
  return d.toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false });
}

const BAR = (saved, where) =>  // where: "top" (no back bar), "in" (our page, under the bar), "under"
  `<div id="jv-offline" style="position:relative;z-index:2147483647;display:flex;
align-items:center;gap:10px;padding:${where === "top" ? "calc(8px + env(safe-area-inset-top))" : "8px"} 14px 8px;margin:${where === "in" ? "-10px -12px 10px" : "0"};background:#ff9f0a;color:#1d1d1f;
font:600 13px/1.3 -apple-system,system-ui,sans-serif"><span style="flex:1">Offline · saved ${stamp(saved)}
<span style="font-weight:400">(${ago(saved)})</span></span><a href="#" onclick="location.reload();return false"
style="color:#1d1d1f;font-weight:700;text-decoration:underline">Retry</a></div>`;

/** The saved copy with the offline bar inserted right after <body>. */
async function offlineCopy(cached) {
  const saved = new Date(cached.headers.get("x-saved-at") || Date.now());
  let html = await cached.text();
  const nav = /<nav class="jv-top[^"]*">[\s\S]*?<\/nav>/i;  // job pages: under the back bar
  if (nav.test(html)) return page(html.replace(nav, (m) => m + BAR(saved, m.includes("jv-in") ? "in" : "under")));
  const bar = BAR(saved, "top");
  html = /<body[^>]*>/i.test(html) ? html.replace(/<body[^>]*>/i, (m) => m + bar) : bar + html;
  return page(html);
}

function page(html) {
  return new Response(html, { headers: { "content-type": "text/html; charset=utf-8" } });
}

/** No saved copy of this page: list the pages that are saved. */
async function offlineList() {
  const cache = await caches.open(VERSION);
  const items = [];
  for (const req of await cache.keys()) {
    const u = new URL(req.url);
    if (u.pathname.match(/\.(png|webmanifest|js)$/)) continue;
    const r = await cache.match(req);
    const t = new Date((r && r.headers.get("x-saved-at")) || 0);
    const name = u.pathname.slice(SCOPE.length) || "Jobs";
    items.push(`<li><a href="${u.pathname}${u.search}">${name}</a> <small>${stamp(t)}</small></li>`);
  }
  return new Response(`<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Offline</title><style>body{font:15px/1.5 -apple-system,system-ui;margin:0;padding:calc(16px + env(safe-area-inset-top)) 16px;
background:#000;color:#f5f5f7}a{color:#3b9bff}small{color:#98989f}li{margin:6px 0}</style>
<h2>Offline</h2><p>The Mac isn't answering (asleep or offline), and this page wasn't saved yet. Saved pages:</p>
<ul>${items.join("") || "<li>none yet</li>"}</ul><p><a href="#" onclick="location.reload();return false">Retry</a></p>`,
    { headers: { "content-type": "text/html; charset=utf-8" } });
}

sw.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin || !url.pathname.startsWith(SCOPE)) return;
  const asset = /\.(png|webmanifest)$/.test(url.pathname);
  e.respondWith((async () => {
    const cache = await caches.open(VERSION);
    if (asset) {  // icons and manifest: saved copy first
      const hit = await cache.match(req);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) await cache.put(req, res.clone());
      return res;
    }
    try {
      const res = await fetchLive(req);
      e.waitUntil(save(req.url, res));
      return res;
    } catch {
      const hit = await cache.match(req.url, { ignoreSearch: false });
      return hit ? offlineCopy(hit) : offlineList();
    }
  })());
});

// The job list sends {type: "refresh", urls: [...]} after loading live: save every main page.
sw.addEventListener("message", (e) => {
  const d = e.data || {};
  if (d.type !== "refresh" || !Array.isArray(d.urls)) return;
  e.waitUntil(Promise.all(d.urls.map(async (u) => {
    try {
      await save(new URL(u, location.origin).href, await fetchLive(u));
    } catch { /* Mac stopped answering mid-refresh: keep the older copy */ }
  })));
});
