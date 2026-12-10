/**
 * EdgeOne Pages Edge Function —— 番剧馆视频代理
 *
 * 作用：把 https://<你的站点>/<tag>/<file> 转发到
 *       https://github.com/yetanshixin/animation/releases/download/<tag>/<file>
 * 并补齐 CORS / Range 支持，让浏览器能直接 <video> 播放。
 *
 * 部署：把本文件放到项目根目录的 functions/ 目录下，路径决定路由。
 *       本文件名为 functions/[[default]].js —— [[default]] 表示"匹配所有路径"，
 *       相当于 catch-all，无需为每集建一个函数。
 *
 * 用法：部署后访问 https://<站点>/v1/ep001.mp4 即可。
 */

const REPO_OWNER = "yetanshixin";
const REPO_NAME  = "animation";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Range, If-Range",
  "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
};

const MIME = {
  mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm",
  mkv: "video/x-matroska", mov: "video/quicktime", avi: "video/x-msvideo",
  vtt: "text/vtt", ass: "text/plain", srt: "text/plain",
};

export function onRequest(context) {
  // EdgeOne Pages Functions: context.request 是 Request
  const req = context.request;
  const url = new URL(req.url);

  if (req.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS });
  }

  // 解析路径：/<tag>/<file...>
  const parts = url.pathname.replace(/^\/+/, "").split("/");
  if (parts.length < 2) {
    return new Response("AnimeHub proxy OK", {
      status: 200,
      headers: { ...CORS, "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  const tag = parts[0];
  const file = parts.slice(1).join("/");
  if (!/^[\w.-]+$/.test(tag) || !/^[\w./-]+$/.test(file)) {
    return new Response("Bad path", { status: 400, headers: CORS });
  }

  const target =
    `https://github.com/${REPO_OWNER}/${REPO_NAME}/releases/download/${tag}/${file}`;

  // 转发 Range / If-Range，保证拖动进度条可用
  const fwd = {};
  const rng = req.headers.get("Range");
  if (rng) fwd["Range"] = rng;
  const ifr = req.headers.get("If-Range");
  if (ifr) fwd["If-Range"] = ifr;

  return fetch(target, {
    method: req.method === "HEAD" ? "HEAD" : "GET",
    headers: fwd,
    redirect: "follow",
  }).then((up) => {
    if (up.status >= 400) {
      return new Response("Upstream " + up.status, { status: up.status, headers: CORS });
    }
    const ext = (file.split(".").pop() || "").toLowerCase();
    const out = {
      ...CORS,
      "Content-Type": MIME[ext] || "application/octet-stream",
      "Accept-Ranges": "bytes",
      "Cache-Control": "public, max-age=86400",
    };
    const cl = up.headers.get("Content-Length");
    if (cl) out["Content-Length"] = cl;
    const cr = up.headers.get("Content-Range");
    if (cr) out["Content-Range"] = cr;
    const et = up.headers.get("ETag");
    if (et) out["ETag"] = et;

    // 直接流式返回，不缓冲整个视频
    return new Response(up.body, { status: up.status, headers: out });
  }).catch((e) => new Response("Proxy error: " + e.message, { status: 500, headers: CORS }));
}
