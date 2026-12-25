/**
 * AnimeHub 视频代理 —— Netlify Edge Functions 版（Deno 运行时）
 *
 * 设计目标：最大程度缓解"大陆→GitHub"链路的间歇拥塞。
 *
 * 四层防护：
 *   1. 首字节超时 —— 6s 内拿不到响应头判为拥塞，立刻重试
 *   2. 失败重试 —— 主上游超时后换长超时再试一次（拥塞多持续几秒就过）
 *   3. 按固定大小分块 + Cache API 块级缓存 —— 206 不能进缓存，就把 Range 对齐到 9MB 整块，
 *      每块以完整 200 存进 Netlify Cache API；再次请求同一块直接命中，不再走国际回源
 *   4. 完整 200（无 Range）仍走 CDN 缓存
 *
 * Cache API 限制（官方文档）：
 *   · 每次调用最多 100 次 lookup / 20 次 put —— 超出后静默失效，所以代码里显式计数
 *   · 单条响应最大 10MB —— 分块 9MB 留余量
 *   · 缓存只在同一区域共享，站点重新部署会清空
 */
const OWNER = "yetanshixin";
const REPO = "animation";
const GH_BASE = `https://github.com/${OWNER}/${REPO}/releases/download`;

const CACHE_NAME = "ah-video-chunks-v1";
const CHUNK = 9 * 1024 * 1024;     // 单块 9MB（Cache API 单条上限 10MB）
const MAX_LOOKUPS = 100;           // 每次调用 Cache API 查询上限
const MAX_WRITES = 20;             // 每次调用 Cache API 写入上限
const CHUNK_TTL_HEADER = "public, max-age=2592000";     // 块缓存 30 天
const META_TTL_HEADER = "public, max-age=21600";        // 元数据 6 小时

const MIME = {
  mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm",
  mkv: "video/x-matroska", mov: "video/quicktime",
};

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Range, If-Range",
  "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges, ETag, X-Chunk-Cache, X-Proxy-Version",
};

/** 进程内元数据记忆：{ total, etag } 按 path 存，省一次 Cache API lookup */
const META_MEM = new Map();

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

/* ── 缓存 key ──────────────────────────────────────────────────────── */
const chunkKey = (tag, file, idx, etag) =>
  `https://ah-chunk.local/${encodeURIComponent(tag)}/${encodeURIComponent(file)}/${idx}?v=${encodeURIComponent(etag || "0")}`;
const metaKey = (tag, file) =>
  `https://ah-meta.local/${encodeURIComponent(tag)}/${encodeURIComponent(file)}`;

/** 读/写单个块；缓存命中返回已有 body，未命中回源整块并顺便写缓存 */
async function acquireChunk(ctx, idx) {
  const meta = ctx.meta;

  // 1) 命中块缓存
  if (meta && ctx.cache && ctx.lookups < MAX_LOOKUPS) {
    ctx.lookups += 1;
    let hit = null;
    try { hit = await ctx.cache.match(new Request(chunkKey(ctx.tag, ctx.file, idx, meta.etag))); } catch {}
    if (hit && hit.body) {
      return { reader: hit.body.getReader(), fromCache: true, accumulate: false, putKey: null, parts: null, bytes: 0,
        expect: Math.min(CHUNK, meta.total - idx * CHUNK) };
    }
  }

  // 2) 回源拉整块
  const cs = idx * CHUNK;
  const ce = meta?.total ? Math.min(cs + CHUNK - 1, meta.total - 1) : cs + CHUNK - 1;
  const up = await fetchWithRetry(ctx.target, "GET", { Range: `bytes=${cs}-${ce}` });
  if (!up) throw new Error("upstream timeout");
  if (up.status === 416) throw Object.assign(new Error("range not satisfiable"), { status: 416 });
  if (up.status >= 400) throw Object.assign(new Error("Upstream " + up.status), { status: up.status });

  // 解析总大小 / etag（首次请求时顺带拿到，之后的块直接复用）
  let total = meta?.total || 0;
  let etag = meta?.etag || "";
  const cr = up.headers.get("content-range");
  if (cr) {
    const m = /\/(\d+)\s*$/.exec(cr);
    if (m) total = Number(m[1]);
  } else if (up.status === 200) {
    const cl = up.headers.get("content-length");
    if (cl) total = Number(cl);
  }
  etag = up.headers.get("etag") || etag || "";

  if (!ctx.meta) {
    ctx.meta = { total, etag };
    META_MEM.set(ctx.path, ctx.meta);
    if (ctx.cache && ctx.writes < MAX_WRITES) {
      ctx.writes += 1;
      try {
        await ctx.cache.put(
          new Request(metaKey(ctx.tag, ctx.file)),
          new Response(JSON.stringify(ctx.meta), {
            status: 200,
            headers: { "content-type": "application/json", "cache-control": META_TTL_HEADER },
          }),
        );
      } catch {}
    }
  }

  let accumulate = false;
  let putKey = null;
  // 只有完整 206（整块）才值得缓存；写名额用完就不再缓存
  if (ctx.cache && up.status === 206 && ctx.writes < MAX_WRITES) {
    ctx.writes += 1;
    accumulate = true;
    putKey = chunkKey(ctx.tag, ctx.file, idx, ctx.meta.etag);
  }
  return { reader: up.body.getReader(), fromCache: false, accumulate, putKey, parts: accumulate ? [] : null, bytes: 0,
    expect: Math.min(CHUNK, ctx.meta.total - idx * CHUNK) };
}

