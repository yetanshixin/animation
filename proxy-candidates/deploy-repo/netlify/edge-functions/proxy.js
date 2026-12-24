/**
 * AnimeHub 视频代理 —— Netlify Edge Functions 版（Deno 运行时）
 *
 * 设计目标：最大程度缓解"大陆→GitHub"链路的间歇拥塞。
 *
 * 三层防护：
 *   1. 首字节超时 —— 6s 内拿不到响应头判为拥塞，立刻重试
 *   2. 失败重试 —— 主上游超时后换长超时再试一次（拥塞多持续几秒就过）
 *   3. 完整 200 响应走 CDN 缓存 —— 整片下载第二次起不回源
 *
 * 注意：206 分段响应绝不进 CDN 缓存（不同 Range 会错位）。
 */
const OWNER = "yetanshixin";
const REPO = "animation";
const GH_BASE = `https://github.com/${OWNER}/${REPO}/releases/download`;

const MIME = {
  mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm",
  mkv: "video/x-matroska", mov: "video/quicktime",
};

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Range, If-Range",
  "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges, X-Upstream",
};

/** 带 abort 的 fetch，只等响应头（不读 body） */
async function fetchHead(target, method, headers, ms) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  try {
    return await fetch(target, { method, headers, redirect: "follow", signal: ctrl.signal });
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** 顺序重试：首跳短超时快速判定拥塞，失败后长超时再试一次 */
async function fetchWithRetry(target, method, headers) {
  let r = await fetchHead(target, method, headers, 6000);
  if (r && r.status < 500 && r.status !== 429) return r;
  r = await fetchHead(target, method, headers, 25000);
  return r && r.status < 500 ? r : null;
}

export default async (request) => {
  try {
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });

    const url = new URL(request.url);
    const parts = url.pathname.replace(/^\/+/, "").split("/").filter(Boolean);

    // 共享弹幕接口：GET/POST /dm/<id>/<ep>（Netlify Blobs 存储）
    if (parts[0] === "dm") {
      const dmCors = { ...CORS, "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type" };
      if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: dmCors });
      const id = parts[1] || "", ep = parts[2] || "";
      if (!/^[\w-]+$/.test(id) || !/^\d+$/.test(ep)) {
        return new Response("Bad dm path", { status: 400, headers: dmCors });
      }
      const key = `${id}/${ep}.json`;
      try {
        const { getStore } = await import("https://esm.sh/@netlify/blobs@8");
        const store = getStore("danmaku");
        if (request.method === "GET") {
          const data = (await store.get(key, { type: "json" })) || [];
          return new Response(JSON.stringify(data), {
            status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
          });
        }
        if (request.method === "POST") {
          const body = await request.json();
          const cur = (await store.get(key, { type: "json" })) || [];
          // 删除自己的弹幕：{ op: "del", id, token }
          if (body?.op === "del") {
            const id = String(body.id || ""), tk = String(body.token || "");
            if (!id || !tk) return new Response("Bad del", { status: 400, headers: dmCors });
            const before = cur.length;
            const kept = cur.filter((x) => !(x.id === id && x.token === tk));
            if (kept.length === before) {
              return new Response(JSON.stringify({ ok: false, error: "not found or token mismatch" }), {
                status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8" },
              });
            }
            await store.setJSON(key, kept);
            return new Response(JSON.stringify({ ok: true, n: kept.length }), {
              status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8" },
            });
          }
          // 新增弹幕：{ t, text, mode, color, id, token }
          const text = String(body?.text || "").slice(0, 80);
          const t = Number(body?.t);
          const mode = Number(body?.mode) || 0;
          const color = /^#[0-9a-fA-F]{3,8}$/.test(body?.color || "") ? body.color : "#fff";
          const id = String(body?.id || "").slice(0, 40);
          const token = String(body?.token || "").slice(0, 80);
          if (!text || !isFinite(t) || t < 0) return new Response("Bad body", { status: 400, headers: dmCors });
          cur.push({ t: Math.round(t * 10) / 10, text, mode, color, id: id || undefined, token: token || undefined });
          if (cur.length > 5000) cur.splice(0, cur.length - 5000);
          await store.setJSON(key, cur);
          return new Response(JSON.stringify({ ok: true, n: cur.length }), {
            status: 200, headers: { ...dmCors, "Content-Type": "application/json; charset=utf-8" },
          });
        }
      } catch (e) {
        return new Response("dm error: " + e.message, { status: 500, headers: dmCors });
      }
      return new Response("Method not allowed", { status: 405, headers: dmCors });
    }

    // 根路径 / 健康检查 / 心跳端点
    if (parts.length === 0 || parts[0] === "__ping") {
      return new Response("AnimeHub Netlify proxy OK " + new Date().toISOString(), {
        status: 200,
        headers: { ...CORS, "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
      });
    }
    if (parts.length < 2) return new Response("Bad path", { status: 400, headers: CORS });

    const tag = parts[0];
    const file = parts.slice(1).join("/");
    if (!/^[\w.-]+$/.test(tag) || !/^[\w.-]+$/.test(file)) {
      return new Response("Bad chars", { status: 400, headers: CORS });
    }

    const path = `${tag}/${file}`;
    const target = `${GH_BASE}/${path}`;

    const fwd = {};
    const rng = request.headers.get("Range");
    if (rng) fwd["Range"] = rng;
    const ifr = request.headers.get("If-Range");
    if (ifr) fwd["If-Range"] = ifr;

    const method = request.method === "HEAD" ? "HEAD" : "GET";
    const up = await fetchWithRetry(target, method, fwd);

    if (!up) return new Response("Upstream timeout", { status: 504, headers: CORS });
    if (up.status >= 500) return new Response("Upstream " + up.status, { status: 502, headers: CORS });
    if (up.status >= 400) {
      return new Response("Upstream " + up.status, { status: up.status, headers: CORS });
    }

    const ext = (file.split(".").pop() || "").toLowerCase();
    const out = {
      ...CORS,
      "Content-Type": MIME[ext] || "application/octet-stream",
      "Accept-Ranges": "bytes",
    };

    // 缓存策略：只有完整 200（无 Range）才允许 CDN 缓存；206 必须 no-store
    if (up.status === 200 && !rng) {
      out["Cache-Control"] = "public, max-age=86400";
      out["Netlify-CDN-Cache-Control"] =
        "public, max-age=86400, stale-while-revalidate=604800, durable";
    } else {
      out["Cache-Control"] = "no-store";
    }

    const cl = up.headers.get("content-length"); if (cl) out["Content-Length"] = cl;
    const cr = up.headers.get("content-range"); if (cr) out["Content-Range"] = cr;
    const et = up.headers.get("etag"); if (et) out["ETag"] = et;

    // 流式透传，不把整片读进内存
    return new Response(up.body, { status: up.status, headers: out });
  } catch (e) {
    return new Response("Proxy error: " + e.message, { status: 500, headers: CORS });
  }
};
