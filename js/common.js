/* ============================================================================
 * 通用层：片库标准化 + 小工具
 * 首页与播放页共用。
 * ==========================================================================*/

const AH = (() => {
  /* ── 工具 ─────────────────────────────────────────────────────────── */
  const $  = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

  const pad = (n, w) => String(n).padStart(w, "0");

  /**
   * 由 release 模板生成一集直链。
   * {ep}  原始集号   {ep2} 补零2位   {ep3} 补零3位
   *
   * 若配置了 site.proxy（Worker 代理地址），自动改写为代理 URL：
   *   https://<worker>/<tag>/<file>
   * 这样浏览器能直接播放（Releases 原链无 CORS，播不了）。
   */
  function buildUrl(release, ep) {
    if (!release || !release.file) return "";

    const file = release.file
      .replace(/\{ep3\}/g, pad(ep, 3))
      .replace(/\{ep2\}/g, pad(ep, 2))
      .replace(/\{ep\}/g, String(ep));

    const proxy = window.SITE_CONFIG?.proxy || window.LIBRARY?.site?.proxy;
    if (proxy) {
      const base = proxy.endsWith("/") ? proxy.slice(0, -1) : proxy;
      const tag = release.tag || "v1";
      return `${base}/${tag}/${file}`;
    }

    // 无代理：退回 GitHub Releases 原直链（浏览器可能播不了）
    if (!release.base) return "";
    const base = release.base.endsWith("/") ? release.base : release.base + "/";
    return base + file;
  }

  /**
   * 多源候选列表：按实测可播放率与速度从高到低返回同一集的所有地址。
   *
   * 实测（浏览器 <video> 真实起播，各测多轮）：
   *   Netlify 自建代理  3~4.6 MB/s  ← 默认第一源（出口抖动由函数内 8s 超时+重试兜底）
   *   gh-proxy.org      约 3 秒起播，但速度抖动极大（1KB/s ~ 1.1MB/s）
   *   gh-proxy.com      时快时慢（5~25s）
   *   ghfast.top        能播但冷启动 ~30s
   *   ghproxy.net       能播但冷启动 ~26s
   *   ghproxy.cc / gh.llkk.cc / moeyy / ghps / ghproxy.cn / gh-proxy.top / ghp.ci
   *                     → 全部 error 4（浏览器拒播），真死，不收录
   *
   * 说明：浏览器无法对同一域名换 IP（证书只签 *.pages.dev），只能换"源"。
   * 注意 ghfast/ghproxy.net 无 CORS 头，换源测速会显示"—"，但不影响播放。
   */
  // Netlify Edge Function 自建代理（零搬运，转发 GitHub Releases）
  const NETLIFY_PROXY = "https://anime-proxy-backup.netlify.app";

  const GH_PROXIES = [
    "https://gh-proxy.org/",
    "https://gh-proxy.com/",
  ];
  // 冷启动慢但能播的反代：排列表后部作备用
  const GH_PROXIES_SLOW = [
    "https://ghfast.top/",
    "https://ghproxy.net/",
  ];

  function buildSources(release, ep) {
    if (!release || !release.file) return [];
    const file = release.file
      .replace(/\{ep3\}/g, pad(ep, 3))
      .replace(/\{ep2\}/g, pad(ep, 2))
      .replace(/\{ep\}/g, String(ep));
    const tag = release.tag || "v1";
    const origin = `https://github.com/yetanshixin/animation/releases/download/${tag}/${file}`;

    const out = [];

    // 1) 自建 mirrors（site.js 里配，国内可达的自建源最优先）
    const extra = window.SITE_CONFIG?.mirrors;
    if (Array.isArray(extra)) {
      extra.forEach((m) => {
        if (typeof m === "string" && m.trim()) {
          const b = m.endsWith("/") ? m : m + "/";
          out.push(b + origin);
        }
      });
    }

    // 2) Netlify 自建代理（实测 3~4.6 MB/s，出口抖动已由函数内重试兜底）
    out.push(`${NETLIFY_PROXY}/${tag}/${file}`);

    // 3) GitHub 反代：gh-proxy 双入口（兜底）
    GH_PROXIES.forEach((p) => out.push(p + origin));

    // 4) 自建 pages.dev 代理（境内慢，作备用）
    const proxy = window.SITE_CONFIG?.proxy || window.LIBRARY?.site?.proxy;
    if (proxy) {
      const base = proxy.endsWith("/") ? proxy.slice(0, -1) : proxy;
      out.push(`${base}/${tag}/${file}`);
    }

    // 5) 冷启动慢但能播的反代（备用）
    GH_PROXIES_SLOW.forEach((p) => out.push(p + origin));

    // 6) Releases 原链（浏览器常不认 octet-stream，最后兜底）
    if (release.base) {
      const b = release.base.endsWith("/") ? release.base : release.base + "/";
      out.push(b + file);
    }

    return [...new Set(out)];
  }

  /**
   * 把 library.js 里一条 anime 标准化成页面可用的结构：
   * { ...原字段, episodes: [{ep,title,url}], total, watched() }
   */
  const PLACEHOLDER = "assets/cover/placeholder.svg";
  const COVER_EXTS = ["jpg", "jpeg", "png", "webp"];

  /**
   * 封面约定：把图片放进 assets/cover/，文件名 = 动漫 id 即可自动当封面。
   *   assets/cover/<id>.jpg / .png / .webp   → 海报
   *   assets/cover/<id>-banner.jpg ...       → 首页大图（没有则退回海报）
   * 显式写了 cover / banner 字段则以字段为准。
   */
  function buildCoverChain(anime) {
    const id = anime.id;
    const byId = (suffix) => COVER_EXTS.map((ext) => `assets/cover/${id}${suffix}.${ext}`);

    // 海报：显式 > <id>.ext > 占位
    let cover = anime.cover ? [anime.cover] : byId("");
    cover = cover.concat(PLACEHOLDER);

    // 大图：显式 banner > 显式 cover > <id>-banner.ext > 海报链
    let banner;
    if (anime.banner) banner = [anime.banner];
    else if (anime.cover) banner = [anime.cover];
    else banner = byId("-banner");
    banner = banner.concat(cover);

    return {
      cover: cover[0],
      banner: banner[0],
      coverChain: [...new Set(cover)],
      bannerChain: [...new Set(banner)],
    };
  }

  /** img 加载失败时，沿候选链换下一张；全部失败则用占位图 */
  function coverFallback(img) {
    const chain = (img.dataset.chain || "").split("|").filter(Boolean);
    const i = parseInt(img.dataset.i || "0", 10);
    if (i + 1 < chain.length) {
      img.dataset.i = String(i + 1);
      img.src = chain[i + 1];
    } else {
      img.onerror = null;
      if (img.src.indexOf(PLACEHOLDER) === -1) img.src = PLACEHOLDER;
    }
  }

  function normalize(anime) {
    let episodes = [];

    if (Array.isArray(anime.episodes) && anime.episodes.length) {
      // 显式列表
      episodes = anime.episodes.map((e, i) => {
        const ep = e.ep ?? i + 1;
        return {
          ep,
          title: e.title || `第 ${ep} 集`,
          url: e.url || buildUrl(anime.release, ep),
          sources: e.url ? [e.url] : buildSources(anime.release, ep),
          sub: e.sub || "",
        };
      });
    } else {
      // 由 episodeCount 生成
      const n = Math.max(1, Number(anime.episodeCount) || 0);
      const titles = anime.episodeTitles || {};
      episodes = Array.from({ length: n }, (_, i) => {
        const ep = i + 1;
        return {
          ep,
          title: titles[ep] || titles[String(ep)] || `第 ${ep} 集`,
          url: buildUrl(anime.release, ep),
          sources: buildSources(anime.release, ep),
          sub: "",
        };
      });
    }

    // 字幕：显式 subtitles 字段优先；否则由 Subs 清单决定（见下方 Subs 模块）
    const explicit = anime.subtitles;
    const n = episodes.length;
    episodes.forEach((e) => {
      if (e.sub) return;
      if (explicit) {
        if (typeof explicit === "string") e.sub = explicit;
        else if (Array.isArray(explicit)) e.sub = explicit[e.ep - 1] || "";
        else if (explicit[e.ep]) e.sub = explicit[e.ep];
        return;
      }
      e.sub = "";   // 交给 Subs.resolve() 按清单补
    });

    const covers = buildCoverChain(anime);

    return {
      ...anime,
      genres: anime.genres || [],
      episodes,
      total: episodes.length,
      // 类型：单集=剧场版，多集=TV。也可在动漫文件里显式写 kind: "movie" / "tv"
      kind: anime.kind || (episodes.length > 1 ? "tv" : "movie"),
      cover: covers.cover,
      banner: covers.banner,
      coverChain: covers.coverChain,
      bannerChain: covers.bannerChain,
    };
  }

  function allAnimes() {
    const src = (window.__ANIMES__ && window.__ANIMES__.length)
      ? window.__ANIMES__
      : (window.LIBRARY?.animes || []);
    return src.map(normalize);
  }

  function findAnime(id) {
    const src = (window.__ANIMES__ && window.__ANIMES__.length)
      ? window.__ANIMES__
      : (window.LIBRARY?.animes || []);
    const raw = src.find((a) => a.id === id);
    return raw ? normalize(raw) : null;
  }

  /* ── 字幕清单 ─────────────────────────────────────────────────────── */
  /**
   * 字幕清单 assets/subs/index.json
   * 值可以是：
   *   "xxx.vtt"                                    单条字幕
   *   { "1": "xxx-ep001.vtt", ... }                多集
   *   [ {src, label, lang}, ... ]                  多语言（同一集多条）
   */
  const Subs = {
    _map: null,
    _loading: null,
    load() {
      if (this._map) return Promise.resolve(this._map);
      if (this._loading) return this._loading;
      this._loading = fetch("assets/subs/index.json", { cache: "no-cache" })
        .then((r) => (r.ok ? r.json() : {}))
        .catch(() => ({}))
        .then((m) => { this._map = m || {}; return this._map; });
      return this._loading;
    },
    /** 取某部某集的字幕列表：[{src,label,lang}]，无则空数组 */
    listFor(animeId, ep) {
      const m = this._map;
      if (!m) return [];
      let v = m[animeId];
      if (!v) return [];
      // 多集：取对应集
      if (!Array.isArray(v) && typeof v === "object") {
        v = v[ep] || v[String(ep)] || v["_single"] || "";
      }
      if (!v) return [];
      const arr = Array.isArray(v) ? v : [{ src: v }];
      return arr.map((x) => {
        const o = typeof x === "string" ? { src: x } : x;
        const src = o.src || "";
        return {
          src: src.startsWith("assets/") || src.startsWith("http") ? src : `assets/subs/${src}`,
          label: o.label || "中文",
          lang: o.lang || "zh",
        };
      }).filter((o) => o.src);
    },
  };

  /* ── 本地进度存储 ─────────────────────────────────────────────────── */
  const Store = {
    key: "animehub:watched:v1",
    _read() {
      try { return JSON.parse(localStorage.getItem(this.key)) || {}; }
      catch { return {}; }
    },
    _write(obj) {
      try { localStorage.setItem(this.key, JSON.stringify(obj)); } catch {}
    },
    /** 记录某集看到的位置（秒） */
    setPos(animeId, ep, seconds, duration) {
      const all = this._read();
      all[animeId] ||= {};
      all[animeId][ep] = { t: Math.floor(seconds), d: Math.floor(duration || 0), at: Date.now() };
      this._write(all);
    },
    getPos(animeId, ep) {
      return this._read()[animeId]?.[ep] || null;
    },
    /** 标记已看完 */
    markDone(animeId, ep) {
      const all = this._read();
      all[animeId] ||= {};
      const cur = all[animeId][ep] || {};
      all[animeId][ep] = { ...cur, done: true, at: Date.now() };
      this._write(all);
    },
    isDone(animeId, ep) {
      return !!this._read()[animeId]?.[ep]?.done;
    },
    /** 看过比例 0..1 */
    ratio(animeId, total) {
      const all = this._read()[animeId] || {};
      let seen = 0;
      for (let i = 1; i <= total; i++) if (all[i]?.done) seen++;
      return total ? seen / total : 0;
    },
    lastEp(animeId) {
      const all = this._read()[animeId];
      if (!all) return null;
      const nums = Object.keys(all).map(Number).filter((n) => all[n]);
      if (!nums.length) return null;
      // 优先返回"未看完且最靠后"的一集
      const unfinished = nums.filter((n) => !all[n].done).sort((a, b) => b - a);
      return unfinished[0] ?? Math.max(...nums);
    },
    /** 某部最近一次观看的时间戳（毫秒），没有则 0 */
    lastAt(animeId) {
      const all = this._read()[animeId];
      if (!all) return 0;
      let max = 0;
      for (const k of Object.keys(all)) {
        const at = all[k]?.at || 0;
        if (at > max) max = at;
      }
      return max;
    },
    clear() { this._write({}); },

    /* ── 收藏 ───────────────────────────────────────────────────────── */
    favKey: "animehub:favs:v1",
    _readFavs() {
      try { return JSON.parse(localStorage.getItem(this.favKey)) || {}; }
      catch { return {}; }
    },
    _writeFavs(obj) {
      try { localStorage.setItem(this.favKey, JSON.stringify(obj)); } catch {}
    },
    isFav(animeId) { return !!this._readFavs()[animeId]; },
    /** 切换收藏状态，返回切换后是否已收藏 */
    toggleFav(animeId) {
      const all = this._readFavs();
      const on = !all[animeId];
      if (on) all[animeId] = Date.now(); else delete all[animeId];
      this._writeFavs(all);
      return on;
    },
    /** 已收藏的动漫 id，最近收藏的排前面 */
    favIds() {
      const all = this._readFavs();
      return Object.keys(all).sort((a, b) => (all[b] || 0) - (all[a] || 0));
    },
  };

  /* ── DOM 小工具 ───────────────────────────────────────────────────── */
  const el = (tag, cls, html) => {
    const d = document.createElement(tag);
    if (cls) d.className = cls;
    if (html != null) d.innerHTML = html;
    return d;
  };

  const fmtTime = (s) => {
    if (!isFinite(s) || s < 0) s = 0;
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = Math.floor(s % 60);
    return h
      ? `${h}:${pad(m, 2)}:${pad(sec, 2)}`
      : `${m}:${pad(sec, 2)}`;
  };

  const debounce = (fn, ms = 220) => {
    let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
  };

  /* ── 图标（内联 SVG，无依赖）─────────────────────────────────────── */
  const ICON = {
    play:  '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.14v13.72a1 1 0 0 0 1.54.84l10.3-6.86a1 1 0 0 0 0-1.68L9.54 4.3A1 1 0 0 0 8 5.14z"/></svg>',
    search:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
    arrowL:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg>',
    arrowR:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg>',
    prev:  '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M17 6a1 1 0 0 0-1 1v10a1 1 0 0 0 2 0V7a1 1 0 0 0-1-1zm-3 .14v10.28a1 1 0 0 1-1.54.84l-8.3-5.14a1 1 0 0 1 0-1.68L13.46 6.3A1 1 0 0 1 14 6.14z"/></svg>',
    next:  '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 6a1 1 0 0 1 1 1v10a1 1 0 0 1-2 0V7a1 1 0 0 1 1-1zm3 .86v10.28a1 1 0 0 0 1.54.84l8.3-5.14a1 1 0 0 0 0-1.68L11.54 5.3A1 1 0 0 0 10 6.14z"/></svg>',
    back10:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4a8 8 0 1 1-7.4 5"/><path d="M3 4v4h4"/><text x="12" y="16" font-size="8" fill="currentColor" stroke="none" text-anchor="middle">10</text></svg>',
    fwd10: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M13 4a8 8 0 1 0 7.4 5"/><path d="M21 4v4h-4"/><text x="12" y="16" font-size="8" fill="currentColor" stroke="none" text-anchor="middle">10</text></svg>',
    vol:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H3v6h3l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 5.5a9 9 0 0 1 0 13"/></svg>',
    mute:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H3v6h3l5 4V5z"/><path d="M17 9l4 6M21 9l-4 6"/></svg>',
    full:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>',
    exitFull:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>',
    speed: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M12 20a8 8 0 1 0-8-8"/><path d="m12 12 4-3"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/></svg>',
    rewind:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v4h4"/></svg>',
    ext:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6"/><path d="M20 4 10 14"/><path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/></svg>',
    warn:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17.5v.01"/></svg>',
    star:  '<svg viewBox="0 0 24 24" fill="currentColor"><path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17.9 7.6 20.9l1-6.1-4.4-4.3 6.1-.9L12 3z"/></svg>',
    starO: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17.9 7.6 20.9l1-6.1-4.4-4.3 6.1-.9L12 3z"/></svg>',
    sortAsc:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 20V4"/><path d="m3 8 4-4 4 4"/><path d="M13 6h4M13 11h6M13 16h8"/></svg>',
    sortDesc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4v16"/><path d="m3 16 4 4 4-4"/><path d="M13 6h8M13 11h6M13 16h4"/></svg>',
    chev:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>',
    fire:  '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2s5 4 5 9a5 5 0 0 1-10 0c0-1.6.6-3 1.5-4.2C9.8 5.3 12 2 12 2z"/><path d="M12 22a6 6 0 0 0 6-6c0-2-1-3.5-2.3-4.7A6.5 6.5 0 0 1 12 22z" opacity=".55"/></svg>',
    grid:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    info:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.01"/></svg>',
    sub:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M7 12.5h4M13 12.5h4M7 16h7"/></svg>',
    gear:  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.03 1.56V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 8.9 19.3a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.56-1.03H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.7 8.9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1.03-1.56V3a2 2 0 1 1 4 0v.09A1.7 1.7 0 0 0 15.1 4.7a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9v.09A1.7 1.7 0 0 0 20.96 10H21a2 2 0 1 1 0 4h-.09A1.7 1.7 0 0 0 19.4 15z"/></svg>',
  };

  return { $, $$, esc, pad, buildUrl, buildSources, normalize, allAnimes, findAnime, coverFallback, Store, Subs, el, fmtTime, debounce, ICON };
})();
