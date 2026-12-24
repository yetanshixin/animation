/* ============================================================================
 * 首页逻辑：渲染 Hero / 继续观看 / 分类筛选 / 搜索
 * ==========================================================================*/

(() => {
  const { $, $$, esc, allAnimes, Store, debounce, ICON, coverFallback } = AH;

  const state = {
    genre: "全部",
    kind: "全部",
    query: "",
    sort: "rating",
    sortDir: "desc",
    hasContinue: false,
    hasFavs: false,
    prevFiltering: null,
  };

  /* ── 继续观看 / 已收藏 折叠 ──────────────────────────────────────── */
  // 常态默认折叠；只有用户手动点击或进入搜索/筛选状态时才折叠，不自动展开
  const folded = { continue: true, fav: true };
  const FOLD_TARGETS = {
    continue: { sec: "#continueSection", body: "#continueBody", btn: "#continueFold" },
    fav: { sec: "#favSection", body: "#favBody", btn: "#favFold" },
  };

  function setFold(key, collapsed) {
    folded[key] = !!collapsed;
    const t = FOLD_TARGETS[key];
    const body = $(t.body), btn = $(t.btn), sec = $(t.sec);
    if (body) body.hidden = folded[key];
    if (btn) btn.setAttribute("aria-expanded", String(!folded[key]));
    if (sec) sec.classList.toggle("is-folded", folded[key]);
  }

  function paintFold() {
    Object.keys(FOLD_TARGETS).forEach((key) => {
      const t = FOLD_TARGETS[key];
      const btn = $(t.btn);
      if (btn) btn.innerHTML = ICON.chev;
      const sec = $(t.sec);
      const head = sec ? sec.querySelector(".section-head") : null;
      if (head) head.onclick = (e) => {
        if (e.target.closest("a")) return;
        setFold(key, !folded[key]);
      };
      setFold(key, folded[key]);
    });
  }

  /* ── 静态注入 ─────────────────────────────────────────────────────── */
  function paintStatic() {
    const site = window.SITE_CONFIG || window.LIBRARY?.site || {};
    $("#siteTitle").textContent = site.title || "番剧馆";
    $("#logoMark").innerHTML = ICON.play;
    $("#searchIconWrap").innerHTML = ICON.search;
    $("#qClear").innerHTML = ICON.close;
    const qEl = $("#q");
    if (qEl) qEl.placeholder = "搜片名 / 拼音首字母 / 罗马音 / 制作公司 / 类型…";
    $("#btnRandom").innerHTML = ICON.rewind;

    document.title = `${site.title || "番剧馆"} · 在线追番`;

    $("#footerBrand").innerHTML = `© ${new Date().getFullYear()} ${esc(site.title || "番剧馆")}`;
    const gh = $("#footerGithub");
    gh.href = site.github || "#";
    if (!site.github) gh.style.display = "none";
    if (site.notice) {
      const n = $("#footerNotice");
      n.hidden = false;
      n.textContent = site.notice;
    }
    $("#heroPlayIco").innerHTML = ICON.play;
    $("#heroDetailIco").innerHTML = ICON.info;
    $("#heroTag").innerHTML = `${ICON.fire}<span>精选推荐</span>`;
  }

  /* ── Hero 轮播 ───────────────────────────────────────────────────── */
  const HERO_SLIDE_MS = 6500;
  const heroState = { list: [], idx: 0, timer: 0, paused: false, seq: 0 };
  const heroLayers = { cur: null, other: null };

  // 双层图片做左右滑动：一个在显示，另一个预加载下一张
  function initHeroLayers() {
    if (heroLayers.cur) return;
    const bg = document.querySelector(".hero-bg");
    const img = $("#heroImg");
    if (!bg || !img) return;
    const b = document.createElement("img");
    b.id = "heroImgB";
    b.alt = "";
    b.decoding = "async";
    bg.appendChild(b);
    heroLayers.cur = img;
    heroLayers.other = b;
  }

  function paintHeroImg(layer, a) {
    if (!heroState.list.length || a === heroState.list[0]) layer.setAttribute("fetchpriority", "high");
    layer.dataset.chain = (a.bannerChain || []).join("|");
    layer.dataset.i = "0";
    layer.onerror = () => coverFallback(layer);
    layer.src = a.banner;
    layer.alt = a.title;
  }

  function heroEnter(dir) {
    const inner = $("#heroInner");
    if (!inner) return;
    inner.classList.remove("hero-in-next", "hero-in-prev");
    void inner.offsetWidth; // 强制回流，让入场动画每次都能重放
    inner.classList.add(dir < 0 ? "hero-in-prev" : "hero-in-next");
  }

  function paintHeroBody(a) {
    $("#heroTitle").textContent = a.title;
    const meta = [
      a.year ? `${a.year}${a.season ? "·" + a.season : ""}` : "",
      a.rating ? `<span class="rating">★ ${a.rating}</span>` : "",
      `共 ${a.total} 集`,
      a.status || "",
      ...a.genres.slice(0, 3),
    ].filter(Boolean);
    $("#heroMeta").innerHTML = meta.map((m) => `<span>${m}</span>`).join('<span class="dot"></span>');
    $("#heroSummary").textContent = a.summary || "暂无简介。";
    $("#heroPlayIco").innerHTML = ICON.play;
    $("#heroDetailIco").innerHTML = ICON.info;
    $("#heroTag").innerHTML = `${ICON.fire}<span>精选推荐</span>`;

    const last = Store.lastEp(a.id) || 1;
    $("#heroPlay").href = `watch.html?id=${encodeURIComponent(a.id)}&ep=${last}`;
    $("#heroDetail").href = `watch.html?id=${encodeURIComponent(a.id)}`;
  }

  function paintHeroSlide(a, dir) {
    const d = dir || 1;
    paintHeroBody(a);
    heroEnter(d);
    paintHeroDots();

    initHeroLayers();
    const cur = heroLayers.cur;
    const next = heroLayers.other;
    if (!cur || !next) return;
    const seq = ++heroState.seq;
    paintHeroImg(next, a);
    let swapped = false;
    const swap = () => {
      if (swapped || seq !== heroState.seq) return;
      swapped = true;
      // 新图先无动画放到屏外一侧，再与旧图一起水平滑动
      next.classList.add("no-anim");
      next.classList.remove("is-active", "pos-left", "pos-right");
      next.classList.add(d < 0 ? "pos-left" : "pos-right");
      void next.offsetWidth; // 让新位置立即生效，再开启动画
      next.classList.remove("no-anim");
      cur.classList.remove("pos-left", "pos-right");
      cur.classList.add(d < 0 ? "pos-right" : "pos-left");
      next.classList.add("is-active");
      cur.classList.remove("is-active");
      requestAnimationFrame(() => {
        next.classList.remove("pos-left", "pos-right");
      });
      heroLayers.cur = next;
      heroLayers.other = cur;
    };
    // 新图解码完再滑入；加载慢时最多等 450ms，不卡住切换
    if (next.complete && next.naturalWidth) {
      swap();
    } else {
      next.addEventListener("load", swap, { once: true });
      next.addEventListener("error", swap, { once: true });
      setTimeout(swap, 450);
    }
  }

  function paintHeroDots() {
    const box = $("#heroDots");
    if (!box) return;
    box.innerHTML = heroState.list.map((a, i) =>
      `<button type="button" class="${i === heroState.idx ? "active" : ""}" data-i="${i}" aria-label="第 ${i + 1} 张：${esc(a.title)}"></button>`
    ).join("");
  }

  function heroShow(i, dir) {
    const n = heroState.list.length;
    if (!n) return;
    const prev = heroState.idx;
    const next = ((i % n) + n) % n;
    heroState.idx = next;
    paintHeroSlide(heroState.list[next], dir != null ? dir : (next >= prev ? 1 : -1));
    heroRestart();
  }

  function heroRestart() {
    clearInterval(heroState.timer);
    if (heroState.list.length > 1 && !heroState.paused) {
      heroState.timer = setInterval(() => heroShow(heroState.idx + 1, 1), HERO_SLIDE_MS);
    }
  }

  const CN_SEASON = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9, 十: 10 };

  // 同一部动画的多季归到同一个系列键，季号用于挑出第一季
  function heroSeries(a) {
    const id = String(a.id || "");
    const title = String(a.title || "");
    let season = 0;
    let titleBase = "";
    const tm = title.match(/第\s*([一二三四五六七八九十\d]+)\s*季|Season\s*(\d+)/i);
    if (tm) {
      const raw = tm[1] || tm[2];
      season = /^\d+$/.test(raw) ? Number(raw) : CN_SEASON[raw] || 0;
      titleBase = title.replace(tm[0], "").replace(/[\s·:：\-()（）]+$/g, "").trim();
    }
    let m = id.match(/^(.*?)-s(\d+)$/i);
    if (m) return { key: "id:" + m[1], idBase: m[1], titleBase, season: season || Number(m[2]) };
    if (/^.*-0$/.test(id)) {
      const base = id.slice(0, -2);
      return { key: "id:" + base, idBase: base, titleBase: titleBase || title.replace(/\s*0$/, "").trim(), season: season || 2 };
    }
    return { key: titleBase ? "t:" + titleBase : "id:" + id, idBase: "", titleBase, season: season || 1 };
  }

  function paintHero(list) {
    const hero = $("#hero");
    const infos = {};
    list.forEach((a) => { infos[a.id] = heroSeries(a); });
    // 标题带「第X季」但 id 无 -sN 的条目（如 灵能百分百 第一季），按标题基准并回对应的 id 系列
    const byTitle = {};
    list.forEach((a) => {
      const s = infos[a.id];
      if (s.idBase && s.titleBase) byTitle["t:" + s.titleBase] = s.key;
    });
    const keyOf = (a) => {
      const s = infos[a.id];
      return byTitle[s.key] || s.key;
    };
    // 多季动画只推荐第一季（季号最小、年份最早）
    const seriesFirst = {};
    list.forEach((a) => {
      const s = infos[a.id];
      const key = keyOf(a);
      const cur = seriesFirst[key];
      if (!cur || s.season < cur.season || (s.season === cur.season && (a.year || 9999) < (cur.year || 9999))) {
        seriesFirst[key] = { id: a.id, season: s.season, year: a.year || 9999 };
      }
    });
    // 轮播池：优先 featured，再补高分/高热度作品，去重后最多取 8 部
    const seen = new Set();
    const pool = [];
    const add = (a) => {
      if (!a || seen.has(a.id)) return;
      if ((seriesFirst[keyOf(a)] || {}).id !== a.id) return;
      seen.add(a.id);
      pool.push(a);
    };
    list.filter((a) => a.featured).forEach(add);
    list.slice().sort((a, b) => (b.rating || 0) - (a.rating || 0)).forEach(add);
    list.filter((a) => a.rating && a.rating >= 9).forEach(add);
    list.slice().sort((a, b) => String(a.id).localeCompare(String(b.id))).forEach(add);
    heroState.list = pool.slice(0, 8);
    if (!heroState.list.length) { hero.hidden = true; return; }
    hero.hidden = false;

    const dotBox = $("#heroDots");
    $("#heroPrev").innerHTML = ICON.arrowL;
    $("#heroNext").innerHTML = ICON.arrowR;
    $("#heroPrev").onclick = () => heroShow(heroState.idx - 1, -1);
    $("#heroNext").onclick = () => heroShow(heroState.idx + 1, 1);
    if (dotBox) {
      dotBox.onclick = (e) => {
        const b = e.target.closest("button[data-i]");
        if (!b) return;
        const i = Number(b.dataset.i);
        heroShow(i, i >= heroState.idx ? 1 : -1);
      };
    }

    const inner = $("#heroInner");
    if (inner) {
      inner.onmouseenter = () => { heroState.paused = true; clearInterval(heroState.timer); };
      inner.onmouseleave = () => { heroState.paused = false; heroRestart(); };
    }
    heroShow(0);
  }

  /* ── 筛选条 ───────────────────────────────────────────────────────── */
  /* ── 类型筛选：全部 / TV / 剧场版 ─────────────────────────────────── */
  const KINDS = [
    { key: "全部", label: "全部" },
    { key: "tv", label: "TV" },
    { key: "movie", label: "剧场版" },
  ];

  function paintKinds() {
    const box = $("#kinds");
    if (!box) return;
    box.innerHTML = KINDS
      .map((k) => `<button class="chip" type="button" data-k="${k.key}" aria-pressed="${k.key === state.kind}">${k.label}</button>`)
      .join("");
    box.onclick = (e) => {
      const c = e.target.closest(".chip");
      if (!c) return;
      state.kind = c.dataset.k;
      $$("#kinds .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
      renderList();
    };
  }

  function paintChips(list) {
    const genres = new Set();
    list.forEach((a) => a.genres.forEach((g) => genres.add(g)));
    const all = ["全部", ...Array.from(genres).sort()];
    const box = $("#chips");
    box.innerHTML = all
      .map((g) => `<button class="chip" type="button" data-g="${esc(g)}" aria-pressed="${g === state.genre}">${esc(g)}</button>`)
      .join("");
    box.onclick = (e) => {
      const c = e.target.closest(".chip");
      if (!c) return;
      state.genre = c.dataset.g;
      $$("#chips .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
      renderList();
    };
  }

  /* ── 排序方式：评分 / 上映时间 / 总时长 ───────────────────────────── */
  const SORTS = [
    { key: "rating", label: "评分" },
    { key: "year", label: "上映时间" },
    { key: "duration", label: "总时长" },
  ];

  function sortValue(a, key) {
    if (key === "rating") return a.rating != null && a.rating !== "" ? Number(a.rating) : null;
    if (key === "year") return a.year != null && a.year !== "" ? Number(a.year) : null;
    if (key === "duration") {
      const d = (window.__ANIME_DURATIONS__ || {})[a.id];
      return d != null ? Number(d) : null;
    }
    return null;
  }

  function applySort(list) {
    const key = state.sort;
    const mul = state.sortDir === "asc" ? 1 : -1;
    return list.slice().sort((a, b) => {
      const va = sortValue(a, key), vb = sortValue(b, key);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;          // 缺数据的始终排最后
      if (vb == null) return -1;
      return (va - vb) * mul;
    });
  }

  function paintSortDir() {
    const dir = $("#sortDir");
    if (!dir) return;
    const asc = state.sortDir === "asc";
    dir.innerHTML = asc ? ICON.sortAsc : ICON.sortDesc;
    const label = asc ? "当前正序，点击切换倒序" : "当前倒序，点击切换正序";
    dir.title = label;
    dir.setAttribute("aria-label", label);
  }

  function paintSort() {
    const box = $("#sortOpts");
    const dir = $("#sortDir");
    if (!box || !dir) return;
    box.innerHTML = SORTS
      .map((s) => `<button class="chip" type="button" data-s="${s.key}" aria-pressed="${s.key === state.sort}">${s.label}</button>`)
      .join("");
    box.onclick = (e) => {
      const c = e.target.closest(".chip");
      if (!c) return;
      if (state.sort === c.dataset.s) return;
      state.sort = c.dataset.s;
      $$("#sortOpts .chip").forEach((x) => x.setAttribute("aria-pressed", String(x === c)));
      setFold("continue", true);
      setFold("fav", true);
      renderList();
    };
    dir.onclick = () => {
      state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      paintSortDir();
      setFold("continue", true);
      setFold("fav", true);
      renderList();
    };
    paintSortDir();
  }

  /* ── 卡片 ─────────────────────────────────────────────────────────── */
  function card(a) {
    const ratio = Store.ratio(a.id, a.total);
    const lastEp = Store.lastEp(a.id);
    return `
      <a class="card reveal" href="watch.html?id=${encodeURIComponent(a.id)}${lastEp ? `&ep=${lastEp}` : ""}">
        <div class="poster">
          <img src="${esc(a.cover)}" data-chain="${esc((a.coverChain || []).join("|"))}" data-i="0"
               onerror="AH.coverFallback(this)" alt="${esc(a.title)} 海报" loading="lazy" decoding="async">
          ${a.year ? `<span class="badge-year">${a.year}</span>` : ""}
          ${a.rating ? `<span class="badge-rating">★ ${a.rating}</span>` : ""}
          <span class="badge-eps">${a.kind === "movie" ? "剧场版" : `${a.total} 集`}</span>
          <div class="play-hint"><span>${ICON.play}</span></div>
          ${ratio > 0 ? `<div class="watch-bar"><i style="width:${Math.round(ratio * 100)}%"></i></div>` : ""}
        </div>
        <div class="card-body">
          <div class="card-title" title="${esc(a.title)}">${esc(a.title)}</div>
          ${a.titleRomaji ? `<div class="card-sub"><span>${esc(a.titleRomaji)}</span></div>` : ""}
        </div>
      </a>`;
  }

  function skeleton(n = 12) {
    return Array.from({ length: n }, () => `
      <div class="card skeleton">
        <div class="sk-poster"><span class="shimmer"></span></div>
        <div class="sk-line"><span class="shimmer"></span></div>
        <div class="sk-line short"><span class="shimmer"></span></div>
      </div>`).join("");
  }

  /* ── 过滤逻辑 ─────────────────────────────────────────────────────── */
  let searchIdx = null;
  function getSearchIdx() {
    if (searchIdx) return searchIdx;
    const map = new Map();
    for (const row of window.__SEARCH_INDEX__ || []) map.set(row.id, row);
    searchIdx = map;
    return map;
  }
  function filtered(list) {
    const q = state.query.trim().toLowerCase();
    const idx = getSearchIdx();
    return list.filter((a) => {
      if (state.kind !== "全部" && a.kind !== state.kind) return false;
      if (state.genre !== "全部" && !a.genres.includes(state.genre)) return false;
      if (!q) return true;
      const row = idx.get(a.id);
      const hay = [
        a.title, a.titleRomaji, a.studio, a.summary, ...a.genres,
        a.series, a.cast ? (Array.isArray(a.cast) ? a.cast.join(" ") : a.cast) : "",
        row?.py, row?.ini,
      ].filter(Boolean).join(" ").toLowerCase();
      return hay.includes(q);
    });
  }

  /* ── 渲染列表 ─────────────────────────────────────────────────────── */
  function renderList() {
    const list = allAnimes();
    const out = applySort(filtered(list));
    // 搜索或任一筛选条件（类型 / TV·剧场版）不是「全部」时，自动折叠「继续观看」「已收藏」两栏（不自动展开）
    const filtering = state.query.trim().length > 0 || state.kind !== "全部" || state.genre !== "全部";
    if (filtering && state.prevFiltering !== true) {
      setFold("continue", true);
      setFold("fav", true);
    }
    state.prevFiltering = filtering;
    const cs = $("#continueSection"), fs = $("#favSection");
    if (cs) cs.hidden = !state.hasContinue;
    if (fs) fs.hidden = !state.hasFavs;
    const grid = $("#grid");
    const title = $("#listTitle");
    const count = $("#listCount");

    const kindLabel = state.kind === "movie" ? "剧场版" : state.kind === "tv" ? "TV" : "";
    const genreLabel = state.genre === "全部" ? "" : state.genre;
    title.textContent = state.query
      ? `搜索「${state.query}」`
      : (kindLabel || genreLabel ? [kindLabel, genreLabel].filter(Boolean).join(" · ") : "全部动漫");
    count.textContent = `${out.length} 部`;

    if (!out.length) {
      grid.innerHTML = `
        <div class="empty">
          <div class="ico">${ICON.search}</div>
          <h3>没有找到匹配的动漫</h3>
          <p>换个关键词，或点「全部」看看。</p>
        </div>`;
      return;
    }
    grid.innerHTML = out.map(card).join("");
    revealIn(grid);
  }

  /* ── 继续观看 ─────────────────────────────────────────────────────── */
  function renderContinue() {
    const list = allAnimes()
      .filter((a) => {
        const r = Store.ratio(a.id, a.total);
        const last = Store.lastEp(a.id);
        return last && r < 1;
      })
      // 最近看的排最前
      .sort((a, b) => Store.lastAt(b.id) - Store.lastAt(a.id));

    const sec = $("#continueSection");
    state.hasContinue = list.length > 0;
    if (!list.length) { sec.hidden = true; return; }
    sec.hidden = false;
    $("#continueCount").textContent = `${list.length} 部`;

    $("#continueGrid").innerHTML = list.map((a) => {
      const last = Store.lastEp(a.id);
      const p = Store.getPos(a.id, last);
      const pct = p && p.d ? Math.round(p.t / p.d * 100) : 0;
      return `
        <a class="card reveal" href="watch.html?id=${encodeURIComponent(a.id)}&ep=${last}">
          <div class="poster">
            <img src="${esc(a.cover)}" data-chain="${esc((a.coverChain || []).join("|"))}" data-i="0"
                 onerror="AH.coverFallback(this)" alt="" loading="lazy" decoding="async">
            <span class="badge-eps">看到第 ${last} 集</span>
            <div class="play-hint"><span>${ICON.play}</span></div>
            ${pct ? `<div class="watch-bar"><i style="width:${pct}%"></i></div>` : ""}
          </div>
          <div class="card-body">
            <div class="card-title">${esc(a.title)}</div>
            <div class="card-sub"><span>${pct ? `本集 ${pct}%` : "继续观看"}</span></div>
          </div>
        </a>`;
    }).join("");
    revealIn($("#continueGrid"));
  }

  /* ── 已收藏 ───────────────────────────────────────────────────────── */
  function renderFavs() {
    const map = new Map(allAnimes().map((a) => [a.id, a]));
    const list = Store.favIds().map((id) => map.get(id)).filter(Boolean);
    const sec = $("#favSection");
    if (!sec) return;
    state.hasFavs = list.length > 0;
    if (!list.length) { sec.hidden = true; return; }
    sec.hidden = false;
    $("#favCount").textContent = `${list.length} 部`;
    $("#favGrid").innerHTML = list.map(card).join("");
    revealIn($("#favGrid"));
  }

  /* ── 进场动画 ─────────────────────────────────────────────────────── */
  let io;
  function revealIn(root) {
    const items = Array.from(root.querySelectorAll(".reveal:not(.in)"));
    if (!("IntersectionObserver" in window)) { items.forEach((i) => i.classList.add("in")); return; }
    io ||= new IntersectionObserver((entries) => {
      entries.forEach((en, i) => {
        if (!en.isIntersecting) return;
        setTimeout(() => en.target.classList.add("in"), Math.min(i * 40, 300));
        io.unobserve(en.target);
      });
    }, { rootMargin: "60px 0px" });
    items.forEach((i) => io.observe(i));
  }

  /* ── 事件绑定 ─────────────────────────────────────────────────────── */
  function bind() {
    const box = $("#searchBox");
    const input = $("#q");

    input.addEventListener("input", debounce(() => {
      state.query = input.value;
      box.classList.toggle("has-value", !!input.value);
      renderList();
    }, 180));

    $("#qClear").onclick = () => {
      input.value = ""; state.query = "";
      box.classList.remove("has-value");
      renderList(); input.focus();
    };

    $("#btnRandom").onclick = () => {
      const list = allAnimes();
      if (!list.length) return;
      const a = list[Math.floor(Math.random() * list.length)];
      const last = Store.lastEp(a.id) || 1;
      location.href = `watch.html?id=${encodeURIComponent(a.id)}&ep=${last}`;
    };

    // 快捷键：/ 聚焦搜索
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && document.activeElement !== input) {
        e.preventDefault(); input.focus();
      }
    });
  }

  /* ── 启动 ─────────────────────────────────────────────────────────── */
  function boot() {
    const grid = $("#grid");
    grid.innerHTML = skeleton(12);            // 骨架屏 → 数据到位后替换
    paintStatic();
    const list = allAnimes();

    if (!list.length) {
      grid.innerHTML = `
        <div class="empty">
          <div class="ico">${ICON.info}</div>
          <h3>片库还是空的</h3>
          <p>在 <code>data/animes/</code> 里新建一个动漫文件，并在 <code>data/animes/index.js</code> 的列表里加一行文件名。</p>
        </div>`;
      return;
    }

    paintHero(list);
    paintKinds();
    paintChips(list);
    paintSort();
    paintFold();
    renderContinue();
    renderFavs();
    renderList();
    bind();
  }

  // 等动漫数据加载完再启动（动态加载是异步的）
  function whenReady() {
    if (window.__ANIMES_READY__) boot();
    else window.addEventListener("animeReady", boot, { once: true });
  }

  document.addEventListener("DOMContentLoaded", whenReady);
})();
