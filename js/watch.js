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

    // 视频
    hideOverlay();
    showLoading();
    video.src = url;
    video.load();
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

  /* ── 字幕 ─────────────────────────────────────────────────────────── */
  /**
   * 字幕用 <track> 外挂，第一条默认开启。
   * 源：数据里显式写的 sub，或 assets/subs/index.json 清单（支持多语言）。
   */
  function applySubtitle(ep) {
    video.querySelectorAll("track").forEach((t) => t.remove());

    const item = state.anime.episodes.find((e) => e.ep === ep);
    let list = Subs.listFor(state.anime.id, ep);
    // 数据里显式写的单条字幕优先
    if (item && item.sub) list = [{ src: item.sub, label: "中文", lang: "zh" }];
    state.subList = list;

    list.forEach((s, i) => {
      const track = document.createElement("track");
      track.kind = "subtitles";
      track.label = s.label;
      track.srclang = s.lang;
      track.src = s.src;
      if (i === 0) track.default = true;
      video.appendChild(track);
    });

    if (!list.length) return;

    // 默认开启第一条
    const turnOn = () => {
      try {
        const tracks = video.textTracks;
        for (let i = 0; i < tracks.length; i++) {
          tracks[i].mode = i === 0 ? "showing" : "hidden";
        }
      } catch {}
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
    if (list.length <= 1) { box.innerHTML = ""; box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = `<button class="sub-btn" type="button" id="subToggle" title="字幕">
      ${ICON.sub}<span>${esc(list[0].label)}</span></button>`;
    $("#subToggle").onclick = (e) => {
      e.stopPropagation();
      const cur = video.textTracks[0];
      const showing = cur && cur.mode === "showing";
      for (let i = 0; i < video.textTracks.length; i++) {
        video.textTracks[i].mode = showing ? "hidden" : (i === 0 ? "showing" : "hidden");
      }
      $("#subToggle").classList.toggle("off", showing);
    };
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
  function toggleFull() {
    const shell = document.querySelector(".player-shell");
    if (!document.fullscreenElement) {
      (shell.requestFullscreen || shell.webkitRequestFullscreen || (() => {})).call(shell);
    } else {
      document.exitFullscreen?.();
    }
  }

  /* ── 事件绑定 ─────────────────────────────────────────────────────── */
  function bind() {
    $("#bPlay").onclick = togglePlay;
    $("#bPrev").onclick = () => gotoEp(-1);
    $("#bNext").onclick = () => gotoEp(+1);
    $("#bBack10").onclick = () => seekBy(-10);
    $("#bFwd10").onclick = () => seekBy(+10);
    $("#bFull").onclick = toggleFull;
    $("#btnRetry").onclick = () => { hideOverlay(); loadEpisode(state.ep); video.play().catch(() => {}); };
    $("#btnCopy").onclick = () => copy(currentUrl());
    $("#fbCopy").onclick   = () => copy(currentUrl());

    $("#bMute").onclick = () => {
      video.muted = !video.muted;
      $("#bMute").innerHTML = video.muted ? ICON.mute : ICON.vol;
      $("#bMute").setAttribute("aria-pressed", String(video.muted));
    };

    $("#bSpeed").onclick = () => {
      state.speedIdx = (state.speedIdx + 1) % state.speeds.length;
      const s = state.speeds[state.speedIdx];
      video.playbackRate = s;
      $("#bSpeed").querySelector("span").textContent = s.toFixed(2).replace(/0$/, "") + "x";
    };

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
    video.addEventListener("playing", hideOverlay);
    video.addEventListener("canplay", hideOverlay);

    video.addEventListener("ended", () => {
      Store.markDone(state.anime.id, state.ep);
      paintEpGrid();
      if (!gotoEp(+1)) { hideOverlay(); }
    });

    video.addEventListener("error", () => {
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
    });

    // 快捷键
    document.addEventListener("keydown", (e) => {
      if (["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
      switch (e.key) {
        case " ": case "k": e.preventDefault(); togglePlay(); break;
        case "ArrowLeft":  e.preventDefault(); seekBy(-10); break;
        case "ArrowRight": e.preventDefault(); seekBy(+10); break;
        case "ArrowUp":    e.preventDefault(); video.volume = Math.min(1, video.volume + 0.1); break;
        case "ArrowDown":  e.preventDefault(); video.volume = Math.max(0, video.volume - 0.1); break;
        case "f": case "F": toggleFull(); break;
        case "m": case "M": $("#bMute").click(); break;
        case "n": case "N": gotoEp(+1); break;
        case "?": $("#kbdHint").classList.toggle("show"); break;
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
