/**
 * EdgeOne Pages Edge Function —— 番剧馆视频代理（catch-all）
 *
 * 作用：把 https://<你的站点>/<tag>/<file> 转发到
 *       https://github.com/yetanshixin/animation/releases/download/<tag>/<file>
 * 并补齐 CORS / Range，让浏览器能直接 <video> 播放。
 *
 * 部署：本项目根目录必须含 edge-functions/ 目录（注意是 edge-functions，不是 functions）。
 *       本文件名为 edge-functions/[[default]].js，[[default]] 表示匹配根下的任意多级路径，
 *       即 catch-all。静态文件优先级高于函数，所以 index.html 等不受影响。
 *
 * 访问：https://<站点>/v1/ep001.mp4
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

export default async function onRequest(context) {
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

  try {
    const up = await fetch(target, {
      method: req.method === "HEAD" ? "HEAD" : "GET",
      headers: fwd,
      redirect: "follow",
    });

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
  } catch (e) {
    return new Response("Proxy error: " + e.message, { status: 500, headers: CORS });
  }
}
