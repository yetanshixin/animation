/**
 * AnimeHub 视频代理 Worker
 * ----------------------------------------------------------------------------
 * 把 GitHub Releases 的视频转成浏览器可直接播放的流：
 *   · 去掉 Content-Disposition: attachment
 *   · Content-Type 改写为 video/mp4
 *   · 加 CORS 头（Access-Control-Allow-Origin: *）
 *   · 透传 Range / Content-Range（支持拖进度条、边下边播）
 *
 * 只代理固定仓库（REPO），路径格式 /<tag>/<file>，防止被当开放代理滥用。
 *
 * 部署后访问：https://<你的worker>.workers.dev/<tag>/<file>
 * 例：https://<你的worker>.workers.dev/v1/ep001.mp4
 */

const REPO = "yetanshixin/animation";
const RELEASE_BASE = `https://github.com/${REPO}/releases/download`;

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Access-Control-Allow-Headers": "Range, If-Range",
  "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
};

export default {
  async fetch(request) {
    const url = new URL(request.url);

    // 预检
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS });
    }

    // 健康检查
    if (url.pathname === "/" || url.pathname === "/health") {
      return new Response("AnimeHub video proxy OK", {
        status: 200,
        headers: { ...CORS, "Content-Type": "text/plain; charset=utf-8" },
      });
    }

    // 路径：/<tag>/<file>，如 /v1/ep001.mp4
    const parts = url.pathname.replace(/^\/+/, "").split("/");
    if (parts.length < 2) {
      return new Response("Bad path. Use /<tag>/<file>", { status: 400, headers: CORS });
    }
    const tag = parts[0];
    const file = parts.slice(1).join("/");

    // 只允许安全字符，防止路径穿越 / 注入
    if (!/^[\w.-]+$/.test(tag) || !/^[\w.-]+$/.test(file)) {
      return new Response("Bad path chars", { status: 400, headers: CORS });
    }

    // 只允许代理自己的仓库（REPO 已固定，无法改变目标）
    const target = `${RELEASE_BASE}/${tag}/${file}`;

    // 透传请求头
    const fwd = new Headers();
    for (const h of ["Range", "If-Range", "If-None-Match", "If-Modified-Since"]) {
      const v = request.headers.get(h);
      if (v) fwd.set(h, v);
    }
    fwd.set("User-Agent", "AnimeHub-Proxy");

    // GitHub 会 302 到签名 CDN，Worker 默认跟随，拿到最终响应
    let upstream;
    try {
      upstream = await fetch(target, {
        method: request.method === "HEAD" ? "HEAD" : "GET",
        headers: fwd,
        redirect: "follow",
      });
    } catch (e) {
      return new Response("Upstream fetch failed: " + e.message, { status: 502, headers: CORS });
    }

    // 上游错误原样告知
    if (upstream.status >= 400) {
      return new Response(`Upstream ${upstream.status}`, {
        status: upstream.status,
        headers: { ...CORS, "Content-Type": "text/plain; charset=utf-8" },
      });
    }

    // 组装返回头
    const out = new Headers(CORS);
    out.set("Content-Type", "video/mp4");
    out.set("Accept-Ranges", "bytes");
    out.set("Cache-Control", "public, max-age=86400");
    for (const h of ["Content-Length", "Content-Range", "ETag", "Last-Modified"]) {
      const v = upstream.headers.get(h);
      if (v) out.set(h, v);
    }
    // 故意不设置 Content-Disposition，避免浏览器当附件下载

    return new Response(upstream.body, {
      status: upstream.status, // 200 或 206（Range）
      headers: out,
    });
  },
};
