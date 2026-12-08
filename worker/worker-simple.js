/**
 * AnimeHub 视频代理 Worker（精简稳定版）
 * 部署后地址：https://<worker>.workers.dev/<tag>/<file>
 */
export default {
  async fetch(request) {
    try {
      const url = new URL(request.url);
      const cors = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "Range, If-Range",
        "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
      };

      if (request.method === "OPTIONS") {
        return new Response(null, { status: 204, headers: cors });
      }

      if (url.pathname === "/" || url.pathname === "/health") {
        return new Response("AnimeHub video proxy OK", {
          status: 200,
          headers: { ...cors, "Content-Type": "text/plain; charset=utf-8" },
        });
      }

      const parts = url.pathname.replace(/^\/+/, "").split("/");
      if (parts.length < 2) {
        return new Response("Bad path", { status: 400, headers: cors });
      }
      const tag = parts[0];
      const file = parts.slice(1).join("/");
      if (!/^[\w.-]+$/.test(tag) || !/^[\w.-]+$/.test(file)) {
        return new Response("Bad chars", { status: 400, headers: cors });
      }

      const target = "https://github.com/yetanshixin/animation/releases/download/" + tag + "/" + file;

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
        return new Response("Upstream " + up.status, { status: up.status, headers: cors });
      }

      // 按扩展名给正确的 MIME，避免 mkv 被误标成 mp4
      const ext = (file.split(".").pop() || "").toLowerCase();
      const MIME = {
        mp4: "video/mp4",
        m4v: "video/mp4",
        webm: "video/webm",
        mkv: "video/x-matroska",
        mov: "video/quicktime",
        avi: "video/x-msvideo",
      };
      const out = {
        ...cors,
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

      return new Response(up.body, { status: up.status, headers: out });
    } catch (e) {
      return new Response("Worker error: " + e.message, { status: 500 });
    }
  },
};
