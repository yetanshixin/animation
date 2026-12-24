/**
 * AnimeHub 视频代理 —— Netlify Edge Functions 版（Deno 运行时）
 * 部署后地址：https://<你的站名>.netlify.app/<tag>/<file>
 *   例：https://xxx.netlify.app/v1/ep001.mp4
 * 作用：代理 GitHub Releases，补上 CORS + Range + 正确 MIME，让浏览器能直接播。
 * 零搬运：文件仍只在 GitHub Releases，这里只是路过转发。
 */
const GH_BASE = "https://github.com/yetanshixin/animation/releases/download";

const MIME = {
  mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm",
  mkv: "video/x-matroska", mov: "video/quicktime",
};

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Range, If-Range",
  "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
};

export default async (request) => {
  try {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });

    const url = new URL(request.url);
    const parts = url.pathname.replace(/^\/+/, "").split("/").filter(Boolean);

    // 根路径 / 健康检查
    if (parts.length === 0) {
      return new Response("AnimeHub Netlify proxy OK", {
        status: 200, headers: { ...CORS, "Content-Type": "text/plain; charset=utf-8" },
      });
    }
    if (parts.length < 2) return new Response("Bad path", { status: 400, headers: CORS });

    const tag = parts[0];
    const file = parts.slice(1).join("/");
    if (!/^[\w.-]+$/.test(tag) || !/^[\w.-]+$/.test(file)) {
      return new Response("Bad chars", { status: 400, headers: CORS });
    }

    const target = `${GH_BASE}/${tag}/${file}`;
    const fwd = {};
    const rng = request.headers.get("Range");
    if (rng) fwd["Range"] = rng;
    const ifr = request.headers.get("If-Range");
    if (ifr) fwd["If-Range"] = ifr;

    const up = await fetch(target, {
      method: request.method === "HEAD" ? "HEAD" : "GET",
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
    const cl = up.headers.get("content-length"); if (cl) out["Content-Length"] = cl;
    const cr = up.headers.get("content-range"); if (cr) out["Content-Range"] = cr;
    const et = up.headers.get("etag"); if (et) out["ETag"] = et;

    // 流式透传，不把整片读进内存
    return new Response(up.body, { status: up.status, headers: out });
  } catch (e) {
    return new Response("Proxy error: " + e.message, { status: 500, headers: CORS });
  }
};
