/* ============================================================================
 * Service Worker（PWA）：缓存页面外壳 / 封面 / 字幕 / 数据脚本，弱网离线可浏览片库
 *   · 视频流（Releases / 代理）不缓存，直接放行
 *   · 页面骨架：stale-while-revalidate；图片/字体：cache-first
 * ==========================================================================*/
const VER = "animehub-v1";
const CORE = [
  "./", "./index.html", "./watch.html",
  "./css/style.css", "./js/common.js", "./js/validate.js", "./js/app.js",
  "./js/watch.js", "./js/danmaku.js", "./js/comments.js", "./js/download.js", "./js/subs-utils.js",
  "./data/site.js", "./data/durations.js", "./data/search-index.js", "./data/animes/index.js",
  "./manifest.webmanifest",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VER).then((c) => c.addAll(CORE).catch(() => {})).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VER).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

const isAsset = (url) =>
  /\/assets\/(cover|subs|danmaku)\//.test(url) || /\.(png|jpg|jpeg|webp|svg|vtt|json)$/i.test(url);

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;            // 视频/代理/豆瓣等跨域一律放行
  if (/\/_transcoded\//.test(url.pathname)) return;

  if (isAsset(url.pathname)) {
    // 缓存优先（封面 / 字幕 / 弹幕数据）
    e.respondWith(
      caches.match(req).then((hit) => hit || fetch(req).then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(VER).then((c) => c.put(req, copy));
        }
        return res;
      }).catch(() => hit))
    );
    return;
  }

  // 页面与脚本：网络优先，失败回退缓存（stale-while-revalidate 思路）
  e.respondWith(
    fetch(req).then((res) => {
      if (res.ok) {
        const copy = res.clone();
        caches.open(VER).then((c) => c.put(req, copy));
      }
      return res;
    }).catch(() => caches.match(req).then((hit) => hit || caches.match("./index.html")))
  );
});
