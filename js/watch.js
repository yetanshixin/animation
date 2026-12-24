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
    subList: [],     // 当前集可用字幕 [{src,label,lang}]
    subOn: false,
    subIndex: 0,     // 当前选中的字幕轨
    subOffset: 0,    // 字幕时间轴偏移（秒），正=延后，负=提前
  };

  /* ── 取参数 ───────────────────────────────────────────────────────── */
  const params = new URLSearchParams(location.search);
  const animeId = params.get("id");
  const startEpParam = Number(params.get("ep")) || 0;

  /* ── 收藏按钮 ─────────────────────────────────────────────────────── */
  function syncFavBtn() {
    const btn = $("#btnFav");
    if (!btn || !state.anime) {
      if (btn) btn.innerHTML = ICON.starO;
      return;
    }
    const on = Store.isFav(state.anime.id);
    btn.innerHTML = on ? ICON.star : ICON.starO;
    btn.classList.toggle("fav-on", on);
    btn.title = on ? "取消收藏" : "收藏";
    btn.setAttribute("aria-pressed", String(on));
    btn.setAttribute("aria-label", on ? "取消收藏" : "收藏");
  }

  /* ── 静态图标 ─────────────────────────────────────────────────────── */
  function paintIcons() {
    $("#btnBack").innerHTML     = ICON.arrowL;
    syncFavBtn();
    $("#bPlay").innerHTML       = ICON.play;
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
    window.dispatchEvent(new CustomEvent("ah:episode", { detail: { id: a.id, ep } }));
    const url = item.url;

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

    // 画中画按钮（浏览器支持才显示）
    syncPipBtn();

    // 选集当前态
    paintEpGrid();

    // 视频（多源）
    hideOverlay();
    showLoading();
    startSources(item.sources && item.sources.length ? item.sources : [url], ep);
    applySubtitle(ep);

    // 断点续播（URL ?t=秒 优先作为直达时间）
    const tParam = Number(new URLSearchParams(location.search).get("t"));
    const seekTo = (Number.isFinite(tParam) && tParam > 0 && ep === startEpParam)
      ? tParam : null;
    const saved = Store.getPos(a.id, ep);
    if (seekTo != null) {
      video.addEventListener("loadedmetadata", function once() {
        video.removeEventListener("loadedmetadata", once);
        try { video.currentTime = seekTo; } catch {}
      });
    } else if (resume && saved && saved.t > 8 && (!saved.d || saved.t < saved.d - 10)) {
      video.addEventListener("loadedmetadata", function once() {
        video.removeEventListener("loadedmetadata", once);
        try { video.currentTime = saved.t; } catch {}
      });
    }

    // 更新 URL（不刷新，便于分享/回退）；保留 giscus 登录回调参数，否则评论登录态会丢
    const giscusParam = new URLSearchParams(location.search).get("giscus");
    const nextUrl = `watch.html?id=${encodeURIComponent(a.id)}&ep=${ep}` +
      (giscusParam ? `&giscus=${encodeURIComponent(giscusParam)}` : "");
    history.replaceState(null, "", nextUrl);
    paintOg(a, item);
  }

  /* ── 动态 og 分享信息（标题 / 描述 / 封面） ────────────────────────── */
  function setMeta(attr, key, val) {
    let el = document.head.querySelector(`meta[${attr}="${key}"]`);
    if (!el) {
      el = document.createElement("meta");
      el.setAttribute(attr, key);
      document.head.appendChild(el);
    }
    el.setAttribute("content", val || "");
  }
  function paintOg(a, item) {
    const title = `${a.title}${item && a.total > 1 ? " · " + item.title : ""}`;
    const desc = (a.summary || `在线观看《${a.title}》`).slice(0, 140);
    const img = new URL(a.banner || a.cover || "", location.href).href;
    const url = location.href;
    document.title = `${title} · ${window.SITE_CONFIG?.title || "番剧馆"}`;
    setMeta("property", "og:title", title);
    setMeta("property", "og:description", desc);
    setMeta("property", "og:image", img);
    setMeta("property", "og:url", url);
    setMeta("property", "og:type", "video.tv_show");
    setMeta("name", "twitter:card", "summary_large_image");
  }

  /* ── 多源 + 手动选源 ───────────────────────────────────────────────
   * pages.dev 在国内被解析到洛杉矶机房（0~30 KB/s），GitHub 反代能跑 100~600 KB/s。
   *
   * 策略：
   *   1. 每次刷新都按默认顺序（gh-proxy 在前）播放首选源，不记忆上次用过的源。
   *   2. 不因「慢 / 超时无数据」自动切换——交给用户手动切源（右上角按钮）。
   *   3. 当前源报错播不了时不自动切换，提示用户手动换源。
   */
  let srcList = [];
  let srcIdx = 0;
  let curLabel = "";            // 当前源短名
  let speedTimer = null;        // 浮标刷新计时器
  let manualPinned = false;     // 用户手动选过源 → 记住选择

  // 从 URL 里取出能让人看懂的源名
  function sourceName(u) {
    try {
      const h = new URL(u).hostname;
      if (h.includes("anime-proxy-pages")) return "自建代理";
      if (h.includes("anime-proxy-backup")) return "Netlify";
      if (h.includes("gh-proxy.org")) return "gh-proxy.org";
      if (h.includes("gh-proxy.com")) return "gh-proxy";
      if (h.includes("ghproxy.net")) return "ghproxy.net";
      if (h.includes("ghfast.top")) return "ghfast";
      if (h.includes("github.com")) return "原链";
      return h;
    } catch { return "片源"; }
  }

  /** Netlify Edge 的 HEAD 会被上游卡十几秒，改用 Range: bytes=0-0（只回 1 字节） */
  function isNetlifyUrl(url) {
    try { return new URL(url).hostname.includes("anime-proxy-backup"); } catch { return false; }
  }
  function probeSource(url, signal) {
    if (isNetlifyUrl(url)) {
      return fetch(url, {
        headers: { Range: "bytes=0-0" }, cache: "no-store", signal,
      }).then((r) => { if (r.body) r.body.cancel().catch(() => {}); return r; });
    }
    return fetch(url, { method: "HEAD", cache: "no-store", signal });
  }

  /** 预热候选源：用 HEAD（Netlify 用 Range:0-0）触发服务端函数实例冷启动 + 建立 TCP/TLS 连接。
   *  只预热排在前面、最可能被用到的几个源，避免一次打太多连接反而拥塞。 */
  function warmUpSources(list, skipUrl) {
    const targets = list.filter((u) => u && u !== skipUrl).slice(0, 3);
    targets.forEach((u) => {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 8000);
      probeSource(u, ctrl.signal)
        .catch(() => {})
        .finally(() => clearTimeout(timer));
    });
  }

  /* ── 播放页心跳：保持当前源的服务端函数实例常热 ──────────────────
   * 每 60s 探测一次当前源（Netlify 用 Range:0-0，其他源 HEAD），
   * 让访客所在区域的函数实例常驻热态 → 后续 Range 请求直接 ~100ms。 */
  let keepAliveTimer = 0;
  function startKeepAlive(url) {
    stopKeepAlive();
    const beat = () => {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 6000);
      probeSource(url, ctrl.signal)
        .catch(() => {})
        .finally(() => clearTimeout(t));
    };
    beat();                       // 立即打一次
    keepAliveTimer = setInterval(beat, 60000);
  }
  function stopKeepAlive() {
    clearInterval(keepAliveTimer);
    keepAliveTimer = 0;
  }

  async function startSources(list, ep) {
    // 不记忆上次使用的源：每次刷新都按 buildSources 默认顺序（gh-proxy 在前）
    const all = list.filter(Boolean);
    srcList = all;
    srcIdx = 0;
    manualPinned = false;
    if (!all.length) {
      showError("没有可用的片源地址。", "片源缺失");
      return;
    }
    // 后台预热其余源（不影响当前源起播）
    warmUpSources(all, all[0]);
    // 直接播放首选源；不自动竞速、不因慢自动切，全靠用户手动切源
    attachSource(all[0]);
  }

  /** 超时自动切换监视器已移除：即使长时间无数据也不再自动换源 */

  /* ── 起播超时自动重试同源 ────────────────────────────────────────
   * "无限加载"常见成因：单次连接卡死（TCP/代理握手挂住），换源反而更慢。
   * 这里在起播阶段加超时：超过 START_TIMEOUT 仍无可播放数据 → 用同一 URL
   * 重新 load()（最多 RETRY_MAX 次）。多数卡死一次重试就能恢复。 */
  const START_TIMEOUT = 12000;   // 起播等待上限（毫秒）
  const RETRY_MAX = 2;           // 同源最多重试次数
  let startTimer = 0;
  let retryCount = 0;
  let curSrcUrl = "";

  function clearStartTimer() {
    clearTimeout(startTimer);
    startTimer = 0;
  }

  function armStartTimer() {
    clearStartTimer();
    startTimer = setTimeout(() => {
      if (video.readyState >= 2) return;          // 已可播放，不用重试
      if (retryCount >= RETRY_MAX) {
        // 重试也失败：提示用户手动换源
        showError(
          `当前源多次尝试仍无法起播。可点右上角按钮切换其他片源，或复制直链到本地播放器。`,
          "片源加载超时"
        );
        return;
      }
      retryCount += 1;
      console.info(`[retry] 起播超时，同源重试第 ${retryCount} 次`);
      // 同源重试：保留当前进度，重新 load
      const t = video.currentTime;
      video.load();
      if (t > 1) {
        video.addEventListener("loadedmetadata", function once() {
          video.removeEventListener("loadedmetadata", once);
          try { video.currentTime = t; } catch {}
        });
      }
      video.play().catch(() => {});
      armStartTimer();                            // 继续计时，最多 RETRY_MAX 次
    }, START_TIMEOUT);
  }

  function attachSource(url) {
    hideOverlay();
    showLoading();
    curLabel = sourceName(url);
    curSrcUrl = url;
    retryCount = 0;              // 换源/换集重置重试计数
    video.src = url;
    video.load();
    video.play().catch(() => {});
    armStartTimer();             // 起播超时监控
    startKeepAlive(url);         // 心跳保持当前源常热，防长时间暂停后冷启动
    // HEAD 拿文件大小（用于把缓冲增长换算成速度），换源时清零重算
    curBytes = 0; emaSpeed = 0;
    fetchContentLength(url);
    startSpeedMeter();
    paintBadge();
  }

  /** 仅用于「当前源报错无法播放」时切换：已移除自动降级，交给用户手动换源 */

  /** 手动切到指定源 */
  function switchToSource(url) {
    const i = srcList.indexOf(url);
    if (i < 0 || i === srcIdx) return;
    srcIdx = i;
    manualPinned = true;          // 用户手动选定 → 记住选择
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
    // 非 Netlify 先 HEAD；Netlify 的 HEAD 会卡十几秒，直接走 Range:0-0
    if (!isNetlifyUrl(url)) {
      try {
        const r = await fetch(url, { method: "HEAD", cache: "no-store" });
        const cl = r.headers.get("Content-Length");
        if (cl && +cl > 0) { curBytes = +cl; return; }
      } catch {}
    }
    try {
      const r = await fetch(url, { headers: { Range: "bytes=0-0" }, cache: "no-store" });
      if (r.body) r.body.cancel().catch(() => {});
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
    const topBadge = $("#srcBadgeTop");
    if (!badge && !topBadge) return;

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

    // 加载浮层上也显示当前速度（"正在加载片源... 512 KB/s"）
    const loadSpd = $("#loadSpeed");
    if (loadSpd) loadSpd.textContent = emaSpeed > 0 ? ` ${speedTxt}` : "";

    const ahead = bufAhead();
    // 全片已缓冲完 → 不再显示速度，显示"已缓存"（此时网速已无所谓）
    const duration = video.duration || 0;
    const fullyBuffered = duration > 0 && total >= duration - 1.5;
    const label = fullyBuffered ? "已缓存" : speedTxt;

    const warn = ahead < 2 && !video.paused && !fullyBuffered ? " warn" : "";
    const html = `<span class="dot"></span>${curLabel}<span class="spd">${label}</span>`;
    const title = fullyBuffered ? "全片已缓存 · 点击切换片源" : `缓冲 ${ahead.toFixed(1)}s · 点击切换片源`;

    [badge, topBadge].forEach((b) => {
      if (!b) return;
      b.hidden = false;
      b.className = "src-badge" + (b === topBadge ? " src-badge-top" : "") + warn;
      b.innerHTML = html;
      b.title = title;
    });
  }

  /* ── 换源列表：打开即对每个源实时测速，右侧显示速度 ── */
  let probeToken = 0;          // 每次打开选择器自增，丢弃过期结果
  const PROBE_BYTES = 256 * 1024;   // 每源实测读 256KB（够算速度又省流量）

  function fmtKb(kbps) {
    return kbps >= 1024 ? `${(kbps / 1024).toFixed(2)} MB/s` : `${kbps.toFixed(0)} KB/s`;
  }

  /**
   * 实测单个源，返回 KB/s；无法读取返回 -1。
   * 注意：浏览器 fetch 受 CORS 限制，只有带 Access-Control-Allow-Origin 的源能测
   * （实测 gh-proxy / pages.dev 支持，ghfast / ghproxy.net / 原链不支持）。
   * 中途超时按「已读字节 / 用时」算真实慢速，而不是笼统判超时。
   */
  async function measureSource(url, timeout = 3500) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeout);
    const t0 = performance.now();
    let got = 0;
    try {
      const res = await fetch(url, {
        headers: { Range: `bytes=0-${PROBE_BYTES - 1}` },
        signal: ctrl.signal, cache: "no-store",
      });
      if (!res.ok && res.status !== 206) return -1;
      const reader = res.body.getReader();
      while (got < PROBE_BYTES) {
        const { done, value } = await reader.read();
        if (done) break;
        got += value.length;
      }
      try { reader.cancel(); } catch {}
    } catch {
      const secs = (performance.now() - t0) / 1000;
      return got > 0 ? got / 1024 / secs : -1;   // 有部分数据算真实慢速；无数据=CORS/失败
    } finally {
      clearTimeout(timer);
    }
    const secs = (performance.now() - t0) / 1000;
    return got > 0 && secs > 0 ? got / 1024 / secs : -1;
  }

  function paintPicker() {
    const box = $("#srcPicker");
    if (!box) return;
    box.innerHTML = srcList.map((u, i) => {
      const cur = i === srcIdx ? " cur" : "";
      const tag = cur ? "使用中" : "测速中…";
      return `<button type="button" class="src-item${cur}" data-i="${i}">
        <span class="nm">${sourceName(u)}</span><span class="spd${cur ? " is-cur" : ""}" data-spd="${i}">${tag}</span>
      </button>`;
    }).join("");
    box.onclick = (e) => {
      const b = e.target.closest(".src-item");
      if (!b) return;
      switchToSource(srcList[Number(b.dataset.i)]);
    };
  }

  /** 逐个并发测速，边测边填右侧速度（当前源显示其实时速度，不实测） */
  async function showSourceSpeeds() {
    const box = $("#srcPicker");
    if (!box) return;
    const token = ++probeToken;
    await Promise.all(srcList.map(async (u, i) => {
      const cell = box.querySelector(`.spd[data-spd="${i}"]`);
      if (i === srcIdx) {
        // 当前源直接用浮标已有的实时速度
        if (cell) { cell.textContent = emaSpeed > 100 ? fmtKb(emaSpeed / 1024) : "使用中"; }
        return;
      }
      const kbps = await measureSource(u);
      if (token !== probeToken) return;   // 已关闭/重开，丢弃过期结果
      const c = box.querySelector(`.spd[data-spd="${i}"]`);
      if (!c) return;
      if (kbps < 0) {
        c.textContent = "—";
        c.className = "spd bad";
        c.title = "该源不支持跨域测速，无法获取速度";
      } else {
        c.textContent = fmtKb(kbps);
        c.className = "spd" + (kbps < 20 ? " bad" : "");
        c.title = "实测下载速度";
      }
    }));
  }

  function togglePicker() {
    const box = $("#srcPicker");
    if (!box) return;
    if (box.hidden) {
      paintPicker();
      box.hidden = false;
      showControls();
      showSourceSpeeds();     // 打开即开始测速
    } else {
      box.hidden = true;
      probeToken++;           // 关闭后使进行中的测速结果失效
      showControls();         // 重新武装自动隐藏
    }
  }
  function hidePicker() { const b = $("#srcPicker"); if (b) { b.hidden = true; probeToken++; showControls(); } }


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

  /* ── 字幕时间轴偏移（按动漫单独记住） ─────────────────────────────
   * 不同片源版本（蓝光/网飞/流媒体）时间轴常差几秒，给用户一个 ±10s 的手动微调 */
  const SubOffset = {
    key: "animehub:suboffset:v1",
    _all: null,
    read() {
      if (this._all) return this._all;
      try { this._all = JSON.parse(localStorage.getItem(this.key)) || {}; }
      catch { this._all = {}; }
      return this._all;
    },
    get(id) {
      const v = Number(this.read()[id]);
      return Number.isFinite(v) ? v : 0;
    },
    set(id, v) {
      const all = this.read();
      v = Math.round(v * 10) / 10;
      v = Math.max(-10, Math.min(10, v));
      if (Math.abs(v) < 0.05) delete all[id]; else all[id] = v;
      try { localStorage.setItem(this.key, JSON.stringify(all)); } catch {}
      return v;
    },
  };

  const fmtOff = (v) => (v > 0 ? "+" : "") + (Math.round(v * 10) / 10).toFixed(1) + "s";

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
      const off = state.subOffset || 0;
      const now = video.currentTime - off;   // 正偏移=字幕延后；负偏移=提前
      for (let i = 0; i < tracks.length; i++) {
        const tt = tracks[i];
        if (tt.mode !== "hidden" && tt.mode !== "showing") continue;
        const all = tt.cues;
        if (all && all.length) {
          const hit = [];
          for (let k = 0; k < all.length; k++) {
            const c = all[k];
            if (c.startTime <= now && now < c.endTime) hit.push(c);
          }
          if (hit.length) { text = hit.map((c) => c.text).join("\n"); break; }
        } else if (tt.activeCues && tt.activeCues.length) {
          text = Array.from(tt.activeCues).map((c) => c.text).join("\n");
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
    if (localSub.active) {
      localSub.active = false;
      localSub.cues = [];
      cancelAnimationFrame(localSubRaf);
    }
    video.querySelectorAll("track").forEach((t) => t.remove());

    const item = state.anime.episodes.find((e) => e.ep === ep);
    let list = Subs.listFor(state.anime.id, ep);
    if (item && item.sub) list = [{ src: item.sub, label: "中文", lang: "zh" }];
    state.subList = list;
    state.subOn = list.length > 0;
    state.subIndex = recallSubLang(list);
    state.subOffset = SubOffset.get(state.anime.id);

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
      applyTrackMode();
      startSubRender();
    };
    video.addEventListener("loadedmetadata", turnOn, { once: true });
    video.querySelectorAll("track").forEach((t) => t.addEventListener("load", turnOn));
    setTimeout(turnOn, 300);
    setTimeout(turnOn, 1200);

    paintSubPicker(list);
  }

  /* ── 本地字幕：拖入或选择 .vtt/.srt，按当前播放时间匹配自绘字幕层 ── */
  const localSub = { active: false, name: "", cues: [], url: "" };

  const { srtToVtt, parseVttCues } = AH.SubsUtils;

  function loadLocalSubFile(file) {
    if (!file) return;
    const name = String(file.name || "");
    const ext = (name.split(".").pop() || "").toLowerCase();
    if (!["vtt", "srt"].includes(ext)) { showOsd(`${ICON.warn}<span>只支持 .vtt / .srt 字幕</span>`, 1600); return; }
    const reader = new FileReader();
    reader.onload = () => {
      let txt = String(reader.result || "");
      if (ext === "srt") txt = srtToVtt(txt);
      const cues = parseVttCues(txt);
      if (!cues.length) { showOsd(`${ICON.warn}<span>字幕文件里没有可解析的时间轴</span>`, 1600); return; }
      localSub.active = true;
      localSub.name = name;
      localSub.cues = cues;
      if (localSub.url) URL.revokeObjectURL(localSub.url);
      localSub.url = URL.createObjectURL(new Blob([txt], { type: "text/vtt" }));
      // 清掉网页自带的字幕轨，让自绘层只显示本地字幕
      video.querySelectorAll("track").forEach((tr) => tr.remove());
      state.subList = [{ src: localSub.url, label: "本地：" + name.slice(0, 22), lang: "zh" }];
      state.subOn = true;
      state.subIndex = 0;
      paintSubPicker(state.subList);
      startLocalSubRender();
      showOsd(`${ICON.sub}<span>已加载本地字幕：${esc(name)}</span>`, 1600);
    };
    reader.readAsText(file, "utf-8");
  }

  let localSubRaf = 0;
  function startLocalSubRender() {
    cancelAnimationFrame(localSubRaf);
    cancelAnimationFrame(subRaf);
    const layer = $("#subLayer");
    const line = $("#subLine");
    if (!layer || !line) return;
    const tick = () => {
      if (!localSub.active) return;
      const off = state.subOffset || 0;
      const now = video.currentTime - off;
      const hit = localSub.cues.filter((c) => c.start <= now && now < c.end);
      const text = hit.map((c) => c.text).join("\n");
      if (text) { line.textContent = text; layer.hidden = !state.subOn; }
      else layer.hidden = true;
      localSubRaf = requestAnimationFrame(tick);
    };
    tick();
  }

  function bindLocalSubtitleDrop() {
    const box = $(".video-box") || document.body;
    const onDragOver = (e) => {
      if ([...(e.dataTransfer?.types || [])].includes("Files")) { e.preventDefault(); box.classList.add("sub-drag"); }
    };
    const onDragLeave = (e) => { if (e.target === box || !box.contains(e.relatedTarget)) box.classList.remove("sub-drag"); };
    const onDrop = (e) => {
      box.classList.remove("sub-drag");
      const f = e.dataTransfer?.files?.[0];
      if (!f) return;
      e.preventDefault();
      loadLocalSubFile(f);
    };
    box.addEventListener("dragover", onDragOver);
    box.addEventListener("dragleave", onDragLeave);
    box.addEventListener("drop", onDrop);

    // 隐藏的 file input + 快捷键 L 选择本地字幕
    const inp = document.createElement("input");
    inp.type = "file";
    inp.accept = ".vtt,.srt,text/vtt";
    inp.id = "subFileInput";
    inp.hidden = true;
    inp.onchange = () => { const f = inp.files?.[0]; if (f) loadLocalSubFile(f); inp.value = ""; };
    document.body.appendChild(inp);

    document.addEventListener("keydown", (e) => {
      if (e.key !== "l" && e.key !== "L") return;
      if (["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      inp.click();
    });
  }

  /* ── 字幕轨切换 ───────────────────────────────────────────────────── */
  const SUB_LANG_KEY = "animehub:sublang:v1";

  /** 只把选中的那条 track 设为 hidden（自绘），其余 disabled */
  function applyTrackMode() {
    const tracks = video.textTracks;
    for (let i = 0; i < tracks.length; i++) {
      tracks[i].mode = (state.subOn && i === state.subIndex) ? "hidden" : "disabled";
    }
    if (!state.subOn) {
      const layer = $("#subLayer");
      if (layer) layer.hidden = true;
    }
  }

  function rememberSubLang(label) {
    try { localStorage.setItem(SUB_LANG_KEY, label || ""); } catch {}
  }

  /** 按上次记住的 label 找回席位（不同番字幕条数不同，存 label 比存索引稳） */
  function recallSubLang(list) {
    try {
      const want = localStorage.getItem(SUB_LANG_KEY);
      if (!want) return 0;
      const i = list.findIndex((s) => s.label === want);
      return i >= 0 ? i : 0;
    } catch { return 0; }
  }

  /* ── 字幕语言选择器 ───────────────────────────────────────────────── */
  function paintSubPicker(list) {
    const box = $("#subPick");
    if (!box) return;
    box.innerHTML = "";
    // 即使资源没自带字幕，也始终显示开关与设置按钮（用于加载本地字幕）
    box.hidden = false;

    const cur = list[state.subIndex] || list[0];
    const hasSubs = list.length > 0;
    box.innerHTML = `<button class="sub-btn" type="button" id="subToggle" title="字幕开关">
        ${ICON.sub}<span>${hasSubs ? esc(cur.label) : "字幕"}</span></button>
      <button class="sub-btn sub-gear" type="button" id="subGear" title="字幕设置">${ICON.gear}</button>`;

    const syncToggle = () => {
      $("#subToggle").classList.toggle("off", !state.subOn || !list.length);
      $("#subToggle span").textContent = hasSubs
        ? (state.subOn ? (list[state.subIndex] || list[0]).label : "字幕关闭")
        : "无字幕";
    };
    syncToggle();

    $("#subToggle").onclick = (e) => {
      e.stopPropagation();
      if (!list.length) { toggleSubPanel(true); return; }   // 没字幕：点开关直接打开设置面板加载本地字幕
      state.subOn = !state.subOn;
      applyTrackMode();
      syncToggle();
    };

    $("#subGear").onclick = (e) => { e.stopPropagation(); toggleSubPanel(); };
  }

  /* ── 字幕设置面板 ─────────────────────────────────────────────────── */
  function toggleSubPanel(force) {
    const p = $("#subPanel");
    if (!p) return;
    const show = force ?? p.hidden;
    if (show && window.Danmaku?.instance?.closePanel) window.Danmaku.instance.closePanel();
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
    // 面板太高时（手机竖屏）在视频框内滚动，不被上边缘裁掉
    p.style.maxHeight = `${Math.max(140, Math.round(boxRect.height - gap - 8))}px`;
  }

  function paintSubPanel() {
    const p = $("#subPanel");
    const s = SubStyle.read();
    const list = state.subList || [];
    const off = state.anime ? SubOffset.get(state.anime.id) : 0;
    const langRow = list.length > 1 ? `
      <div class="sub-row sub-lang"><label>字幕语言</label>
        <div class="lang-opts">
          ${list.map((x, i) => `<button class="lang-btn${i === state.subIndex ? " cur" : ""}"
            type="button" data-lang-i="${i}">${esc(x.label)}</button>`).join("")}
        </div>
      </div>` : "";
    p.innerHTML = `
      <div class="sub-panel-head">
        <b>字幕设置</b>
        <button class="sub-reset" type="button" id="subReset">恢复默认</button>
      </div>${langRow}
      <div class="sub-row sub-offset"><label>时间轴</label>
        <button class="off-step" type="button" id="offMinus" title="字幕提前 0.5 秒">−</button>
        <input type="range" id="stOff" min="-10" max="10" step="0.1" value="${off}">
        <button class="off-step" type="button" id="offPlus" title="字幕延后 0.5 秒">＋</button>
        <span class="val" id="vOff">${fmtOff(off)}</span></div>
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
      <div class="sub-row sub-local"><label>本地字幕</label>
        <button class="sub-btn sub-local-btn" type="button" id="subLocalPick">${ICON.sub}<span>选择 .vtt/.srt</span></button>
      </div>
      <p class="sub-tip">提示：字幕条可以直接拖动调整位置 · 也可把字幕文件拖进视频画面</p>`;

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

    // 字幕时间轴偏移：滑块 ±10s / 步进 0.1s，两侧按钮每次 ±0.5s
    const offEl = $("#stOff");
    const syncOffUI = (v) => {
      if (offEl) {
        offEl.value = String(v);
        const min = Number(offEl.min), max = Number(offEl.max);
        offEl.style.setProperty("--fill-pct", ((v - min) / (max - min)) * 100 + "%");
      }
      const out = $("#vOff");
      if (out) out.textContent = fmtOff(v);
    };
    const setOff = (v) => {
      const id = state.anime ? state.anime.id : "";
      state.subOffset = SubOffset.set(id, v);
      syncOffUI(state.subOffset);
    };
    if (offEl) {
      offEl.addEventListener("input", () => setOff(Number(offEl.value)));
      syncOffUI(off);
    }
    const offMinus = $("#offMinus"), offPlus = $("#offPlus");
    if (offMinus) offMinus.onclick = (e) => { e.stopPropagation(); setOff(SubOffset.get(state.anime.id) - 0.5); };
    if (offPlus) offPlus.onclick = (e) => { e.stopPropagation(); setOff(SubOffset.get(state.anime.id) + 0.5); };

    // 字幕语言切换：只换选中的 track，不动样式
    p.querySelectorAll("[data-lang-i]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        state.subIndex = Number(btn.dataset.langI);
        state.subOn = true;
        applyTrackMode();
        rememberSubLang(state.subList[state.subIndex]?.label || "");
        paintSubPicker(state.subList);
        paintSubPanel();
      };
    });

    $("#subReset").onclick = () => {
      SubStyle.reset();
      if (state.anime) { state.subOffset = SubOffset.set(state.anime.id, 0); }
      paintSubPanel();
    };
    const localPick = $("#subLocalPick");
    if (localPick) localPick.onclick = (e) => {
      e.stopPropagation();
      $("#subFileInput")?.click();
    };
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

  /* ── 选集网格：直接显示全部集数 ─────────────────────────────────── */
  function paintEpGrid() {
    const a = state.anime;
    const from = 1;
    const to = a.total;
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
  const PREF_KEY = "animehub:prefs:v1";
  function readPrefs() {
    try { return JSON.parse(localStorage.getItem(PREF_KEY)) || {}; } catch { return {}; }
  }
  function savePref(patch) {
    try { localStorage.setItem(PREF_KEY, JSON.stringify({ ...readPrefs(), ...patch })); } catch {}
  }
  function applyPrefs() {
    const p = readPrefs();
    if (typeof p.volume === "number") video.volume = Math.max(0, Math.min(1, p.volume));
    if (p.muted === true) video.muted = true;
    const sp = Number(p.speed);
    if (sp && state.speeds.some((s) => Math.abs(s - sp) < 0.01)) {
      video.playbackRate = sp;
      state.speedIdx = state.speeds.indexOf(sp);
      const span = $("#bSpeed")?.querySelector("span");
      if (span) span.textContent = sp === 1 ? "1.0x" : `${sp}x`;
    }
    syncMuteIcon();
    updateVolPop();
  }

  function setVolume(v) {
    video.volume = Math.max(0, Math.min(1, v));
    if (video.volume > 0 && video.muted) video.muted = false;
    savePref({ volume: video.volume, muted: video.muted });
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
      if (isFullscreen() && !subPanelOpen() && !pickerOpen()) {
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

  /** 字幕设置面板或弹幕面板开着时不隐藏控件 */
  function subPanelOpen() {
    const p = $("#subPanel");
    const dm = $("#dmPanel");
    return (p && !p.hidden) || (dm && !dm.hidden);
  }

  /** 换源列表（含测速）开着时不隐藏控件，避免测速没出结果就消失了 */
  function pickerOpen() {
    const b = $("#srcPicker");
    return b && !b.hidden;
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

  /* ── 触摸手势（仅移动端）──────────────────────────────────────────
   * · 长按画面 3 倍速，松开还原用户原倍速；
   * · 全屏下：左右拖调进度、左半屏上下调亮度、右半屏上下调音量；
   * · 移动端点屏幕不暂停（暂停请用按钮）；桌面端点击仍暂停（见 bind() 的 video-box click）。
   */
  let brightness = 1;
  function setBrightness(v) {
    brightness = Math.max(0.2, Math.min(1, v));
    video.style.filter = brightness < 0.999 ? `brightness(${brightness})` : "";
  }

  function bindTouchGestures() {
    const shell = document.querySelector(".player-shell");
    if (!shell) return;
    const H_SWIPE = 40;   // 水平位移超过此值判定为左右拖
    const V_SWIPE = 40;   // 垂直位移超过此值判定为上下拖
    const LONGPRESS_MS = 400;
    let g = null;
    let lpTimer = 0;
    let lastTapAt = 0;      // 上次 tap 时间戳（双击检测）
    let dblTapTimer = 0;

    const fmtSigned = (s) => (s >= 0 ? "+" : "-") + fmtTime(Math.abs(s));

    const cancelLpTimer = () => { clearTimeout(lpTimer); lpTimer = 0; };
    const endLongPress = () => {
      if (g && g.lpActive) {
        try { video.playbackRate = g.prevRate; } catch {}
        g.lpActive = false;
        showOsd(`${ICON.speed}<span>倍速 ${g.prevRate.toFixed(1)}x</span>`, 1200);
      }
      cancelLpTimer();
    };

    shell.addEventListener("touchstart", (e) => {
      if (!isMobile()) return;
      if (e.touches.length !== 1) {           // 多指：取消手势与长按
        cancelLpTimer(); endLongPress(); g = null; return;
      }
      const t = e.touches[0];
      // 控件条/浮层/选择器/字幕条上的触摸不触发手势
      if (e.target.closest("#srcPicker, .ctrlbar, .overlay, .sub-panel, .dm-panel, .sub-line")) return;
      g = {
        mode: null, x0: t.clientX, y0: t.clientY,
        w: window.innerWidth, h: window.innerHeight,
        t0: video.currentTime, dur: video.duration || 0,
        v0: video.muted ? 0 : video.volume, b0: brightness,
        moved: false, lpActive: false, prevRate: video.playbackRate,
      };
      // 长按 → 3 倍速（仅播放中启用）
      cancelLpTimer();
      lpTimer = setTimeout(() => {
        if (g && !g.moved && !g.mode && !video.paused) {
          g.lpActive = true;
          try { video.playbackRate = 3; } catch {}
          showOsd(`${ICON.speed}<span>3 倍速播放中（松手还原）</span>`, 60000);
        }
      }, LONGPRESS_MS);
    }, { passive: true });

    shell.addEventListener("touchmove", (e) => {
      if (!g || e.touches.length !== 1) return;
      const t = e.touches[0];
      const dx = t.clientX - g.x0, dy = t.clientY - g.y0;
      const ax = Math.abs(dx), ay = Math.abs(dy);

      // 一旦移动，取消长按（除非已经进入长按倍速态）
      if (!g.moved && (ax > 10 || ay > 10)) { g.moved = true; cancelLpTimer(); }
      if (g.lpActive) { if (e.cancelable) e.preventDefault(); return; }  // 长按中不动画面

      if (!isFullscreen()) return;             // 拖动调节仅在全屏生效

      if (!g.mode) {
        if (ax < 12 && ay < 12) return;           // 还没到判定阈值
        if (ax >= ay && ax >= H_SWIPE) g.mode = "seek";
        else if (ay > ax && ay >= V_SWIPE) g.mode = t.clientX < g.w / 2 ? "bright" : "vol";
        else return;
      }
      if (e.cancelable) e.preventDefault();       // 阻止页面滚动/回弹

      if (g.mode === "seek") {
        if (!g.dur) return;
        // 横向拖满整宽 ≈ ±90 秒
        const delta = Math.max(-95, Math.min(95, (dx / g.w) * 180));
        const nt = Math.max(0, Math.min(g.dur, g.t0 + delta));
        const pct = (nt / g.dur) * 100;
        $("#seek").value = String(Math.round(pct * 10));
        $("#seekFill").style.width = pct + "%";
        $("#tCur").textContent = `${fmtTime(nt)} / ${fmtTime(g.dur)}`;
        g._nt = nt;
        showOsd(`${ICON.rewind}<span>${fmtTime(nt)} / ${fmtTime(g.dur)}（${fmtSigned(delta)}s）</span>`, 6000);
      } else if (g.mode === "bright") {
        const nb = Math.max(0.2, Math.min(1, g.b0 - (dy / g.h) * 1.1));
        setBrightness(nb);
        showOsd(`<span>亮度 ${Math.round(nb * 100)}%</span>`, 6000);
      } else if (g.mode === "vol") {
        const nv = Math.max(0, Math.min(1, g.v0 - (dy / g.h) * 1.1));
        video.volume = nv;
        if (nv > 0 && video.muted) video.muted = false;
        syncMuteIcon(); updateVolPop();
        showOsd(`${nv === 0 ? ICON.mute : ICON.vol}<span>音量 ${Math.round(nv * 100)}%</span>`, 6000);
      }
    }, { passive: false });

    const end = () => {
      if (!g) return;
      cancelLpTimer();
      if (g.lpActive) { endLongPress(); g = null; return; }   // 长按松开：还原倍速，不触发其它
      if (g.mode === "seek" && g._nt != null) {
        try { video.currentTime = g._nt; } catch {}
      }
      // 移动端全屏：双击 = 暂停/继续（单击仍不暂停）
      if (!g.moved && !g.mode && isFullscreen()) {
        const now = performance.now();
        if (lastTapAt && now - lastTapAt < 300) {
          lastTapAt = 0;
          clearTimeout(dblTapTimer);
          togglePlay();
        } else {
          lastTapAt = now;
          clearTimeout(dblTapTimer);
          dblTapTimer = setTimeout(() => { lastTapAt = 0; }, 300);
        }
      }
      g = null;
    };
    shell.addEventListener("touchend", end);
    shell.addEventListener("touchcancel", end);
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
      savePref({ volume: v, muted: video.muted });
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
      savePref({ speed: s });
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

  /* ── 画中画 ───────────────────────────────────────────────────────── */
  function syncPipBtn() {
    const btn = $("#bPip");
    if (!btn) return;
    const ok = !!(document.pictureInPictureEnabled && video.requestPictureInPicture);
    btn.hidden = !ok;
    btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2.5"/><rect x="12" y="11" width="7" height="5" rx="1" fill="currentColor" stroke="none"/></svg>`;
    btn.title = document.pictureInPictureElement ? "退出画中画" : "画中画";
    syncCastBtn();
  }
  async function togglePip() {
    if (!document.pictureInPictureEnabled) return;
    try {
      if (document.pictureInPictureElement) await document.exitPictureInPicture();
      else await video.requestPictureInPicture();
    } catch (e) {
      showOsd(`${ICON.warn}<span>画中画不可用</span>`);
    }
    syncPipBtn();
  }

  /* ── 投屏（Remote Playback API，Chromium 支持；配合 Chrome 内置 Cast） ── */
  function syncCastBtn() {
    const ok = !!(video.remote && typeof video.remote.prompt === "function");
    const btn = $("#bCastTop") || $("#bCast");
    if (!btn) return;
    btn.hidden = !ok;
    if (!ok) return;
    btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 18h2a3 3 0 0 1 3 3"/><path d="M3 14a7 7 0 0 1 7 7"/><path d="M3 10a11 11 0 0 1 11 11"/><rect x="3" y="5" width="18" height="13" rx="2.5"/></svg>`;
    btn.title = video.remote.state === "connected" ? "停止投屏" : "投屏到电视";
  }
  async function toggleCast() {
    if (!(video.remote && video.remote.prompt)) return;
    try {
      if (video.remote.state === "connected") {
        // Remote Playback 没有 disconnect()，切到下一个源即可结束投屏
        video.pause();
        showOsd(`${ICON.info}<span>已暂停投屏（可在电视端断开）</span>`, 1600);
      } else {
        await video.remote.prompt();
        showOsd(`${ICON.info}<span>正在投屏…</span>`, 1400);
      }
    } catch (e) {
      showOsd(`${ICON.warn}<span>投屏不可用（需 Chrome + 同一局域网）</span>`, 1600);
    }
    syncCastBtn();
  }

  /* ── 事件绑定 ─────────────────────────────────────────────────────── */
  function bind() {
    const castBtn = $("#bCastTop") || $("#bCast");
    if (castBtn) {
      castBtn.hidden = true;
      castBtn.onclick = (e) => { e.stopPropagation(); toggleCast(); };
      video.addEventListener("enterpictureinpicture", syncCastBtn);
      video.addEventListener("leavepictureinpicture", syncCastBtn);
      if (video.remote) {
        video.remote.addEventListener?.("connecting", syncCastBtn);
        video.remote.addEventListener?.("connected", syncCastBtn);
        video.remote.addEventListener?.("disconnected", syncCastBtn);
      }
      syncCastBtn();
    }
    const pipBtn = $("#bPip");
    if (pipBtn) {
      pipBtn.hidden = true;
      pipBtn.onclick = (e) => { e.stopPropagation(); togglePip(); };
      video.addEventListener("enterpictureinpicture", syncPipBtn);
      video.addEventListener("leavepictureinpicture", syncPipBtn);
    }
    $("#bPlay").onclick = togglePlay;
    $("#bFull").onclick = toggleFull;
    $("#btnRetry").onclick = () => {
      hideOverlay();
      loadEpisode(state.ep);
      video.play().catch(() => {});
    };
    $("#btnCopy").onclick = () => copy(currentUrl());
    $("#fbCopy").onclick   = () => copy(currentUrl());

    $("#bMute").onclick = () => {
      video.muted = !video.muted;
      savePref({ muted: video.muted });
      syncMuteIcon();
      updateVolPop();
    };

    bindVolPop();
    bindWheelVolume();
    bindSpeedPop();
    $("#bSpeed").onclick = (e) => { e.stopPropagation(); toggleSpeedPop(); };

    // 源浮标：点击打开/关闭选源面板（全屏用视频内浮标，非全屏用顶部条按钮）
    const badge = $("#srcBadge");
    const topBadge = $("#srcBadgeTop");
    [badge, topBadge].forEach((b) => {
      if (b) b.onclick = (e) => { e.stopPropagation(); togglePicker(); };
    });
    // 点空白处收起选源面板
    document.addEventListener("click", (e) => {
      const pk = $("#srcPicker");
      if (!pk || pk.hidden) return;
      if (!pk.contains(e.target) && !badge?.contains(e.target) && !topBadge?.contains(e.target)) hidePicker();
    });

    // 视频事件
    video.addEventListener("play",  () => { hideOverlay(); setPlayIcon(); });
    video.addEventListener("pause", () => {
      setPlayIcon();
      if (video.duration) Store.setPos(state.anime.id, state.ep, video.currentTime, video.duration);
    });
    video.addEventListener("timeupdate", updateProgress);
    video.addEventListener("progress", updateProgress);
    video.addEventListener("loadedmetadata", () => {
      hideOverlay(); updateProgress();
      // 记住时长
      Store.setPos(state.anime.id, state.ep, video.currentTime, video.duration);
    });
        video.addEventListener("waiting", showLoading);
    video.addEventListener("playing", () => { clearStartTimer(); hideOverlay(); });
    video.addEventListener("canplay", () => { clearStartTimer(); hideOverlay(); });
    // 已能播放 → 停掉起播重试计时器
    video.addEventListener("canplaythrough", clearStartTimer);

    video.addEventListener("ended", () => {
      Store.markDone(state.anime.id, state.ep);
      paintEpGrid();
      if (!gotoEp(+1)) { hideOverlay(); }
    });

    // 加载失败：网络类错误(MEDIA_ERR_NETWORK)先同源重试；格式/解码错误直接提示换源
    video.addEventListener("error", () => {
      const e = video.error;
      const code = e?.code;
      // code 2 = 网络错误：可能是一次连接失败，先同源重试
      if (code === 2 && retryCount < RETRY_MAX) {
        clearStartTimer();
        retryCount += 1;
        console.info(`[retry] 网络错误，同源重试第 ${retryCount} 次`);
        video.load();
        video.play().catch(() => {});
        armStartTimer();
        return;
      }
      clearStartTimer();
      const map = {
        1: "加载被中止。",
        2: "网络错误，无法读取片源。",
        3: "解码失败，文件可能损坏。",
        4: "浏览器不支持该片源格式（Releases 返回 octet-stream，Safari 常见此问题）。",
      };
      showError(
        `${map[code] || "未知错误。"} 可点右上角按钮切换片源；若按钮已隐藏，先点一下画面唤出控件或进入全屏后再点右上角按钮换源。`,
        "片源加载失败"
      );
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
      stopKeepAlive();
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

    // 视频区点击 = 播放/暂停（PC 保留；移动端点击不暂停，暂停请用按钮）
    $(".video-box").addEventListener("click", (e) => {
      if (e.target.closest(".overlay")) return;
      if (e.target.closest(".sub-panel")) return;      // 面板内点击不暂停
      if (e.target.closest(".dm-panel")) return;       // 弹幕面板内点击不暂停
      if (e.target.closest(".sub-line")) return;       // 字幕条点击不暂停
      toggleSubPanel(false);                            // 点别处收起面板
      window.Danmaku?.instance?.closePanel?.();         // 弹幕面板同理
      if (isMobile()) return;                           // 移动端点击画面不暂停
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
    const others = allAnimes().filter((a) => a.id !== cur.id && (!cur.series || a.series !== cur.series));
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

  /* ── 系列聚合（series 字段）：同系列作品区 + 上一季/下一季切换 ───── */
  function seasonLabel(a) {
    const n = (a.episodeCount || a.total || 1);
    const m = String(a.title || "").match(/第\s*([一二三四五六七八九十\d]+)\s*季/);
    if (!m) return a.kind === "movie" || n <= 1 ? "剧场版" : (a.year ? `${a.year}` : "本篇");
    return "第" + m[1] + "季";
  }
  function paintSeries() {
    const cur = state.anime;
    let sec = $("#seriesSection");
    const bar = $("#seasonNav");
    const seriesKey = cur.series;
    if (!seriesKey) {
      if (sec) sec.remove();
      if (bar) bar.remove();
      return;
    }
    const members = allAnimes().filter((a) => a.series === seriesKey)
      .sort((a, b) => (a.year || 9999) - (b.year || 9999) || String(a.id).localeCompare(String(b.id)));
    if (members.length <= 1) {
      if (sec) sec.remove();
      if (bar) bar.remove();
      return;
    }
    // 上/下一季按钮放进 ep-toolbar 前
    const toolbar = $(".ep-toolbar");
    if (toolbar) {
      if (!bar) {
        const nb = document.createElement("span");
        nb.id = "seasonNav";
        nb.className = "season-nav";
        toolbar.insertBefore(nb, toolbar.firstChild);
      }
      const idx = members.findIndex((a) => a.id === cur.id);
      const prev = idx > 0 ? members[idx - 1] : null;
      const next = idx >= 0 && idx < members.length - 1 ? members[idx + 1] : null;
      const nb = $("#seasonNav");
      nb.innerHTML = `
        ${prev ? `<a class="btn btn-ghost" href="watch.html?id=${encodeURIComponent(prev.id)}" title="${esc(prev.title)}">← ${esc(seasonLabel(prev))}</a>` : ""}
        ${next ? `<a class="btn btn-ghost" href="watch.html?id=${encodeURIComponent(next.id)}" title="${esc(next.title)}">${esc(seasonLabel(next))} →</a>` : ""}`;
      nb.hidden = !prev && !next;
    }
    // 系列作品卡片区（页面底部，放在「相关推荐」标题之前）
    if (!sec) {
      sec = document.createElement("section");
      sec.id = "seriesSection";
      sec.className = "series-section";
      const relGrid = $("#relatedGrid");
      const relHead = relGrid?.previousElementSibling?.classList?.contains("section-head")
        ? relGrid.previousElementSibling : null;
      const anchor = relHead || relGrid;
      if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(sec, anchor);
      else $(".watch-main")?.appendChild(sec);
    }
    sec.innerHTML = `
      <div class="section-head"><h2>系列作品</h2><span class="rule"></span><span class="count">${members.length} 部</span></div>
      <div class="grid" id="seriesGrid">
        ${members.map((a) => `
          <a class="card reveal${a.id === cur.id ? " is-current" : ""}" href="watch.html?id=${encodeURIComponent(a.id)}">
            <div class="poster">
              <img src="${esc(a.cover)}" alt="" loading="lazy" decoding="async">
              ${a.rating ? `<span class="badge-rating">★ ${a.rating}</span>` : ""}
              <span class="badge-eps">${a.total > 1 ? `${a.total} 集` : "剧场版"}</span>
              ${a.id === cur.id ? `<span class="badge-cur">当前</span>` : ""}
              <div class="play-hint"><span>${ICON.play}</span></div>
            </div>
            <div class="card-body"><div class="card-title">${esc(a.title)}</div>
              <div class="card-sub">${esc(seasonLabel(a))}${a.year ? " · " + a.year : ""}</div></div>
          </a>`).join("")}
      </div>`;
    if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver((es) => es.forEach((en) => {
        if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
      }), { rootMargin: "40px" });
      $$("#seriesGrid .reveal").forEach((x) => io.observe(x));
    } else $$("#seriesGrid .reveal").forEach((x) => x.classList.add("in"));
  }

  /* ── 启动 ─────────────────────────────────────────────────────────── */
  /* ── 分享当前时间直达链接 ─────────────────────────────────────────── */
  function shareUrlWithTime() {
    const t = Math.floor(video.currentTime || 0);
    const u = new URL(location.href.split("#")[0]);
    u.searchParams.set("id", state.anime.id);
    u.searchParams.set("ep", String(state.ep));
    u.searchParams.set("t", String(t));
    return u.href;
  }
  function copyShareTime() {
    const link = shareUrlWithTime();
    const done = () => showOsd(`${ICON.info}<span>已复制当前时间链接</span>`, 1400);
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(link).then(done, () => fallbackCopy(link, done));
    else fallbackCopy(link, done);
  }
  function ensureShareTimeBtn() {
    const bar = $(".ep-toolbar");
    if (!bar || $("#btnShareTime")) return;
    const b = document.createElement("button");
    b.type = "button";
    b.id = "btnShareTime";
    b.className = "btn btn-ghost";
    b.title = "复制带当前进度的链接";
    b.innerHTML = "分享当前时间";
    b.onclick = copyShareTime;
    bar.insertBefore(b, bar.firstChild);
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

    paintEpGrid();
    paintSeries();
    paintRelated();
    syncFavBtn();
    const favBtn = $("#btnFav");
    if (favBtn) favBtn.onclick = (e) => {
      e.stopPropagation();
      Store.toggleFav(state.anime.id);
      syncFavBtn();
    };
    bind();
    bindSeek();
    bindFullscreenAutoHide();
    bindTouchGestures();
    applySubStyle();
    bindSubDrag();
    ensureShareTimeBtn();
    bindLocalSubtitleDrop();
    syncFullIcon();
    applyPrefs();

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
