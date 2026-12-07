#!/usr/bin/env node
/* ============================================================================
 * 上传 119 集到 GitHub Releases
 * ----------------------------------------------------------------------------
 * 用法：
 *   GITHUB_TOKEN=ghp_xxx node upload.js
 *
 * 环境变量：
 *   GITHUB_TOKEN   必填，repo 权限的 PAT
 *   REPO           owner/repo，默认 yetanshixin/animation
 *   TAG            Release tag，默认 v1
 *   SRC_DIR        源目录
 *   RENAME_DIR     重命名副本存放目录（默认 ./_upload_renamed）
 *   CONCURRENCY    并发上传数，默认 3
 *
 * 特性：
 *   · 自动建 Release（已存在则复用）
 *   · 已上传的同名文件跳过（断点续传）
 *   · 并发上传 + 429/5xx 退避重试
 *   · 生成 upload_progress.json 记录状态
 * ==========================================================================*/
const fs = require("fs");
const path = require("path");
const https = require("https");

const TOKEN = process.env.GITHUB_TOKEN;
const REPO = process.env.REPO || "yetanshixin/animation";
const TAG = process.env.TAG || "v1";
const SRC_DIR = process.env.SRC_DIR || "D:/momei/【480P】超能力魔美【1987】【TV版】";
const RENAME_DIR = process.env.RENAME_DIR || path.resolve("_upload_renamed");
const CONCURRENCY = parseInt(process.env.CONCURRENCY || "3", 10);
const API_HOST = "api.github.com";
const UPLOAD_HOST = "uploads.github.com";

if (!TOKEN) {
  console.error("❌ 缺少 GITHUB_TOKEN 环境变量");
  process.exit(1);
}

