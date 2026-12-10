/* ============================================================================
 * 播放页逻辑
 *   · 载入片源（GitHub Releases 直链）—— 支持 Range，可拖进度条
 *   · 进度记忆 / 断点续播 / 自动下一集 / 倍速 / 全屏 / 键盘快捷键
 *   · 119 集分段选集
 * ==========================================================================*/

(() => {
  const { $, $$, esc, findAnime, allAnimes, Store, Subs, ICON, fmtTime } = AH;

  const video = $("#video");

  const state = {
    anime: null,
    ep: 1,
    dragging: false,
    speeds: [0.5, 0.75, 1, 1.25, 1.5, 2],
    speedIdx: 2,
  };

  /* ── 取参数 ───────────────────────────────────────────────────────── */
  const params = new URLSearchParams(location.search);
  const animeId = params.get("id");

  /* ── 静态图标 ─────────────────────────────────────────────────────── */
  function paintIcons() {
    $("#btnBack").innerHTML     = ICON.arrowL;
    $("#btnTopDetail").innerHTML= ICON.info;
    $("#bPrev").innerHTML       = ICON.prev;
    $("#bNext").innerHTML       = ICON.next;
    $("#bBack10").innerHTML     = ICON.back10;
    $("#bFwd10").innerHTML      = ICON.fwd10;
    $("#bMute").innerHTML       = ICON.vol;
    $("#bSpeed").innerHTML      = `${ICON.speed}<span>1.0x</span>`;
    $("#bFull").innerHTML       = ICON.full;
    $("#ovErrIco").innerHTML    = ICON.warn;
    $("#fbIcon").innerHTML      = ICON.ext;
    $("#linkDetail").querySelector("span").innerHTML = `${ICON.info}<span>作品详情</span>`;
  }

  /* ── 版权年 ───────────────────────────────────────────────────────── */
  function currentUrl() {
    return state.anime?.episodes.find((e) => e.ep === state.ep)?.url || "";
  }

  /* ── 载入某集 ─────────────────────────────────────────────────────── */
  function loadEpisode(ep, { resume = true } = {}) {
    const a = state.anime;
    const item = a.episodes.find((e) => e.ep === ep);
    if (!item) return;

    state.ep = ep;
    const url = item.url;

    // 切集时自动跳到该集所在的季
    const curSeason = Math.floor((ep - 1) / PER_SEASON);
    if (curSeason !== seasonIdx) {
      seasonIdx = curSeason;
      paintSeasonTabs();
    }

    // 顶栏 / 标题
    $("#nowPlaying").textContent = `${a.title} · ${item.title}`;
    document.title = `${a.title} ${item.title} · ${window.SITE_CONFIG?.title || "番剧馆"}`;
    $("#animeTitle").innerHTML = `${esc(a.title)} <span class="ep-no">${esc(item.title)}</span>`;
    $("#animeSub").textContent = [a.titleRomaji, a.year ? `${a.year}${a.season ? " " + a.season : ""}` : "", `共 ${a.total} 集`]
      .filter(Boolean).join(" · ");
    $("#epDesc").textContent = a.summary || "";

    $("#fbUrl").textContent = url;
    $("#fbOpen").href = url;
    $("#ovErrUrl").textContent = url;
    $("#btnOpenRaw").href = url;

    // 选集当前态
    paintEpGrid();

    // 视频（多源）
    hideOverlay();
    showLoading();
    startSources(item.sources && item.sources.length ? item.sources : [url], ep);
    applySubtitle(ep);

    // 断点续播
    const saved = Store.getPos(a.id, ep);
    if (resume && saved && saved.t > 8 && (!saved.d || saved.t < saved.d - 10)) {
      video.addEventListener("loadedmetadata", function once() {
        video.removeEventListener("loadedmetadata", once);
        try { video.currentTime = saved.t; } catch {}
      });
    }

    // 更新 URL（不刷新，便于分享/回退）
    history.replaceState(null, "", `watch.html?id=${encodeURIComponent(a.id)}&ep=${ep}`);
  }

  /* ── 多源自动切换 + 并发竞速 + 手动选源 ──────────────────────────────
   * pages.dev 在国内被解析到洛杉矶机房（0~30 KB/s），GitHub 反代能跑 100~600 KB/s。
   *
   * 开播流程：
   *   1. 并发竞速：同时探测所有源的「首包」速度（Range:0-255KB），
   *      最快返回数据的源直接用它（有记忆源时仍优先试记忆源，但它若在
   *      RACE_TIMEOUT 内没首包，立刻被更快的源取代）。
   *   2. 播放中看「有没有真实下载进度」，只有连续零进度才换源：
   *        片头 START_GRACE=12s，中途/拖动 STALL_LIMIT=25s。
   *   3. 右下角浮标显示当前源与速度，点开可手动换源。
   */
  const SOURCE_KEY = "animehub:goodsource:v1";
  const START_GRACE = 12000;
  const STALL_LIMIT = 25000;
  const RACE_TIMEOUT = 4000;    // 竞速时单源最多等首包多久
  const RACE_BYTES = 262144;    // 竞速探测读多少字节（256KB）
  let srcList = [];
  let srcIdx = 0;
  let srcSwitched = false;
  let phase = "startup";
  let lastProgressAt = Date.now();
  let monitorTimer = null;
  let curLabel = "";            // 当前源短名
  let speedTimer = null;        // 浮标刷新计时器
  let manualPinned = false;     // 用户手动选过源 → 不再因"慢"自动切走

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // 从 URL 里取出能让人看懂的源名
  function sourceName(u) {
    try {
      const h = new URL(u).hostname;
      if (h.includes("anime-proxy-pages")) return "自建代理";
      if (h.includes("gh-proxy.com")) return "gh-proxy";
      if (h.includes("ghproxy.net")) return "ghproxy.net";
      if (h.includes("ghfast.top")) return "ghfast";
      if (h.includes("github.com")) return "原链";
      return h;
    } catch { return "片源"; }
  }

  // 任何"有数据"的信号都调用它，重置卡死计时
  function markProgress() { lastProgressAt = Date.now(); }

  function rememberSource(url) {
    try { localStorage.setItem(SOURCE_KEY, url); } catch {}
  }
  function preferredFirst(list) {
    let pref = "";
    try { pref = localStorage.getItem(SOURCE_KEY) || ""; } catch {}
    if (!pref || !list.includes(pref)) return list.slice();
    return [pref, ...list.filter((u) => u !== pref)];
  }

  /** 探测单个源：读首个 chunk 的到达耗时，返回 {url, ms, kbps} 或 null */
  async function probeSource(url, timeout = RACE_TIMEOUT) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeout);
    const t0 = performance.now();
    try {
      const res = await fetch(url, {
        headers: { Range: `bytes=0-${RACE_BYTES - 1}` },
        signal: ctrl.signal,
        cache: "no-store",
      });
      if (!res.ok && res.status !== 206) return null;
      const reader = res.body.getReader();
      let got = 0;
      while (got < 65536) {
        const { done, value } = await reader.read();
        if (done) break;
        got += value.length;
        if (got >= 65536) break;
      }
      try { reader.cancel(); } catch {}
      const ms = performance.now() - t0;
      if (got <= 0) return null;
      return { url, ms, kbps: got / Math.max(ms, 1) };
    } catch {
      return null;
    } finally {
      clearTimeout(timer);
    }
  }

  /** 竞速：返回排好序的可用源（最快的在前）；全部失败则原样返回 */
  async function raceSources(list) {
    const probes = await Promise.all(list.map((u) => probeSource(u)));
    const ok = probes.filter(Boolean).sort((a, b) => a.kbps - b.kbps);
    if (!ok.length) return { ranked: list.slice(), fastest: list[0] };
    const ranked = ok.map((p) => p.url);
    // 其余没测出的源接在后面兜底
    list.forEach((u) => { if (!ranked.includes(u)) ranked.push(u); });
    return { ranked, fastest: ranked[0], speeds: ok };
  }

  async function startSources(list, ep) {
    const all = preferredFirst(list.filter(Boolean));
    srcList = all;
    srcIdx = 0;
    srcSwitched = false;
    manualPinned = false;       // 换集时重置手动选择
    phase = "startup";
    if (!all.length) {
      showError("没有可用的片源地址。", "片源缺失");
      return;
    }
    // 先播放记忆源/首选源，同时后台竞速；若竞速发现更快的再平滑切换
    attachSource(all[0]);
    if (all.length > 1) autoRace(all);
  }

  async function autoRace(all) {
    let result;
    try { result = await raceSources(all); } catch { return; }
    if (!result.speeds || !result.speeds.length) return;
    const fastest = result.fastest;
    const current = srcList[srcIdx];
    if (fastest === current) {
      // 当前源就是最快的，只更新候选顺序
      srcList = result.ranked;
      srcIdx = 0;
      return;
    }
    // 当前源还没开始出画面，且明显更慢 → 切到最快源
    const curProbe = result.speeds.find((s) => s.url === current);
    const fastProbe = result.speeds.find((s) => s.url === fastest);
    const curSlow = !curProbe || (fastProbe && curProbe.kbps < fastProbe.kbps * 0.5);
    if (video.readyState < 2 && curSlow) {
      srcList = result.ranked;
      srcIdx = 0;
      console.info(`[race] ${sourceName(fastest)} 更快，切换`);
      attachSource(fastest);
    } else {
      srcList = result.ranked;
      srcIdx = Math.max(0, srcList.indexOf(current));
    }
  }

  function startMonitor() {
    clearInterval(monitorTimer);
    monitorTimer = setInterval(() => {
      if (!srcList.length) return;
      // 正在顺畅播放且有足够缓冲 → 视为有进度，不换源
      if (!video.paused && video.readyState >= 3) { lastProgressAt = Date.now(); return; }
      const limit = phase === "startup" ? START_GRACE : STALL_LIMIT;
      if (Date.now() - lastProgressAt >= limit) {
        // 用户手动选过源：除非彻底无数据很久，否则不自动切（尊重选择）
        if (manualPinned && Date.now() - lastProgressAt < STALL_LIMIT * 2) {
          return;
        }
        if (srcIdx + 1 < srcList.length) {
          nextSource("长时间无数据");
        } else {
          lastProgressAt = Date.now(); // 已无备用源，避免重复弹错
        }
      }
    }, 1000);
  }

  function attachSource(url) {
    hideOverlay();
    showLoading();
    curLabel = sourceName(url);
    video.src = url;
    video.load();
    lastProgressAt = Date.now();
    startMonitor();
    // HEAD 拿文件大小（用于把缓冲增长换算成速度），换源时清零重算
    curBytes = 0; emaSpeed = 0;
    fetchContentLength(url);
    startSpeedMeter();
    paintBadge();
  }

  function nextSource(reason) {
    if (srcIdx + 1 >= srcList.length) {
      if (!srcSwitched) {
        showError(
          `所有备用源都没能及时响应（${reason}）。可复制直链到本地播放器，或稍后重试。`,
          "片源加载超时"
        );
      }
      return;
    }
    srcIdx += 1;
    srcSwitched = true;
    const next = srcList[srcIdx];
    console.info(`[source] ${reason}，切换到 ${next}`);
    const t = video.currentTime;
    attachSource(next);
    if (t > 1) {
      video.addEventListener("loadedmetadata", function once() {
        video.removeEventListener("loadedmetadata", once);
        try { video.currentTime = t; } catch {}
      });
    }
  }

  /** 手动切到指定源 */
  function switchToSource(url) {
    const i = srcList.indexOf(url);
    if (i < 0 || i === srcIdx) return;
    srcIdx = i;
    srcSwitched = true;
    manualPinned = true;          // 用户手动选定 → 之后不因"慢"自动切走
    const t = video.currentTime;
    attachSource(url);
    if (t > 1) {
      video.addEventListener("loadedmetadata", function once() {
        video.removeEventListener("loadedmetadata", once);
        try { video.currentTime = t; } catch {}
      });
    }
    hidePicker();
    showOsd(`已切换到 ${sourceName(url)}`, 900);
  }

  /* ── 源浮标 + 选择器 UI ──────────────────────────────────────────── */
  // 浏览器不暴露"已下载字节"，所以用「缓冲增长率(秒/秒) × 码率(字节/秒)」换算实时速度：
  //   码率 = 文件总字节 / 视频总时长（总字节靠一次 HEAD 拿 Content-Length）
  //   速度 = Δ缓冲秒数 / Δt × 码率
  let curBytes = 0;             // 当前视频文件总字节数（HEAD 拿）
  let prevBufTotal = 0;         // 上一拍的缓冲总秒数
  let prevBufAt = 0;            // 上一拍时间戳
  let emaSpeed = 0;             // 平滑后的速度（字节/秒）

  async function fetchContentLength(url) {
    // 先 HEAD；部分反代不支持 HEAD，再用 Range:0-0 兜底
    try {
      const r = await fetch(url, { method: "HEAD", cache: "no-store" });
      const cl = r.headers.get("Content-Length");
      if (cl && +cl > 0) { curBytes = +cl; return; }
    } catch {}
    try {
      const r = await fetch(url, { headers: { Range: "bytes=0-0" }, cache: "no-store" });
      const cr = r.headers.get("Content-Range"); // bytes 0-0/12345678
      if (cr) { const m = cr.match(/\/(\d+)/); if (m) { curBytes = +m[1]; return; } }
      const cl = r.headers.get("Content-Length");
      if (cl && +cl > 1) curBytes = +cl;
    } catch {}
  }

  function bufTotal() {
    // 已缓冲到的最大时间点（近似"已下载秒数"）
    try {
      const b = video.buffered;
      return b.length ? b.end(b.length - 1) : 0;
    } catch { return 0; }
  }
  function bufAhead() {
    // 播放点前方还有多少秒缓冲
    try {
      const b = video.buffered, cur = video.currentTime;
      for (let i = 0; i < b.length; i++) {
        if (cur >= b.start(i) && cur <= b.end(i)) return b.end(i) - cur;
      }
      return Math.max(0, bufTotal() - cur);
    } catch { return 0; }
  }

  function startSpeedMeter() {
    clearInterval(speedTimer);
    prevBufTotal = bufTotal();
    prevBufAt = performance.now();
    speedTimer = setInterval(paintBadge, 1000);
  }

  function paintBadge() {
    const badge = $("#srcBadge");
    if (!badge) return;
    badge.hidden = false;

    // 估算实时下载速度
    const now = performance.now();
    const total = bufTotal();
    const dt = (now - prevBufAt) / 1000;
    let instBytesPerSec = 0;
    if (dt > 0.2) {
      const dBuf = total - prevBufTotal;           // 这拍新增的缓冲秒数
      // 只接受"缓慢前进"的增长；拖动/跳转会让缓冲瞬间跳变（大正数或负数），
      // 这类异常增长不计入速度，避免显示成几十 MB/s 的假速度。
      const plausible = dBuf > 0 && dBuf < dt * 20;  // 20 倍速以上视为跳变
      if (plausible) {
        const bytesPerSec = (curBytes && video.duration) ? curBytes / video.duration : 0;
        instBytesPerSec = (dBuf / dt) * bytesPerSec;
      }
      prevBufTotal = total;
      prevBufAt = now;
    }
    // EMA 平滑，避免数字乱跳
    if (instBytesPerSec > 0) emaSpeed = emaSpeed * 0.6 + instBytesPerSec * 0.4;
    else emaSpeed *= 0.7;

    const speedTxt = emaSpeed > 20 * 1024
      ? `${(emaSpeed / 1024 / 1024).toFixed(2)} MB/s`
      : `${(emaSpeed / 1024).toFixed(0)} KB/s`;

    const ahead = bufAhead();
    // 全片已缓冲完 → 不再显示速度，显示"已缓存"（此时网速已无所谓）
    const duration = video.duration || 0;
    const fullyBuffered = duration > 0 && total >= duration - 1.5;
    const label = fullyBuffered ? "已缓存" : speedTxt;

    const warn = ahead < 2 && !video.paused && !fullyBuffered ? " warn" : "";
    badge.className = "src-badge" + warn;
    badge.innerHTML =
      `<span class="dot"></span>${curLabel}<span class="spd">${label}</span>`;
    badge.title = fullyBuffered ? "全片已缓存 · 点击切换片源" : `缓冲 ${ahead.toFixed(1)}s · 点击切换片源`;
  }

  function paintPicker() {
    const box = $("#srcPicker");
    if (!box) return;
    box.innerHTML = srcList.map((u, i) => {
      const cur = i === srcIdx ? " cur" : "";
      return `<button type="button" class="src-item${cur}" data-i="${i}">
        <span>${sourceName(u)}</span><span class="tag">${cur ? "使用中" : ""}</span>
      </button>`;
    }).join("");
    box.onclick = (e) => {
      const b = e.target.closest(".src-item");
      if (!b) return;
      switchToSource(srcList[Number(b.dataset.i)]);
    };
  }

  function togglePicker() {
    const box = $("#srcPicker");
    if (!box) return;
    if (box.hidden) {
      paintPicker();
      box.hidden = false;
      showControls();
    } else {
      box.hidden = true;
    }
  }
  function hidePicker() { const b = $("#srcPicker"); if (b) b.hidden = true; }


  /* ── 字幕 ─────────────────────────────────────────────────────────── */
  /**
   * 字幕用 <track> 外挂，但渲染关掉原生（mode=hidden），
   * 由 textTracks[i].activeCues（W3C 标准）自己画到 .sub-layer，
   * 这样才能自由控制字号/描边/颜色/透明度/背景/位置。
   */
  const SubStyle = {
    key: "animehub:substyle:v1",
    def: {
      size: 24, color: "#ffffff", stroke: "#000000", strokeW: 2,
      opacity: 1, bgOpacity: 0, y: 8, font: "",
    },
    data: null,
    read() {
      if (this.data) return this.data;
      try {
        this.data = { ...this.def, ...(JSON.parse(localStorage.getItem(this.key)) || {}) };
      } catch { this.data = { ...this.def }; }
      return this.data;
    },
    write(patch) {
      this.data = { ...this.read(), ...patch };
      try { localStorage.setItem(this.key, JSON.stringify(this.data)); } catch {}
      applySubStyle();
    },
    reset() {
      this.data = { ...this.def };
      try { localStorage.removeItem(this.key); } catch {}
      applySubStyle();
    },
  };

  /** 把样式变量写到字幕层 */
  function applySubStyle() {
    const s = SubStyle.read();
    const line = $("#subLine");
    const layer = $("#subLayer");
    if (!line || !layer) return;
    line.style.setProperty("--sub-size", `${s.size}px`);
    line.style.setProperty("--sub-color", s.color);
    line.style.setProperty("--sub-stroke", s.stroke);
    line.style.setProperty("--sub-stroke-w", `${s.strokeW}px`);
    line.style.setProperty("--sub-opacity", String(s.opacity));
    line.style.setProperty("--sub-bg", `rgba(0,0,0,${s.bgOpacity})`);
    line.style.setProperty("--sub-y", `${s.y}%`);
    line.style.bottom = `${s.y}%`;
    if (s.font) line.style.setProperty("--sub-font", s.font);
    else line.style.removeProperty("--sub-font");
    layer.classList.toggle("hide-bg", s.bgOpacity <= 0.01);
  }

  /** 启动自绘字幕循环 */
  let subRaf = 0;
  function startSubRender() {
    cancelAnimationFrame(subRaf);
    const layer = $("#subLayer");
    const line = $("#subLine");
    if (!layer || !line) return;

    const tick = () => {
      let text = "";
      const tracks = video.textTracks;
      for (let i = 0; i < tracks.length; i++) {
        const tt = tracks[i];
        if (tt.mode !== "hidden" && tt.mode !== "showing") continue;
        const cues = tt.activeCues;
        if (cues && cues.length) {
          text = Array.from(cues).map((c) => c.text).join("\n");
          break;
        }
      }
      // 去掉 VTT 里的 <i>/<b> 标签，保留纯文本（自绘层不做富文本）
      text = text.replace(/<[^>]+>/g, "").trim();
      if (text) {
        if (line.textContent !== text) line.textContent = text;
        layer.hidden = false;
      } else {
        layer.hidden = true;
      }
      subRaf = requestAnimationFrame(tick);
    };
    tick();
  }

  function applySubtitle(ep) {
    video.querySelectorAll("track").forEach((t) => t.remove());

    const item = state.anime.episodes.find((e) => e.ep === ep);
    let list = Subs.listFor(state.anime.id, ep);
    if (item && item.sub) list = [{ src: item.sub, label: "中文", lang: "zh" }];
    state.subList = list;
    state.subOn = list.length > 0;

    list.forEach((s, i) => {
      const track = document.createElement("track");
      track.kind = "subtitles";
      track.label = s.label;
      track.srclang = s.lang;
      track.src = s.src;
      video.appendChild(track);
    });

    const layer = $("#subLayer");
    if (!list.length) {
      if (layer) layer.hidden = true;
      paintSubPicker(list);
      return;
    }

    // 关键：hidden 模式下浏览器不画字幕，但 activeCues 照常更新 → 我们自绘
    const turnOn = () => {
      const tracks = video.textTracks;
      for (let i = 0; i < tracks.length; i++) {
        tracks[i].mode = state.subOn ? "hidden" : "disabled";
      }
      startSubRender();
    };
    video.addEventListener("loadedmetadata", turnOn, { once: true });
    video.querySelectorAll("track").forEach((t) => t.addEventListener("load", turnOn));
    setTimeout(turnOn, 300);
    setTimeout(turnOn, 1200);

    paintSubPicker(list);
  }

  /* ── 字幕语言选择器 ───────────────────────────────────────────────── */
  function paintSubPicker(list) {
    const box = $("#subPick");
    if (!box) return;
    box.innerHTML = "";
    if (!list.length) { box.hidden = true; return; }
    box.hidden = false;

    const multi = list.length > 1;
    box.innerHTML = `<button class="sub-btn" type="button" id="subToggle" title="字幕开关">
        ${ICON.sub}<span>${esc(list[0].label)}</span></button>
      <button class="sub-btn sub-gear" type="button" id="subGear" title="字幕设置">${ICON.gear}</button>`;

    $("#subToggle").onclick = (e) => {
      e.stopPropagation();
      state.subOn = !state.subOn;
      video.textTracks[0] && (video.textTracks[0].mode = state.subOn ? "hidden" : "disabled");
      $("#subToggle").classList.toggle("off", !state.subOn);
      if (!state.subOn) $("#subLayer").hidden = true;
    };

    $("#subGear").onclick = (e) => { e.stopPropagation(); toggleSubPanel(); };
  }

  /* ── 字幕设置面板 ─────────────────────────────────────────────────── */
  function toggleSubPanel(force) {
    const p = $("#subPanel");
    if (!p) return;
    const show = force ?? p.hidden;
    p.hidden = !show;
    if (show) { paintSubPanel(); positionSubPanel(); }
  }

  /** 面板紧贴控制栏上方（全屏/非全屏都按实际位置算） */
  function positionSubPanel() {
    const p = $("#subPanel");
    const box = document.querySelector(".video-box");
    const bar = document.querySelector(".ctrlbar");
    if (!p || !box || !bar) return;
    const boxRect = box.getBoundingClientRect();
    const barRect = bar.getBoundingClientRect();
    // 控制栏顶部相对 video-box 底部的高度，再加 8px 间距
    const gap = Math.max(8, Math.round(boxRect.bottom - barRect.top + 8));
    p.style.bottom = `${gap}px`;
  }

  function paintSubPanel() {
    const p = $("#subPanel");
    const s = SubStyle.read();
    p.innerHTML = `
      <div class="sub-panel-head">
        <b>字幕设置</b>
        <button class="sub-reset" type="button" id="subReset">恢复默认</button>
      </div>
      <div class="sub-row"><label>字号</label>
        <input type="range" id="stSize" min="12" max="60" step="1" value="${s.size}">
        <span class="val" id="vSize">${s.size}</span></div>
      <div class="sub-row"><label>不透明度</label>
        <input type="range" id="stOp" min="20" max="100" step="1" value="${Math.round(s.opacity*100)}">
        <span class="val" id="vOp">${Math.round(s.opacity*100)}%</span></div>
      <div class="sub-row"><label>描边粗细</label>
        <input type="range" id="stSW" min="0" max="6" step="1" value="${s.strokeW}">
        <span class="val" id="vSW">${s.strokeW}</span></div>
      <div class="sub-row"><label>背景深度</label>
        <input type="range" id="stBg" min="0" max="100" step="1" value="${Math.round(s.bgOpacity*100)}">
        <span class="val" id="vBg">${Math.round(s.bgOpacity*100)}%</span></div>
      <div class="sub-row"><label>垂直位置</label>
        <input type="range" id="stY" min="2" max="70" step="1" value="${s.y}">
        <span class="val" id="vY">${s.y}%</span></div>
      <div class="sub-row"><label>文字颜色</label>
        <input type="color" id="stColor" value="${s.color}">
        <label style="flex:0 0 auto">描边颜色</label>
        <input type="color" id="stStroke" value="${s.stroke}"></div>
      <p class="sub-tip">提示：字幕条可以直接拖动调整位置</p>`;

    const bind = (id, vid, fn, fmt) => {
      const el = $("#" + id);
      if (!el) return;
      // 初始化填充比例
      const setFill = () => {
        const min = Number(el.min) || 0, max = Number(el.max) || 100;
        const pct = ((Number(el.value) - min) / (max - min)) * 100;
        el.style.setProperty("--fill-pct", pct + "%");
      };
      setFill();
      el.addEventListener("input", () => {
        const v = Number(el.value);
        fn(v);
        setFill();
        const out = $("#" + vid);
        if (out) out.textContent = fmt ? fmt(v) : v;
      });
    };
    bind("stSize", "vSize", (v) => SubStyle.write({ size: v }));
    bind("stOp", "vOp", (v) => SubStyle.write({ opacity: v / 100 }), (v) => v + "%");
    bind("stSW", "vSW", (v) => SubStyle.write({ strokeW: v }));
    bind("stBg", "vBg", (v) => SubStyle.write({ bgOpacity: v / 100 }), (v) => v + "%");
    bind("stY", "vY", (v) => SubStyle.write({ y: v }), (v) => v + "%");

    $("#stColor").addEventListener("input", (e) => SubStyle.write({ color: e.target.value }));
    $("#stStroke").addEventListener("input", (e) => SubStyle.write({ stroke: e.target.value }));
    $("#subReset").onclick = () => { SubStyle.reset(); paintSubPanel(); };
  }

  /* ── 字幕条拖拽 ───────────────────────────────────────────────────── */
  function bindSubDrag() {
    const line = $("#subLine");
    const box = $(".video-box");
    if (!line || !box) return;

    let dragging = false, startY = 0, startBottom = 0;

    const down = (e) => {
      if (line.textContent.trim() === "") return;   // 没字幕不拖
      dragging = true;
      line.classList.add("dragging");
      const h = box.getBoundingClientRect().height || 1;
      startY = e.clientY;
      startBottom = parseFloat(line.style.bottom) || SubStyle.read().y;
      line.setPointerCapture?.(e.pointerId);
      e.preventDefault();
      e.stopPropagation();
    };
    const move = (e) => {
      if (!dragging) return;
      const h = box.getBoundingClientRect().height || 1;
      const dyPct = ((startY - e.clientY) / h) * 100;   // 上移为正
      let y = startBottom + dyPct;
      y = Math.max(2, Math.min(70, y));
      line.style.bottom = `${y}%`;
      line.style.setProperty("--sub-y", `${y}%`);
      e.preventDefault();
      e.stopPropagation();
    };
    const up = (e) => {
      if (!dragging) return;
      dragging = false;
      line.classList.remove("dragging");
      const y = Math.round(parseFloat(line.style.bottom) || SubStyle.read().y);
      SubStyle.write({ y });
      paintSubPanel();
      e.stopPropagation();
    };

    line.addEventListener("pointerdown", down);
    line.addEventListener("pointermove", move);
    line.addEventListener("pointerup", up);
    line.addEventListener("pointercancel", up);
    // 拖拽时不要触发播放器点击暂停
    line.addEventListener("click", (e) => e.stopPropagation());
  }

  /* ── 覆盖层 ───────────────────────────────────────────────────────── */
  const showOverlay = (id) => $(id).classList.add("show");
  const hideOverlay = () => $$(".overlay").forEach((o) => o.classList.remove("show"));
  const showLoading = () => showOverlay("#ovLoading");

  function showError(msg, title) {
    hideOverlay();
    $("#ovErrTitle").textContent = title || "片源加载失败";
    if (msg) $("#ovErrMsg").textContent = msg;
    showOverlay("#ovError");
  }

  /* ── 选集网格（119 集分季：每 24 集一"季"）───────────────────────── */
  const PER_SEASON = 24;
  let seasonIdx = 0;

  function seasonCount() { return Math.ceil(state.anime.total / PER_SEASON); }

  function paintSeasonTabs() {
    const n = seasonCount();
    const box = $("#seasonTabs");
    if (n <= 1) { box.innerHTML = ""; return; }
    box.innerHTML = Array.from({ length: n }, (_, i) => {
      const from = i * PER_SEASON + 1;
      const to = Math.min((i + 1) * PER_SEASON, state.anime.total);
      return `<button class="season-tab" type="button" data-i="${i}" aria-selected="${i === seasonIdx}">${from}-${to}</button>`;
    }).join("");
    box.onclick = (e) => {
      const t = e.target.closest(".season-tab");
      if (!t) return;
      seasonIdx = Number(t.dataset.i);
      $$("#seasonTabs .season-tab").forEach((x) => x.setAttribute("aria-selected", String(x === t)));
      paintEpGrid();
    };
  }

  function paintEpGrid() {
    const a = state.anime;
    const from = seasonIdx * PER_SEASON + 1;
    const to = Math.min(from + PER_SEASON - 1, a.total);
    const box = $("#epsGrid");

    box.innerHTML = Array.from({ length: to - from + 1 }, (_, i) => {
      const ep = from + i;
      const done = Store.isDone(a.id, ep);
      const cur = ep === state.ep;
      const title = a.episodes.find((e) => e.ep === ep)?.title || `第 ${ep} 集`;
      return `<button class="ep-cell ${cur ? "is-current" : ""} ${done ? "is-watched" : ""}"
                type="button" data-ep="${ep}" title="${esc(title)}">
                ${ep}
                ${done ? `<span class="tick">${ICON.play}</span>` : ""}
              </button>`;
    }).join("");

    box.onclick = (e) => {
      const c = e.target.closest(".ep-cell");
      if (!c) return;
      loadEpisode(Number(c.dataset.ep));
      video.play().catch(() => {});
    };
    box.querySelector(".ep-cell.is-current")?.scrollIntoView({ block: "nearest" });
  }

  /* ── 进度条 / 时间 ────────────────────────────────────────────────── */
  function updateProgress() {
    const d = video.duration || 0;
    const t = video.currentTime || 0;
    $("#tCur").textContent = `${fmtTime(t)} / ${fmtTime(d)}`;

    if (!state.dragging && d) {
      const pct = (t / d) * 100;
      $("#seek").value = String(Math.round(pct * 10));
      $("#seekFill").style.width = pct + "%";
    }
    // 缓冲
    try {
      if (video.buffered.length && d) {
        const end = video.buffered.end(video.buffered.length - 1);
        $("#seekBuf").style.width = ((end / d) * 100) + "%";
      }
    } catch {}
  }

  function bindSeek() {
    const seek = $("#seek");
    const apply = () => {
      const d = video.duration;
      if (!d) return;
      const ratio = Number(seek.value) / 1000;
      $("#seekFill").style.width = (ratio * 100) + "%";
      $("#tCur").textContent = `${fmtTime(ratio * d)} / ${fmtTime(d)}`;
    };
    seek.addEventListener("pointerdown", () => { state.dragging = true; });
    seek.addEventListener("input", apply);
    const commit = () => {
      state.dragging = false;
      const d = video.duration;
      if (d) video.currentTime = (Number(seek.value) / 1000) * d;
    };
    seek.addEventListener("change", commit);
  }

  /* ── 播放控制 ─────────────────────────────────────────────────────── */
  function togglePlay() {
    if (video.paused) video.play().catch(() => showError());
    else video.pause();
  }

  function seekBy(sec) {
    if (!video.duration) return;
    video.currentTime = Math.max(0, Math.min(video.duration, video.currentTime + sec));
  }

  /** 设音量并同步图标 + OSD 提示 */
  function setVolume(v) {
    video.volume = Math.max(0, Math.min(1, v));
    if (video.volume > 0 && video.muted) video.muted = false;
    syncMuteIcon();
    updateVolPop();
    const pct = Math.round(video.volume * 100);
    const ico = video.volume === 0 ? ICON.mute : ICON.vol;
    showOsd(`${ico}<span>音量 ${pct}%</span>`);
  }

  function setPlayIcon() {
    const playing = !video.paused && !video.ended;
    $("#bPlay").innerHTML = playing
      ? '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6.5" y="5" width="4" height="14" rx="1.3"/><rect x="13.5" y="5" width="4" height="14" rx="1.3"/></svg>'
      : ICON.play;
  }

  /* ── 上一集 / 下一集 ──────────────────────────────────────────────── */
  function gotoEp(dir) {
    const target = state.ep + dir;
    if (target < 1 || target > state.anime.total) return false;
    loadEpisode(target);
    video.play().catch(() => {});
    return true;
  }

  /* ── 全屏 ─────────────────────────────────────────────────────────── */
  /** 是否移动端（触屏 + 移动 UA），用于锁定横屏 */
  function isMobile() {
    return navigator.maxTouchPoints > 0 &&
      /Mobi|Android|iPhone|iPad|iPod|HarmonyOS/i.test(navigator.userAgent);
  }

  /** 进入全屏后锁定横屏（须在全屏 + 用户手势内调用；不支持则静默失败） */
  function lockLandscape() {
    try {
      const o = screen.orientation;
      if (o && typeof o.lock === "function") {
        const r = o.lock("landscape");
        if (r && typeof r.catch === "function") r.catch(() => {});
      }
    } catch {}
  }

  /** 退出全屏时解锁方向 */
  function unlockOrientation() {
    try {
      const o = screen.orientation;
      if (o && typeof o.unlock === "function") o.unlock();
    } catch {}
  }

  /** 移动端全屏强制横屏：仅在触屏且高度大于宽度（竖屏）时旋转容器。
   *  用 100vh/100vw，旋转后恰好铺满横屏画面；桌面端或横屏时不触发。 */
  function applyFsOrient(fs) {
    const shell = document.querySelector(".player-shell");
    if (!shell) return;
    const portrait = window.innerHeight > window.innerWidth;
    shell.classList.toggle("fs-rotate", !!fs && isMobile() && portrait);
  }

  function toggleFull() {
    const shell = document.querySelector(".player-shell");
    if (!isFullscreen()) {
      // 优先对整个播放器全屏（可锁横屏）；iOS Safari 不支持 div 全屏，退回原生视频全屏
      if (shell.requestFullscreen || shell.webkitRequestFullscreen) {
        const p = (shell.requestFullscreen || shell.webkitRequestFullscreen).call(shell);
        if (p && typeof p.then === "function") p.catch(() => {});
        // 点击手势内锁定横屏：满足浏览器对用户激活的要求
        if (isMobile()) lockLandscape();
      } else if (video.webkitEnterFullscreen) {
        video.webkitEnterFullscreen();   // iOS 原生播放器自带横屏
      }
    } else {
      (document.exitFullscreen || document.webkitExitFullscreen || (() => {})).call(document);
      unlockOrientation();
    }
  }

  /** 全屏按钮图标随状态切换 */
  function syncFullIcon() {
    const btn = $("#bFull");
    if (!btn) return;
    const fs = isFullscreen();
    btn.innerHTML = fs ? ICON.exitFull : ICON.full;
    btn.title = fs ? "退出全屏" : "全屏";
    btn.setAttribute("aria-label", fs ? "退出全屏" : "全屏");
  }

  /* ── 全屏控件自动隐藏 ─────────────────────────────────────────────── */
  let hideTimer = 0;
  const HIDE_DELAY = 2600;

  function isFullscreen() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement);
  }

  function showControls() {
    const shell = document.querySelector(".player-shell");
    if (!shell) return;
    const wasHidden = shell.classList.contains("controls-hidden");
    shell.classList.remove("controls-hidden");
    // 从隐藏态恢复时，抑制 500ms 内的悬停弹窗（避免鼠标恰好停在按钮上自动弹出）
    if (wasHidden) hoverSuppressUntil = Date.now() + 500;
    clearTimeout(hideTimer);
    if (!isFullscreen()) return;
    // 播放或暂停都计时隐藏；鼠标一动就重新显示，便于暂停后截图
    hideTimer = setTimeout(() => {
      if (isFullscreen() && !subPanelOpen()) {
        shell.classList.add("controls-hidden");
        // 与字幕面板同款做法：直接 hidden，不靠 opacity
        forceHidePops();
      }
    }, HIDE_DELAY);
  }

  /** 隐藏时把所有浮层真正关掉（和 subPanel 的 hidden 一致） */
  function forceHidePops() {
    const sp = $("#speedPop"); if (sp) sp.hidden = true;
    const vp = $("#volPop");   if (vp) vp.hidden = true;
    const osd = $("#osd");     if (osd) { osd.hidden = true; osd.classList.remove("show"); }
    clearTimeout(volTimer);
    clearTimeout(osdTimer);
  }

  /** 字幕设置面板开着时不隐藏控件 */
  function subPanelOpen() {
    const p = $("#subPanel");
    return p && !p.hidden;
  }

  function bindFullscreenAutoHide() {
    const shell = document.querySelector(".player-shell");
    if (!shell) return;

    // 鼠标/触摸移动 → 显示
    const wake = () => showControls();
    shell.addEventListener("mousemove", wake, { passive: true });
    shell.addEventListener("touchstart", wake, { passive: true });
    shell.addEventListener("pointerdown", wake, { passive: true });
    shell.addEventListener("keydown", wake);

    // 进入/退出全屏
    const onFsChange = () => {
      shell.classList.remove("controls-hidden");
      clearTimeout(hideTimer);
      syncFullIcon();
      applyFsOrient(isFullscreen());
      if (isFullscreen() && isMobile()) {
        lockLandscape();   // 兜底：部分浏览器全屏事件后才允许锁横屏
        showControls();
      } else if (!isFullscreen()) {
        unlockOrientation();
      }
      const p = $("#subPanel");
      if (p && !p.hidden) positionSubPanel();
    };
    document.addEventListener("fullscreenchange", onFsChange);
    document.addEventListener("webkitfullscreenchange", onFsChange);

    // 全屏中用户物理转向 → 重新判断是否需要旋转
    const reorient = () => { if (isFullscreen()) applyFsOrient(true); };
    window.addEventListener("resize", reorient);
    window.addEventListener("orientationchange", reorient);

    // 播放/暂停都重新计时（暂停后同样会在鼠标静止后隐藏）
    video.addEventListener("play", () => showControls());
    video.addEventListener("pause", () => showControls());
    // 播放结束也显示
    video.addEventListener("ended", () => showControls());
  }

  /* ── 音量悬浮窗 ───────────────────────────────────────────────────── */
  let volTimer = 0;
  let hoverSuppressUntil = 0;      // 控件条刚恢复时短暂抑制悬停弹窗

  function syncMuteIcon() {
    const off = video.muted || video.volume === 0;
    $("#bMute").innerHTML = off ? ICON.mute : ICON.vol;
    $("#bMute").setAttribute("aria-pressed", String(off));
  }

  function updateVolPop() {
    const r = $("#volRange");
    if (!r) return;
    const v = Math.round((video.muted ? 0 : video.volume) * 100);
    r.value = String(v);
    r.style.setProperty("--vol-pct", v + "%");
    $("#volVal").textContent = String(v);
  }

  function openVolPop() {
    const pop = $("#volPop");
    if (!pop) return;
    updateVolPop();
    pop.hidden = false;
  }

  function closeVolPop(delay = 0) {
    clearTimeout(volTimer);
    if (delay <= 0) { const p = $("#volPop"); if (p) p.hidden = true; return; }
    volTimer = setTimeout(() => { const p = $("#volPop"); if (p) p.hidden = true; }, delay);
  }

  function bindVolPop() {
    const wrap = $("#volWrap");
    const pop = $("#volPop");
    const range = $("#volRange");
    if (!wrap || !pop) return;

    // 悬停显示，移出后延迟关闭（留出移动到弹窗的时间）
    wrap.addEventListener("mouseenter", () => {
      if (Date.now() < hoverSuppressUntil) return;   // 控件条刚恢复，忽略这次悬停
      openVolPop();
    });
    wrap.addEventListener("mouseleave", () => closeVolPop(320));
    pop.addEventListener("mouseenter", () => clearTimeout(volTimer));
    pop.addEventListener("mouseleave", () => closeVolPop(220));

    // 触摸设备：点击图标切换弹窗
    $("#bMute").addEventListener("touchstart", (e) => {
      e.preventDefault();
      pop.hidden ? openVolPop() : closeVolPop();
    }, { passive: false });

    range.addEventListener("input", () => {
      const v = Number(range.value) / 100;
      video.volume = v;
      if (v > 0 && video.muted) video.muted = false;
      range.style.setProperty("--vol-pct", range.value + "%");
      $("#volVal").textContent = range.value;
      syncMuteIcon();
    });

    video.addEventListener("volumechange", () => {
      syncMuteIcon();
      if (!pop.hidden) updateVolPop();
    });
  }

  /* ── 鼠标滚轮调音量（每次 5%）───────────────────────────────────── */
  function bindWheelVolume() {
    const box = $(".video-box");
    if (!box) return;
    let wheelAcc = 0;
    box.addEventListener("wheel", (e) => {
      // 弹窗打开时不拦截，交给滑块
      if (e.target.closest(".vol-pop")) return;
      e.preventDefault();
      // 方向：向上滚增大（deltaY < 0）
      const dir = e.deltaY < 0 ? 1 : -1;
      const cur = video.muted ? 0 : video.volume;
      const next = Math.max(0, Math.min(1, cur + dir * 0.05));
      setVolume(next);
      openVolPop();
      clearTimeout(volTimer);
      volTimer = setTimeout(() => { const p = $("#volPop"); if (p) p.hidden = true; }, 1200);
    }, { passive: false });
  }

  /* ── 倍速选择窗 ───────────────────────────────────────────────────── */
  function toggleSpeedPop(force) {
    const pop = $("#speedPop");
    if (!pop) return;
    const show = force ?? pop.hidden;
    if (show) paintSpeedPop();
    pop.hidden = !show;
  }

  function paintSpeedPop() {
    const pop = $("#speedPop");
    const cur = video.playbackRate;
    pop.innerHTML = state.speeds.map((s) => {
      const label = s === 1 ? "1.0x（正常）" : `${s}x`;
      return `<button type="button" data-s="${s}" class="${Math.abs(s - cur) < 0.01 ? "on" : ""}">${label}</button>`;
    }).join("");
    pop.onclick = (e) => {
      const btn = e.target.closest("button[data-s]");
      if (!btn) return;
      const s = Number(btn.dataset.s);
      video.playbackRate = s;
      state.speedIdx = state.speeds.indexOf(s);
      $("#bSpeed").querySelector("span").textContent = s === 1 ? "1.0x" : `${s}x`;
      pop.hidden = true;
      showOsd(`${ICON.speed}<span>${s === 1 ? "正常速度" : s + " 倍速"}</span>`);
      showControls();
    };
  }

  function bindSpeedPop() {
    // 点别处关闭
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#speedWrap")) toggleSpeedPop(false);
      if (!e.target.closest("#volWrap")) closeVolPop();
    });
  }

  /* ── 操作提示 OSD ─────────────────────────────────────────────────── */
  let osdTimer = 0;
  function showOsd(html, ms = 900) {
    const osd = $("#osd");
    if (!osd) return;
    // 显示提示时顺便唤醒控件条并重置隐藏计时
    showControls();
    osd.innerHTML = html;
    osd.hidden = false;
    osd.classList.remove("show");
    void osd.offsetWidth;            // 重置动画
    osd.classList.add("show");
    clearTimeout(osdTimer);
    osdTimer = setTimeout(() => { osd.hidden = true; osd.classList.remove("show"); }, ms);
  }

  /* ── 事件绑定 ─────────────────────────────────────────────────────── */
  function bind() {
    $("#bPlay").onclick = togglePlay;
    $("#bPrev").onclick = () => gotoEp(-1);
    $("#bNext").onclick = () => gotoEp(+1);
    $("#bBack10").onclick = () => seekBy(-10);
    $("#bFwd10").onclick = () => seekBy(+10);
    $("#bFull").onclick = toggleFull;
    $("#btnRetry").onclick = () => {
      hideOverlay();
      try { localStorage.removeItem(SOURCE_KEY); } catch {}
      loadEpisode(state.ep);
      video.play().catch(() => {});
    };
    $("#btnCopy").onclick = () => copy(currentUrl());
    $("#fbCopy").onclick   = () => copy(currentUrl());

    $("#bMute").onclick = () => {
      video.muted = !video.muted;
      syncMuteIcon();
      updateVolPop();
    };

    bindVolPop();
    bindWheelVolume();
    bindSpeedPop();
    $("#bSpeed").onclick = (e) => { e.stopPropagation(); toggleSpeedPop(); };

    // 源浮标：点击打开/关闭选源面板
    const badge = $("#srcBadge");
    if (badge) {
      badge.onclick = (e) => { e.stopPropagation(); togglePicker(); };
    }
    // 点空白处收起选源面板
    document.addEventListener("click", (e) => {
      const pk = $("#srcPicker");
      if (!pk || pk.hidden) return;
      if (!pk.contains(e.target) && !badge?.contains(e.target)) hidePicker();
    });

    // 视频事件
    video.addEventListener("play",  () => { hideOverlay(); setPlayIcon(); });
    video.addEventListener("pause", () => {
      setPlayIcon();
      if (video.duration) Store.setPos(state.anime.id, state.ep, video.currentTime, video.duration);
    });
    video.addEventListener("timeupdate", updateProgress);
    video.addEventListener("progress", () => { markProgress(); updateProgress(); });
    video.addEventListener("loadedmetadata", () => {
      hideOverlay(); markProgress(); updateProgress();
      // 记住时长
      Store.setPos(state.anime.id, state.ep, video.currentTime, video.duration);
    });
    video.addEventListener("loadeddata", markProgress);
    video.addEventListener("waiting", showLoading);
    video.addEventListener("playing", () => {
      hideOverlay();
      phase = "playing";        // 播放成功过 → 之后用较长的中途阈值
      markProgress();
      // 这个源能正常播，记住它
      if (video.currentSrc) rememberSource(video.currentSrc);
    });
    video.addEventListener("canplay", () => { hideOverlay(); markProgress(); });
    video.addEventListener("seeked", markProgress);
    video.addEventListener("seeking", markProgress);

    video.addEventListener("ended", () => {
      Store.markDone(state.anime.id, state.ep);
      paintEpGrid();
      if (!gotoEp(+1)) { hideOverlay(); }
    });

    // 加载失败：先换源，源用尽才报错
    video.addEventListener("error", () => {
      if (srcIdx + 1 < srcList.length) {
        nextSource("该源不可用");
        return;
      }
      const e = video.error;
      const map = {
        1: "加载被中止。",
        2: "网络错误，无法读取片源。",
        3: "解码失败，文件可能损坏。",
        4: "浏览器不支持该片源格式（Releases 返回 octet-stream，Safari 常见此问题）。",
      };
      showError(map[e?.code] || "未知错误。", "片源加载失败");
    });

    // 每 5 秒存一次进度
    setInterval(() => {
      if (!video.paused && video.duration && !video.ended) {
        Store.setPos(state.anime.id, state.ep, video.currentTime, video.duration);
      }
    }, 5000);
    // 离开页面时存一次
    window.addEventListener("pagehide", () => {
      if (video.duration) Store.setPos(state.anime.id, state.ep, video.currentTime, video.duration);
      clearInterval(monitorTimer);
    });

    // 快捷键
    document.addEventListener("keydown", (e) => {
      if (["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
      // 长按 → 方向键连发，用 repeat 抑制单次快进，交给长按逻辑
      switch (e.key) {
        case " ": case "k": e.preventDefault(); if (!e.repeat) togglePlay(); break;
        case "ArrowLeft":
          e.preventDefault();
          if (!e.repeat) { state.holdL = true; seekBy(-10); showOsd(`${ICON.back10}<span>快退 10 秒</span>`); }
          break;
        case "ArrowRight":
          e.preventDefault();
          if (!e.repeat) {
            state.holdR = true;
            state.prevRate = video.playbackRate;
            video.playbackRate = 3;        // 长按右箭头 3 倍速
            seekBy(+10);
            showOsd(`${ICON.fwd10}<span>快进 10 秒</span>`, 600);
          }
          break;
        case "ArrowUp":
          e.preventDefault();
          if (!e.repeat) setVolume(video.volume + 0.1);
          break;
        case "ArrowDown":
          e.preventDefault();
          if (!e.repeat) setVolume(video.volume - 0.1);
          break;
        case "f": case "F": if (!e.repeat) toggleFull(); break;
        case "m": case "M": if (!e.repeat) $("#bMute").click(); break;
        case "n": case "N": if (!e.repeat) gotoEp(+1); break;
        case "?": if (!e.repeat) $("#kbdHint").classList.toggle("show"); break;
      }
    });

    // 松开方向键 → 恢复原速
    document.addEventListener("keyup", (e) => {
      if (e.key === "ArrowRight" && state.holdR) {
        state.holdR = false;
        video.playbackRate = state.prevRate ?? 1;
      }
      if (e.key === "ArrowLeft") state.holdL = false;
    });
    // 失焦时也恢复，避免卡在 3 倍速
    window.addEventListener("blur", () => {
      if (state.holdR) {
        state.holdR = false;
        video.playbackRate = state.prevRate ?? 1;
      }
    });
    // 首次提示快捷键（仅键盘设备）
    if (matchMedia("(pointer: fine)").matches) {
      setTimeout(() => $("#kbdHint").classList.add("show"), 1500);
      setTimeout(() => $("#kbdHint").classList.remove("show"), 7000);
    }

    // 视频区点击 = 播放/暂停（仅在控件隐藏时）
    $(".video-box").addEventListener("click", (e) => {
      if (e.target.closest(".overlay")) return;
      if (e.target.closest(".sub-panel")) return;      // 面板内点击不暂停
      if (e.target.closest(".sub-line")) return;       // 字幕条点击不暂停
      toggleSubPanel(false);                            // 点别处收起面板
      togglePlay();
    });
  }

  /* ── 复制 ─────────────────────────────────────────────────────────── */
  function copy(text) {
    if (!text) return;
    const done = () => flash(document.activeElement === $("#fbCopy") ? $("#fbCopy") : $("#btnCopy"));
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else fallbackCopy(text, done);
  }
  function fallbackCopy(text, cb) {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch {}
    document.body.removeChild(ta); cb?.();
  }
  function flash(btn) {
    if (!btn) return;
    const old = btn.textContent;
    btn.textContent = "已复制 ✓";
    setTimeout(() => { btn.textContent = old; }, 1400);
  }

  /* ── 相关推荐 ─────────────────────────────────────────────────────── */
  function paintRelated() {
    const cur = state.anime;
    const others = allAnimes().filter((a) => a.id !== cur.id);
    if (!others.length) { $("#relatedGrid").closest("section")?.remove(); return; }
    $("#relatedGrid").innerHTML = others.slice(0, 8).map((a) => `
      <a class="card reveal" href="watch.html?id=${encodeURIComponent(a.id)}">
        <div class="poster">
          <img src="${esc(a.cover)}" alt="" loading="lazy" decoding="async">
          ${a.rating ? `<span class="badge-rating">★ ${a.rating}</span>` : ""}
          <span class="badge-eps">${a.total} 集</span>
          <div class="play-hint"><span>${ICON.play}</span></div>
        </div>
        <div class="card-body"><div class="card-title">${esc(a.title)}</div></div>
      </a>`).join("");
    if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver((es) => es.forEach((en) => {
        if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
      }), { rootMargin: "40px" });
      $$("#relatedGrid .reveal").forEach((x) => io.observe(x));
    } else $$("#relatedGrid .reveal").forEach((x) => x.classList.add("in"));
  }

  /* ── 启动 ─────────────────────────────────────────────────────────── */
  function boot() {
    paintIcons();

    state.anime = findAnime(animeId);
    if (!state.anime) {
      showError("找不到这部动漫。请回到首页重新选择。", "参数错误");
      $("#animeTitle").textContent = "作品不存在";
      $("#epsGrid").innerHTML = "";
      return;
    }

    const epParam = Number(params.get("ep"));
    const startEp = (epParam >= 1 && epParam <= state.anime.total)
      ? epParam
      : (Store.lastEp(state.anime.id) || 1);

    seasonIdx = Math.floor((startEp - 1) / PER_SEASON);
    paintSeasonTabs();
    paintEpGrid();
    paintRelated();
    bind();
    bindSeek();
    bindFullscreenAutoHide();
    applySubStyle();
    bindSubDrag();
    syncFullIcon();
    syncMuteIcon();
    updateVolPop();

    // 先拿字幕清单再载入，保证首帧就有字幕
    Subs.load().finally(() => loadEpisode(startEp, { resume: true }));

    $("#linkDetail").href = `watch.html?id=${encodeURIComponent(state.anime.id)}`;
    $("#bPlay").innerHTML = ICON.play;
  }

  // 等动漫数据加载完再启动
  function whenReady() {
    if (window.__ANIMES_READY__) boot();
    else window.addEventListener("animeReady", boot, { once: true });
  }

  document.addEventListener("DOMContentLoaded", whenReady);
})();