/** 把读完整的一块写进 Cache API（响应必须是 200 + 可缓存头） */
async function putChunk(ctx, cur) {
  try {
    const blob = new Blob(cur.parts);
    const resp = new Response(blob, {
      status: 200,
      headers: {
        "content-type": "application/octet-stream",
        "content-length": String(cur.bytes),
        "cache-control": CHUNK_TTL_HEADER,
      },
    });
    await ctx.cache.put(new Request(cur.putKey), resp);
  } catch {}
}

/** 把 [start,end] 这段按块顺序流式输出，首尾块按需切片 */
function buildChunkStream(ctx, start, end, pre) {
  const startChunk = Math.floor(start / CHUNK);
  let idx = startChunk;
  let skip = start - startChunk * CHUNK;
  let remaining = end - start + 1;
  let cur = null;
  if (pre && pre.idx === startChunk) cur = pre.chunk;
  else if (pre && pre.chunk) { try { pre.chunk.reader.cancel(); } catch {} }

  return new ReadableStream({
    async pull(controller) {
      try {
        while (remaining > 0) {
          if (!cur) {
            cur = await acquireChunk(ctx, idx);
            skip = 0;
          }
          const { done, value } = await cur.reader.read();
          if (done) {
            if (cur.accumulate && cur.putKey && cur.bytes > 0) await putChunk(ctx, cur);
            cur = null;
            idx += 1;
            continue;
          }
          if (cur.accumulate && value) { cur.parts.push(value); cur.bytes += value.byteLength; }
          let v = value;
          if (skip > 0) {
            if (skip >= v.byteLength) { skip -= v.byteLength; continue; }
            v = v.subarray(skip);
            skip = 0;
          }
          if (v.byteLength > remaining) v = v.subarray(0, remaining);
          controller.enqueue(v);
          remaining -= v.byteLength;
          if (remaining <= 0) {
            // 客户端需要的字节已发完：正好读完整块就写缓存，否则丢弃半块
            if (cur.accumulate && cur.putKey && cur.expect && cur.bytes >= cur.expect) await putChunk(ctx, cur);
            try { await cur.reader.cancel(); } catch {}
            cur = null;
            controller.close();
            return;
          }
          return; // 交还背压，等下一次 pull
        }
        controller.close();
      } catch (e) {
        try { cur?.reader?.cancel?.(); } catch {}
        try { controller.error(e); } catch {}
      }
    },
    cancel() {
      try { cur?.reader?.cancel?.(); } catch {}
    },
  }, { highWaterMark: 1 });
}

