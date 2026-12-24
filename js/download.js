/* ============================================================================
 * 下载功能（纯前端）
 *   · 单集 / 剧场版：选代理源流式拉取，写入用户选择的文件
 *   · 整部 TV：选目录后逐集写入，显示总进度，可取消
 *   · 优先 File System Access API（流式写盘，不吃内存）；不支持时回退 blob 下载
 *   · 监听 ah:episode 事件同步当前集与按钮
 * ==========================================================================*/
(() => {
  const { $, esc, findAnime, allAnimes, Subs } = AH;
  const CNW = 0;

  let anime = null;
  let ep = 1;
  let abortCtl = null;
  let running = false;

  function filenames(a, curEp) {
    const ext = (String(a.release?.file || "video.mp4").match(/\.[a-z0-9]+$/i) || [".mp4"])[0];
    const safe = (s) => String(s).replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim();
    if (a.total <= 1) return { single: `${safe(a.title)}${ext}` };
    const epTitle = a.episodes.find((e) => e.ep === curEp)?.title || "";
    const no = String(curEp).padStart(2, "0");
    return {
      single: `${safe(a.title)} 第${no}集${epTitle && epTitle !== `第 ${curEp} 集` ? " " + safe(epTitle) : ""}${ext}`,
      epName: (n) => {
        const t = a.episodes.find((e) => e.ep === n)?.title || "";
        return `${safe(a.title)} 第${String(n).padStart(2, "0")}集${t && t !== `第 ${n} 集` ? " " + safe(t) : ""}${ext}`;
      },
    };
  }

  /** 候选下载源：只要能用 fetch 跨域拉取的（跳过 github.com 原链，无 CORS） */
  function fetchableSources(a, curEp) {
    const item = a.episodes.find((e) => e.ep === curEp);
    const list = (item?.sources?.length ? item.sources : [item?.url]).filter(Boolean);
    return list.filter((u) => !/^https?:\/\/(www\.)?github\.com\//i.test(u));
  }

  /* ── 字幕下载：把本集自带的 .vtt 一起存到视频旁边 ── */
  function safeName(s) {
    return String(s).replace(/[\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim();
  }
  /** 取某集字幕列表（等字幕清单加载完）；没字幕返回 [] */
  async function subsFor(a, curEp) {
    try {
      await Subs.load();
      return Subs.listFor(a.id, curEp);
    } catch { return []; }
  }
  /** 字幕文件名：单个用「视频名.vtt」，多个带语言后缀 */
  function subNameFor(videoName, sub, multi) {
    const base = videoName.replace(/\.[a-z0-9]+$/i, "");
    return multi ? `${base}.${safeName(sub.label || "sub")}.vtt` : `${base}.vtt`;
  }
  async function fetchSubText(src) {
    const r = await fetch(src, { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return await r.text();
  }
  /** 单集：字幕另存（有保存选择器就弹窗让用户选位置，取消则跳过） */
  async function saveSubsSingle(a, curEp, videoName, signal) {
    const list = await subsFor(a, curEp);
    if (!list.length) return { n: 0 };
    const multi = list.length > 1;
    let n = 0;
    for (const sub of list) {
      if (signal?.aborted) break;
      try {
        const text = await fetchSubText(sub.src);
        const name = subNameFor(videoName, sub, multi);
        if (window.showSaveFilePicker) {
          let h;
          try { h = await window.showSaveFilePicker({ suggestedName: name, types: [{ description: "WebVTT 字幕", accept: { "text/vtt": [".vtt"] } }] }); }
          catch (e) { if (e && e.name === "AbortError") continue; throw e; }
          const w = await h.createWritable();
          await w.write(text);
          await w.close();
        } else {
          const url = URL.createObjectURL(new Blob([text], { type: "text/vtt;charset=utf-8" }));
          const el = document.createElement("a");
          el.href = url; el.download = name;
          document.body.appendChild(el); el.click(); el.remove();
          setTimeout(() => URL.revokeObjectURL(url), 60000);
        }
        n += 1;
      } catch {}
    }
    return { n };
  }
  /** 整部：字幕写进所选目录 */
  async function saveSubsToDir(a, curEp, videoName, dirHandle, signal) {
    const list = await subsFor(a, curEp);
    if (!list.length) return 0;
    const multi = list.length > 1;
    let n = 0;
    for (const sub of list) {
      if (signal?.aborted) break;
      try {
        const text = await fetchSubText(sub.src);
        const fh = await dirHandle.getFileHandle(subNameFor(videoName, sub, multi), { create: true });
        const w = await fh.createWritable();
        await w.write(text);
        await w.close();
        n += 1;
      } catch {}
    }
    return n;
  }

  /* ── 进度面板 ── */
  function panel() {
    let el = $("#dlPanel");
    if (el) return el;
    el = document.createElement("div");
    el.id = "dlPanel";
    el.className = "dl-panel";
    el.hidden = true;
    el.innerHTML = `
      <div class="dl-head"><b id="dlTitle">下载中</b><button type="button" id="dlCancel" class="dl-cancel">取消</button></div>
      <div class="dl-file" id="dlFile"></div>
      <div class="dl-bar"><i id="dlBar"></i></div>
      <div class="dl-meta" id="dlMeta"></div>`;
    document.body.appendChild(el);
    el.querySelector("#dlCancel").onclick = () => {
      if (abortCtl) abortCtl.abort();
    };
    return el;
  }
  function showPanel(title, file, pct, meta) {
    const p = panel();
    p.hidden = false;
    p.querySelector("#dlTitle").textContent = title;
    p.querySelector("#dlFile").textContent = file || "";
    p.querySelector("#dlBar").style.width = `${Math.max(0, Math.min(100, pct || 0))}%`;
    p.querySelector("#dlMeta").textContent = meta || "";
  }
  function hidePanelSoon(ms = 1600) {
    setTimeout(() => { const p = $("#dlPanel"); if (p && !running) p.hidden = true; }, ms);
  }

  const fmtSize = (n) => (n >= 1 << 30 ? (n / (1 << 30)).toFixed(2) + " GB"
    : n >= 1 << 20 ? (n / (1 << 20)).toFixed(1) + " MB"
    : n >= 1 << 10 ? (n / (1 << 10)).toFixed(0) + " KB" : n + " B");

  /** 流式拉一个源写到 writable。makeWritable 每个源都新建一次，保证失败换源可重试 */
  async function fetchToWritable(sources, makeWritable, signal, onBytes) {
    let lastErr = null;
    for (const url of sources) {
      let writable = null;
      try {
        const r = await fetch(url, { signal, cache: "no-store" });
        if (!r.ok) { lastErr = new Error("HTTP " + r.status); continue; }
        const total = Number(r.headers.get("Content-Length")) || 0;
        if (!r.body) throw new Error("no body");
        writable = await makeWritable();
        const reader = r.body.getReader();
        let got = 0;
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          await writable.write(value);
          got += value.byteLength;
          onBytes(got, total);
        }
        await writable.close();
        return { ok: true, bytes: got, url };
      } catch (e) {
        if (signal.aborted) { lastErr = e; break; }
        lastErr = e;
        try { if (writable) await writable.abort(); } catch {}
      }
    }
    throw lastErr || new Error("没有可用的下载源");
  }

  /** 回退：fetch blob 后触发浏览器下载（非 Chromium / 不支持目录选择时）*/
  async function fetchToBlob(sources, name, signal, onBytes) {
    let lastErr = null;
    for (const url of sources) {
      try {
        const r = await fetch(url, { signal, cache: "no-store" });
        if (!r.ok) { lastErr = new Error("HTTP " + r.status); continue; }
        const total = Number(r.headers.get("Content-Length")) || 0;
        const reader = r.body.getReader();
        const chunks = [];
        let got = 0;
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          chunks.push(value);
          got += value.byteLength;
          onBytes(got, total);
        }
        const blob = new Blob(chunks, { type: "video/mp4" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = name;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 60000);
        return { ok: true, bytes: got, url };
      } catch (e) {
        if (signal.aborted) { lastErr = e; break; }
        lastErr = e;
      }
    }
    throw lastErr || new Error("没有可用的下载源");
  }

  async function downloadEpToDir(a, n, dirHandle, name, signal, onBytes) {
    if (dirHandle.getFileHandle) {
      const fh = await dirHandle.getFileHandle(name, { create: true });
      const w = await fh.createWritable();
      return fetchToWritable(fetchableSources(a, n), w, signal, onBytes);
    }
    return null;
  }

  /* ── 下载单集/剧场版 ── */
  async function downloadSingle() {
    if (!anime || running) return;
    const a = anime;
    const n = ep;
    const names = filenames(a, n);
    const name = names.single;
    const sources = fetchableSources(a, n);
    if (!sources.length) { alert("没有可用的下载源"); return; }
    running = true;
    abortCtl = new AbortController();
    const signal = abortCtl.signal;
    let lastAt = performance.now();
    showPanel("下载中", name, 0, "准备中…");
    try {
      if (window.showSaveFilePicker) {
        let handle;
        try {
          handle = await window.showSaveFilePicker({ suggestedName: name });
        } catch (e) {
          if (e && e.name === "AbortError") { running = false; return; }
          throw e;
        }
        const r = await fetchToWritable(sources, () => handle.createWritable(), signal, (got, total) => {
          const now = performance.now();
          const pct = total ? (got / total) * 100 : 0;
          const spd = got / Math.max(0.2, (now - lastAt) / 1000);
          showPanel("下载中", name, pct,
            total ? `${fmtSize(got)} / ${fmtSize(total)} · ${pct.toFixed(1)}% · ${fmtSize(spd)}/s`
                  : `${fmtSize(got)} · ${fmtSize(spd)}/s`);
        });
        showPanel("已完成", name, 100, `${fmtSize(r.bytes)}，已保存到所选位置`);
        // 视频下完后顺手把字幕也存一份（同一目录，用户取消保存则跳过）
        showPanel("下载字幕", name, 100, "正在保存字幕…");
        const sr = await saveSubsSingle(a, n, name, signal);
        showPanel("已完成", name, 100,
          `${fmtSize(r.bytes)}，已保存到所选位置` + (sr.n ? `（含 ${sr.n} 个字幕）` : ""));
      } else {
        const r = await fetchToBlob(sources, name, signal, (got, total) => {
          const pct = total ? (got / total) * 100 : 0;
          showPanel("下载中", name, pct, total ? `${fmtSize(got)} / ${fmtSize(total)}` : fmtSize(got));
        });
        const sr = await saveSubsSingle(a, n, name, signal);
        showPanel("已完成", name, 100, `${fmtSize(r.bytes)}` + (sr.n ? `（含 ${sr.n} 个字幕）` : ""));
      }
    } catch (e) {
      if (signal.aborted) showPanel("已取消", name, 0, "下载已取消");
      else showPanel("下载失败", name, 0, String(e.message || e));
    } finally {
      running = false;
      abortCtl = null;
      hidePanelSoon();
    }
  }

  /* ── 下载整部 TV ── */
  async function downloadAll() {
    if (!anime || running) return;
    const a = anime;
    if (a.total <= 1) return downloadSingle();
    running = true;
    abortCtl = new AbortController();
    const signal = abortCtl.signal;
    const names = filenames(a, 1);
    try {
      if (window.showDirectoryPicker) {
        let dir;
        try {
          dir = await window.showDirectoryPicker({ mode: "readwrite" });
        } catch (e) {
          if (e && e.name === "AbortError") { running = false; return; }
          throw e;
        }
        const CONC = 2;                    // 整部下载并发数
        let cursor = 0, done = 0, failed = 0, totalBytes = 0, subCount = 0;
        const progress = new Map();       // ep → 0..1 当前集进度
        const refresh = () => {
          let sum = 0;
          for (const v of progress.values()) sum += v;
          const pct = ((done + sum) / a.total) * 100;
          showPanel(`下载整部（已完成 ${done}/${a.total}）`, curFile, pct,
            `并发 ${CONC} · 失败 ${failed}` + (curSize ? ` · ${curSize}` : ""));
        };
        let curFile = "", curSize = "";
        const worker = async () => {
          for (;;) {
            if (signal.aborted) return;
            const idx = cursor++;
            if (idx >= a.episodes.length) return;
            const item = a.episodes[idx];
            const name = names.epName(item.ep);
            const sources = fetchableSources(a, item.ep);
            if (!sources.length) { done += 1; refresh(); continue; }
            try {
              const r = await fetchToWritable(sources, async () => {
                const fh = await dir.getFileHandle(name, { create: true });
                return fh.createWritable();
              }, signal, (got, total) => {
                progress.set(item.ep, total ? got / total : 0);
                curFile = name;
                curSize = total ? `${fmtSize(got)} / ${fmtSize(total)}` : fmtSize(got);
                refresh();
              });
              totalBytes += r.bytes;
              // 视频写完顺手把这一集的字幕也写进同一目录
              subCount += await saveSubsToDir(a, item.ep, name, dir, signal);
              progress.set(item.ep, 1);
              done += 1;
              refresh();
            } catch (e) {
              if (signal.aborted) return;
              failed += 1;
              progress.set(item.ep, 1);
              done += 1;
              refresh();
            }
          }
        };
        await Promise.all(Array.from({ length: CONC }, () => worker()));
        if (signal.aborted) showPanel("已取消", "", (done / a.total) * 100, `已下载 ${done} 集`);
        else showPanel("整部下载完成", `共 ${done} 集${failed ? `（失败 ${failed} 集）` : ""}`, 100,
          `合计 ${fmtSize(totalBytes)}` + (subCount ? ` · 含 ${subCount} 个字幕` : ""));
      } else {
        // 不支持目录选择：逐集触发浏览器下载（每次会弹保存/下载提示）
        let done = 0, subCount = 0;
        for (const item of a.episodes) {
          if (signal.aborted) break;
          const name = names.epName(item.ep);
          const sources = fetchableSources(a, item.ep);
          if (!sources.length) continue;
          showPanel(`下载整部（${done + 1}/${a.total}）`, name, (done / a.total) * 100, "下载中…");
          await fetchToBlob(sources, name, signal, (got, total) => {
            const pct = ((done + (total ? got / total : 0)) / a.total) * 100;
            showPanel(`下载整部（${done + 1}/${a.total}）`, name, pct, total ? `${fmtSize(got)} / ${fmtSize(total)}` : fmtSize(got));
          });
          subCount += (await saveSubsSingle(a, item.ep, name, signal)).n;
          done += 1;
        }
        showPanel("整部下载完成", `共 ${done} 集`, 100, subCount ? `含 ${subCount} 个字幕` : "");
      }
    } catch (e) {
      if (signal.aborted) showPanel("已取消", "", 0, "下载已取消");
      else showPanel("下载失败", "", 0, String(e.message || e));
    } finally {
      running = false;
      abortCtl = null;
      hidePanelSoon(2200);
    }
  }

  /* ── 按钮注入与同步 ── */
  function ensureUI() {
    const bar = $(".ep-toolbar");
    if (!bar || $("#btnDownload")) return;
    const b1 = document.createElement("button");
    b1.type = "button";
    b1.className = "btn btn-ghost";
    b1.id = "btnDownload";
    b1.innerHTML = "下载本集";
    b1.onclick = downloadSingle;
    bar.appendChild(b1);
    const b2 = document.createElement("button");
    b2.type = "button";
    b2.className = "btn btn-ghost";
    b2.id = "btnDownloadAll";
    b2.innerHTML = "下载整部";
    b2.onclick = downloadAll;
    bar.appendChild(b2);
  }

  function sync() {
    if (!anime) return;
    ensureUI();
    const b1 = $("#btnDownload"), b2 = $("#btnDownloadAll");
    if (b1) b1.innerHTML = anime.total > 1 ? `下载第 ${ep} 集` : "下载影片";
    if (b2) b2.hidden = anime.total <= 1;
  }

  window.addEventListener("ah:episode", (e) => {
    const d = e.detail || {};
    if (!d.id) return;
    anime = findAnime(d.id);
    ep = d.ep || 1;
    sync();
  });

  // 数据加载是异步的：等 animeReady 之后再兜底初始化（watch.js 可能在 ah:episode 之前已 boot）
  function initFallback() {
    if (anime) return;
    const p = new URLSearchParams(location.search);
    const id = p.get("id");
    if (!id) return;
    anime = findAnime(id);
    ep = Number(p.get("ep")) || 1;
    sync();
  }
  if (window.__ANIMES_READY__) initFallback();
  else window.addEventListener("animeReady", initFallback, { once: true });
  document.addEventListener("DOMContentLoaded", () => {
    // 再兜一次：避免事件已错过
    setTimeout(() => { if (!anime) initFallback(); }, 0);
  });
})();
