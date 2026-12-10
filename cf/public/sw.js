/* 指数体温 · Service Worker
 *
 * 目标：装上桌面后，地铁里打开也能看到上一次读到的快照，而不是浏览器的恐龙页。
 * 策略：
 *   /api/*            网络优先（4s 超时）→ 失败读缓存，并在响应头标 x-from-cache: 1
 *   导航请求           网络优先 → 失败回退外壳
 *   其它静态资源       缓存优先
 *
 * 发版：改 VERSION，旧的缓存在 activate 时清掉。
 */
const VERSION = "v6-2026-12-10";
const SHELL = ["/", "/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png"];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(VERSION)
      .then(c => c.addAll(SHELL).catch(() => undefined))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== VERSION).map(k => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

/** 页面为了绕开浏览器缓存会带 ?t=时间戳，缓存键要把它去掉，否则每次都 miss */
function canonical(req) {
  const url = new URL(req.url);
  url.searchParams.delete("t");
  return url.toString();
}

function withTimeout(req, ms) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  return fetch(req, { signal: ctrl.signal }).finally(() => clearTimeout(timer));
}

async function networkFirst(req, meta) {
  const cache = await caches.open(VERSION);
  const key = canonical(req);
  try {
    const res = await withTimeout(req, 4000);
    if (res && res.ok) {
      cache.put(key, res.clone());
      return res;
    }
    throw new Error("HTTP " + (res ? res.status : "?"));
  } catch (err) {
    const hit = await cache.match(key);
    if (!hit) throw err;
    const body = await hit.blob();
    const headers = new Headers(hit.headers);
    headers.set("x-from-cache", "1");
    if (meta === "json") headers.set("content-type", "application/json; charset=utf-8");
    return new Response(body, { status: 200, headers });
  }
}

async function cacheFirst(req) {
  const cache = await caches.open(VERSION);
  const hit = await cache.match(canonical(req));
  if (hit) return hit;
  const res = await fetch(req);
  if (res && res.ok) cache.put(canonical(req), res.clone());
  return res;
}

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/api/")) {
    event.respondWith(
      networkFirst(req, "json").catch(() =>
        new Response(JSON.stringify({ error: "offline", cached: false }), {
          status: 503,
          headers: { "content-type": "application/json; charset=utf-8" },
        }),
      ),
    );
    return;
  }

  if (req.mode === "navigate") {
    event.respondWith(
      networkFirst(req, "html").catch(async () => {
        const cache = await caches.open(VERSION);
        const shell = await cache.match("/");
        return shell || new Response("离线，且没有缓存的外壳", { status: 503 });
      }),
    );
    return;
  }

  event.respondWith(cacheFirst(req));
});