/* ── 分块缓存主路径：处理 GET + 单段 Range（或无 Range） ──────────── */
async function serveChunked(request, opts) {
  const cache = typeof caches !== "undefined" ? await caches.open(CACHE_NAME) : null;
  const ctx = {
    cache, tag: opts.tag, file: opts.file, path: opts.path, target: opts.target,
    meta: META_MEM.get(opts.path) || null,
    lookups: 0, writes: 0,
  };

  const rng = opts.rng;
  let start = 0, end = null, hasRange = false;
  if (rng) {
    const m = /^bytes=(\d+)-(\d*)$/.exec(rng.trim());
    if (!m) throw new Error("unsupported range");
    start = Number(m[1]);
    end = m[2] === "" ? null : Number(m[2]);
    hasRange = true;
    if (end != null && end < start) {
      return new Response(null, { status: 416, headers: { ...CORS, "Content-Range": "bytes */*" } });
    }
  }

  // 元数据：内存 → Cache API → 回源首块时顺带拿
  if (!ctx.meta && cache && ctx.lookups < MAX_LOOKUPS) {
    ctx.lookups += 1;
    try {
      const mr = await cache.match(new Request(metaKey(opts.tag, opts.file)));
      if (mr) {
        const m = await mr.json();
        if (m && m.total > 0) { ctx.meta = m; META_MEM.set(opts.path, m); }
      }
    } catch {}
  }

  let pre = null;
  const startChunk = Math.floor(start / CHUNK);
  if (!ctx.meta) {
    pre = { idx: startChunk, chunk: await acquireChunk(ctx, startChunk) };
  }

  const total = ctx.meta.total;
  if (start >= total) {
    if (pre) { try { pre.chunk.reader.cancel(); } catch {} }
    return new Response(null, { status: 416, headers: { ...CORS, "Content-Range": `bytes */${total}` } });
  }
  if (end == null || end >= total) end = total - 1;
  // meta 已知时也要先取首块：既降低首字节等待，也把首块命中情况写进响应头便于排查
  if (!pre) pre = { idx: startChunk, chunk: await acquireChunk(ctx, startChunk) };
  const len = end - start + 1;

  const headers = {
    ...CORS,
    "Content-Type": opts.type,
    "Accept-Ranges": "bytes",
    "Cache-Control": "no-store",
    "Content-Length": String(len),
    "X-Chunk-Cache": pre.chunk.fromCache ? "HIT" : "MISS",
    "X-Proxy-Version": "chunk-1",
  };
  if (ctx.meta.etag) headers["ETag"] = ctx.meta.etag;
  if (hasRange) headers["Content-Range"] = `bytes ${start}-${end}/${total}`;

  const body = buildChunkStream(ctx, start, end, pre);
  return new Response(body, { status: hasRange ? 206 : 200, headers });
}

/* ── 直连透传：HEAD / 后缀 Range / 多段 Range / 分块路径异常时兜底 ── */
async function passthrough(request, target, rng, file) {
  const fwd = {};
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
      return new Response(
        `AnimeHub Netlify proxy OK ${new Date().toISOString()} cache=${typeof caches !== "undefined"} chunk=${CHUNK}`,
        {
          status: 200,
          headers: { ...CORS, "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
        },
      );
    }
    if (parts.length < 2) return new Response("Bad path", { status: 400, headers: CORS });

    const tag = parts[0];
    const file = parts.slice(1).join("/");
    if (!/^[\w.-]+$/.test(tag) || !/^[\w.-]+$/.test(file)) {
      return new Response("Bad chars", { status: 400, headers: CORS });
    }

    const path = `${tag}/${file}`;
    const target = `${GH_BASE}/${path}`;
    const ext = (file.split(".").pop() || "").toLowerCase();
    const type = MIME[ext] || "application/octet-stream";
    const rng = request.headers.get("Range");

    // 只对「GET + 单段 Range（或无 Range）」走分块缓存；其余直接透传
    const simpleRange = !rng || /^bytes=\d+-\d*$/.test(rng.trim());
    if (request.method !== "GET" || !simpleRange || typeof caches === "undefined") {
      return passthrough(request, target, rng, file);
    }

    try {
      return await serveChunked(request, { tag, file, path, target, type, rng });
    } catch {
      // 分块路径出错（如上游 416/超时）：退回直连，保证不因缓存逻辑把播放弄挂
      return passthrough(request, target, rng, file);
    }
  } catch (e) {
    return new Response("Proxy error: " + e.message, { status: 500, headers: CORS });
  }
};
