/**
 * AnimeHub 视频代理 Worker（精简稳定版）
 * 部署后地址：https://<worker>.workers.dev/<tag>/<file>
 */
export default {
  async fetch(request, env) {
    try {
      const url = new URL(request.url);
      const cors = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "Range, If-Range",
        "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
      };

      // 共享弹幕接口：GET/POST /dm/<id>/<ep>（需要绑定 KV：变量名 DM_KV）
      const parts0 = url.pathname.replace(/^\/+/, "").split("/").filter(Boolean);
      if (parts0[0] === "dm") {
        const dmCors = { ...cors, "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type" };
        if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: dmCors });
        const id = parts0[1] || "", ep = parts0[2] || "";
        if (!/^[\w-]+$/.test(id) || !/^\d+$/.test(ep)) {
          return new Response("Bad dm path", { status: 400, headers: dmCors });
        }
        if (!env || !env.DM_KV) {
          return new Response("DM_KV not bound", { status: 503, headers: dmCors });
        }
        const key = `dm:${id}:${ep}`;
        try {
          if (request.method === "GET") {
            const data = (await env.DM_KV.get(key, "json")) || [];
            return new Response(JSON.stringify(data), {
              status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
            });
          }
          if (request.method === "POST") {
            const body = await request.json();
            const cur = (await env.DM_KV.get(key, "json")) || [];
            if (body?.op === "del") {
              const id = String(body.id || ""), tk = String(body.token || "");
              if (!id || !tk) return new Response("Bad del", { status: 400, headers: dmCors });
              const kept = cur.filter((x) => !(x.id === id && x.token === tk));
              if (kept.length === cur.length) {
                return new Response(JSON.stringify({ ok: false, error: "not found or token mismatch" }), {
                  status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8" },
                });
              }
              await env.DM_KV.put(key, JSON.stringify(kept));
              return new Response(JSON.stringify({ ok: true, n: kept.length }), {
                status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8" },
              });
            }
            const text = String(body?.text || "").slice(0, 80);
            const t = Number(body?.t);
            const mode = Number(body?.mode) || 0;
            const color = /^#[0-9a-fA-F]{3,8}$/.test(body?.color || "") ? body.color : "#fff";
            const id = String(body?.id || "").slice(0, 40);
            const token = String(body?.token || "").slice(0, 80);
            if (!text || !isFinite(t) || t < 0) return new Response("Bad body", { status: 400, headers: dmCors });
            cur.push({ t: Math.round(t * 10) / 10, text, mode, color, id: id || undefined, token: token || undefined });
            if (cur.length > 5000) cur.splice(0, cur.length - 5000);
            await env.DM_KV.put(key, JSON.stringify(cur));
            return new Response(JSON.stringify({ ok: true, n: cur.length }), {
              status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8" },
            });
          }
        } catch (e) {
          return new Response("dm error: " + e.message, { status: 500, headers: dmCors });
        }
        return new Response("Method not allowed", { status: 405, headers: dmCors });
      }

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