/* ── HTTP 请求封装 ─────────────────────────────────────────────────── */
function api(method, urlPath, body, extraHeaders = {}) {
  return new Promise((resolve, reject) => {
    const data = body ? JSON.stringify(body) : null;
    const req = https.request({
      host: API_HOST,
      path: urlPath,
      method,
      headers: {
        "Authorization": `Bearer ${TOKEN}`,
        "User-Agent": "anime-uploader",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        ...(data ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) } : {}),
        ...extraHeaders,
      },
    }, (res) => {
      let raw = "";
      res.on("data", (c) => raw += c);
      res.on("end", () => {
        let parsed = null;
        try { parsed = raw ? JSON.parse(raw) : null; } catch { parsed = raw; }
        resolve({ status: res.statusCode, headers: res.headers, data: parsed });
      });
    });
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

/* ── 流式上传单个 asset ────────────────────────────────────────────── */
function uploadAsset(uploadBase, filePath, fileName) {
  return new Promise((resolve, reject) => {
    const stat = fs.statSync(filePath);
    const url = new URL(uploadBase);
    url.searchParams.set("name", fileName);
    const req = https.request({
      host: url.host,
      path: url.pathname + url.search,
      method: "POST",
      headers: {
        "Authorization": `Bearer ${TOKEN}`,
        "User-Agent": "anime-uploader",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/octet-stream",
        "Content-Length": stat.size,
      },
    }, (res) => {
      let raw = "";
      res.on("data", (c) => raw += c);
      res.on("end", () => {
        let parsed = null;
        try { parsed = raw ? JSON.parse(raw) : null; } catch { parsed = raw; }
        resolve({ status: res.statusCode, data: parsed });
      });
    });
    req.on("error", reject);
    fs.createReadStream(filePath).pipe(req);
  });
}

/* ── 主流程 ─────────────────────────────────────────────────────────── */
(async () => {
  // 1. 读映射
  const map = JSON.parse(fs.readFileSync("_map.json", "utf8"));
  console.log(`📋 ${map.length} 集`);

  // 2. 建/取 Release
  let rel = (await api("GET", `/repos/${REPO}/releases/tags/${TAG}`)).data;
  if (!rel || !rel.id) {
    console.log(`🆕 创建 Release ${TAG} ...`);
    const r = await api("POST", `/repos/${REPO}/releases`, {
      tag_name: TAG,
      name: `超能力魔美 (1987) 480P`,
      body: "纯前端站片源。",
      draft: false,
      prerelease: false,
    });
    if (r.status >= 300) { console.error("创建失败:", r.status, r.data); process.exit(1); }
    rel = r.data;
  } else {
    console.log(`♻️  复用 Release ${TAG} (id=${rel.id})`);
  }

  // 3. 已有 asset 列表（断点续传）
  const existing = new Set((rel.assets || []).map((a) => a.name));
  console.log(`✅ 已存在 ${existing.size} 个 asset`);

  // 4. 准备重命名副本
  fs.mkdirSync(RENAME_DIR, { recursive: true });
  // GitHub 的 upload_url 形如 https://uploads.github.com/repos/.../assets{?name,label}
  const realUploadBase = rel.upload_url.replace(/\{.*\}$/, "");

  const todo = map.filter((m) => !existing.has(m.dst));
  console.log(`📤 待上传 ${todo.length} 集，并发 ${CONCURRENCY}`);

  // 进度状态
  const progress = { done: [], failed: [] };
  let doneCount = existing.size;

  async function doOne(m, idx) {
    const src = path.join(SRC_DIR, m.src);
    const dst = path.join(RENAME_DIR, m.dst);
    // 复制（若副本不存在）
    if (!fs.existsSync(dst)) {
      fs.copyFileSync(src, dst);
    }
    stdio(idx, `[${doneCount}/${map.length}] 上传 ${m.dst} (${(fs.statSync(dst).size / 1048576).toFixed(1)}MB) ...`);

    for (let attempt = 1; attempt <= 4; attempt++) {
      try {
        const res = await uploadAsset(realUploadBase, dst, m.dst);
        if (res.status < 300) {
          doneCount++;
          progress.done.push(m.ep);
          stdio(idx, `[${doneCount}/${map.length}] ✅ ${m.dst}`);
          return;
        }
        if (res.status === 422) {
          // name 已存在 / 校验失败
          stdio(idx, `[${doneCount}/${map.length}] ⚠️  ${m.dst} 422: ${JSON.stringify(res.data).slice(0, 120)}`);
          progress.failed.push(m.ep);
          return;
        }
        // 429/5xx 退避
        const wait = attempt * 15000;
        stdio(idx, `[${doneCount}/${map.length}] ⏳ ${m.dst} HTTP ${res.status}，${wait / 1000}s 后重试`);
        await sleep(wait);
      } catch (e) {
        stdio(idx, `[${doneCount}/${map.length}] ⏳ ${m.dst} ${e.message}，重试 ${attempt}/4`);
        await sleep(attempt * 5000);
      }
    }
    progress.failed.push(m.ep);
    stdio(idx, `[${doneCount}/${map.length}] ❌ ${m.dst} 失败（已重试 4 次）`);
  }

  // 并发池
  let cursor = 0, active = 0;
  await new Promise((resolve) => {
    function pump() {
      if (cursor >= todo.length && active === 0) return resolve();
      while (active < CONCURRENCY && cursor < todo.length) {
        const m = todo[cursor++];
        active++;
        doOne(m, active).finally(() => {
          active--;
          fs.writeFileSync("upload_progress.json", JSON.stringify(progress, null, 1));
          pump();
        });
      }
    }
    pump();
  });

  fs.writeFileSync("upload_progress.json", JSON.stringify(progress, null, 1));
  console.log(`\n🎉 完成：成功 ${progress.done.length}，失败 ${progress.failed.length}`);
  if (progress.failed.length) {
    console.log("失败集号:", progress.failed.join(","));
    process.exit(2);
  }
})().catch((e) => { console.error("💥", e); process.exit(1); });

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
function stdio(slot, msg) { console.log(`[w${slot}] ${msg}`); }
