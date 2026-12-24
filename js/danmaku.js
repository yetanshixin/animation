/* ============================================================================
 * 弹幕模块（自绘，叠加在 .video-box 上，与 video.currentTime 同步）
 *   数据源：
 *     1) 静态只读  assets/danmaku/<id>/<ep>.json   （同源，和字幕同一链路）
 *     2) 本地发送  localStorage animehub:danmaku:v1:<id>:<ep>
 *     3) 可选共享  <site.danmaku.endpoint>/<id>/<ep>（边缘函数，GET/POST）
 *   条目格式：[{ t: 12.3, text: "233", mode: 0, color: "#fff" }]
 *            或 [12.3, "233"]；mode 0=滚动 1=顶部 2=底部
 *   监听 window 事件 "ah:episode" { detail: { id, ep } } 自动换集
 * ==========================================================================*/
(() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CFG = () => window.SITE_CONFIG?.danmaku || {};
  const SET_KEY = "animehub:dm:settings:v1";
  const LOCAL_PREFIX = "animehub:danmaku:v1:";
  const SPEED_PX = 110; // 基准速度 px/s

  const readSet = () => {
    let s = {};
    try { s = JSON.parse(localStorage.getItem(SET_KEY)) || {}; } catch {}
    const c = CFG();
    return {
      on: s.on !== false,
      opacity: s.opacity ?? c.opacity ?? 85,
      fontSize: s.fontSize ?? c.fontSize ?? 22,
      speed: s.speed ?? c.speed ?? 1,
      block: s.block ?? "",
    };
  };
  let settings = readSet();
  const saveSet = () => { try { localStorage.setItem(SET_KEY, JSON.stringify(settings)); } catch {} };

  const TOKEN_KEY = "animehub:dm:token:v1";
  function getToken() {
    let tk = "";
    try { tk = localStorage.getItem(TOKEN_KEY) || ""; } catch {}
    if (!tk) {
      tk = (crypto.randomUUID ? crypto.randomUUID() : (Date.now().toString(36) + Math.random().toString(36).slice(2)))
        .replace(/-/g, "").slice(0, 24);
      try { localStorage.setItem(TOKEN_KEY, tk); } catch {}
    }
    return tk;
  }
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : (Date.now().toString(36) + Math.random().toString(36).slice(2))).replace(/-/g, "").slice(0, 16);

  const localKey = (id, ep) => `${LOCAL_PREFIX}${id}:${ep}`;
  const readLocal = (id, ep) => {
    try { return JSON.parse(localStorage.getItem(localKey(id, ep))) || []; } catch { return []; }
  };
  const writeLocal = (id, ep, arr) => {
    try { localStorage.setItem(localKey(id, ep), JSON.stringify(arr)); } catch {}
  };

  /** 统一成内部格式 */
  function normItems(raw) {
    if (!Array.isArray(raw)) return [];
    const out = [];
    for (const x of raw) {
      if (Array.isArray(x)) {
        const t = Number(x[0]);
        if (isFinite(t) && x[1]) out.push({ t, text: String(x[1]), mode: 0, color: "#fff" });
      } else if (x && x.text) {
        const t = Number(x.t ?? x.time);
        if (isFinite(t)) out.push({
          t, text: String(x.text), mode: Number(x.mode) || 0, color: x.color || "#fff",
          ...(x.id ? { id: String(x.id) } : {}), ...(x.token ? { token: String(x.token) } : {}),
        });
      }
    }
    return out;
  }

  /** 去重键：同时间（0.1s）+ 同文本 + 同模式 + 同颜色 */
  const itemKey = (x) => `${Math.round(Number(x.t) * 10)}|${x.text}|${Number(x.mode) || 0}|${String(x.color || "").toLowerCase()}`;
  /** 合并去重：后面的来源覆盖前面的（优先级 static < edge < local） */
  function mergeItems(...lists) {
    const map = new Map();
    for (const arr of lists) {
      for (const x of arr || []) map.set(itemKey(x), x);
    }
    return [...map.values()].sort((a, b) => a.t - b.t);
  }

  function create() {
    const video = document.querySelector("#video");
    const box = document.querySelector(".video-box");
    if (!video || !box) return;

    const layer = document.querySelector("#dmLayer") || (() => {
      const el = document.createElement("div");
      el.className = "dm-layer";
      el.id = "dmLayer";
      box.appendChild(el);
      return el;
    })();
    layer.classList.add("dm-layer");
    layer.hidden = false;

    const panel = document.createElement("div");
    panel.className = "dm-panel";
    panel.id = "dmPanel";
    panel.hidden = true;
    box.appendChild(panel);

    // 控制栏：音量 → 弹幕开关-弹幕设置 → 字幕开关-字幕设置 → 倍速 → 画中画 → 全屏
    const tools = box.closest(".player-shell")?.querySelector(".ctrl-tools");
    let btn = null;
    if (tools) {
      const wrap = document.createElement("span");
      wrap.className = "dm-pick";
      wrap.id = "dmPick";
      wrap.innerHTML = `<button class="sub-btn dm-toggle" type="button" id="bDm" title="弹幕开关">
          <span class="dm-ico">弹</span><span class="dm-lab">开启</span></button>
        <button class="sub-btn sub-gear dm-gear" type="button" id="bDmGear" title="弹幕设置">${(typeof AH !== "undefined" && AH.ICON && AH.ICON.gear) || "<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><circle cx=\"12\" cy=\"12\" r=\"3.2\"/><path d=\"M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.03 1.56V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 8.9 19.3a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.56-1.03H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.7 8.9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1.03-1.56V3a2 2 0 1 1 4 0v.09A1.7 1.7 0 0 0 15.1 4.7a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9v.09A1.7 1.7 0 0 0 20.96 10H21a2 2 0 1 1 0 4h-.09A1.7 1.7 0 0 0 19.4 15z\"/></svg>"}</button>`;
      // 放到字幕按钮前面（即音量之后）
      const subPick = tools.querySelector("#subPick");
      if (subPick && subPick.parentNode === tools) tools.insertBefore(wrap, subPick);
      else tools.appendChild(wrap);
      btn = wrap.querySelector("#bDm");
      const gear = wrap.querySelector("#bDmGear");
      btn.onclick = (e) => { e.stopPropagation(); settings.on = !settings.on; saveSet(); apply(); syncBtn(); };
      btn.addEventListener("contextmenu", (e) => { e.preventDefault(); togglePanel(); });
      gear.onclick = (e) => { e.stopPropagation(); togglePanel(); };
      btn._sync = () => {
        btn.classList.toggle("off", !settings.on);
        btn.setAttribute("aria-pressed", String(settings.on));
        const lab = btn.querySelector(".dm-lab");
        if (lab) lab.textContent = settings.on ? "开启" : "关闭";
        gear.classList.toggle("off", !settings.on);
      };
      layer._btn = btn;
      layer._gear = gear;
      layer._wrap = wrap;
    }

    let curId = "", curEp = 0;
    let lastStatus = "";
    let items = [];
    let lastT = 0;
    let raf = 0;
    let lanes = [];
    let active = [];

    function syncBtn() { layer._btn?._sync?.(); }

    function applyStyle() {
      layer.style.opacity = settings.on ? String(settings.opacity / 100) : "0";
      layer.style.display = settings.on ? "" : "none";
    }

    function blocked(text) {
      const words = settings.block.split(/[,，\s]+/).filter(Boolean);
      return words.some((w) => text.includes(w));
    }

    function laneCount() {
      const h = layer.clientHeight || 1;
      return Math.max(1, Math.floor(h / (settings.fontSize * 1.45)));
    }

    function pickLane(mode, t, width) {
      const n = laneCount();
      const dur = Math.min(6, (width + (layer.clientWidth || 800)) / (SPEED_PX * settings.speed));
      if (mode !== 0) {
        // 顶部/底部：找 4 秒内没被占用的槽
        for (let i = 0; i < n; i++) {
          const idx = mode === 1 ? i : n - 1 - i;
          if ((lanes[idx] || 0) <= t) { lanes[idx] = t + 4; return idx; }
        }
        return mode === 1 ? 0 : n - 1;
      }
      let best = 0, bestFree = Infinity;
      for (let i = 0; i < n; i++) {
        const free = lanes[i] || 0;
        if (free <= t) { lanes[i] = t + dur; return i; }
        if (free < bestFree) { bestFree = free; best = i; }
      }
      lanes[best] = t + dur;
      return best;
    }

    function spawn(it, t) {
      const el = document.createElement("span");
      el.className = "dm-item dm-m" + it.mode;
      el.textContent = it.text;
      el.style.color = it.color;
      el.style.fontSize = settings.fontSize + "px";
      layer.appendChild(el);
      const w = el.offsetWidth || 120;
      const lane = pickLane(it.mode, t, w);
      const h = settings.fontSize * 1.45;
      const dur = Math.min(6, (w + (layer.clientWidth || 800)) / (SPEED_PX * settings.speed));
      if (it.mode === 0) {
        el.style.top = Math.round(lane * h) + "px";
        el.style.left = "0";
        el.style.transform = `translateX(${layer.clientWidth}px)`;
      } else {
        const n = laneCount();
        const l = it.mode === 1 ? lane : (n - 1 - lane);
        el.style.top = Math.round(l * h) + "px";
        el.style.left = "50%";
        el.style.transform = "translateX(-50%)";
      }
      active.push({ el, it, w, dur, t0: t, lane });
    }

    function clearLayer() {
      active.forEach((a) => a.el.remove());
      active = [];
      lanes = [];
    }

    function frame() {
      raf = 0;
      const t = video.currentTime || 0;
      const seeked = t < lastT - 0.5 || t > lastT + 1.5;
      if (seeked) { clearLayer(); }
      const dt = t - lastT;
      // 新进入时间窗的弹幕
      if (settings.on && items.length) {
        const from = seeked ? -1 : lastT;
        const to = t;
        for (const it of items) {
          if (it.t > from && it.t <= to + 0.05 && it.t >= t - 0.05) {
            if (!blocked(it.text)) spawn(it, t);
          }
        }
      }
      // 推进已有弹幕
      const lw = layer.clientWidth || 0;
      for (let i = active.length - 1; i >= 0; i--) {
        const a = active[i];
        const p = (t - a.t0) / a.dur;
        if (a.it.mode === 0) {
          if (p >= 1) { a.el.remove(); active.splice(i, 1); continue; }
          a.el.style.transform = `translateX(${Math.round(lw - p * (lw + a.w))}px)`;
        } else if (t - a.t0 > 4) {
          a.el.remove(); active.splice(i, 1);
        }
      }
      lastT = t;
      if (!video.paused && !video.ended) raf = requestAnimationFrame(frame);
    }

    function kick() {
      lastT = video.currentTime || 0;
      if (!raf) raf = requestAnimationFrame(frame);
    }

    function apply() {
      applyStyle();
      clearLayer();
      lastT = Math.max(0, (video.currentTime || 0) - 0.05);
      kick();
    }

    async function fetchStatic(id, ep) {
      const cands = [`assets/danmaku/${id}/${ep}.json`, `assets/danmaku/${id}.json`];
      for (const u of cands) {
        try {
          const r = await fetch(u, { cache: "no-cache" });
          if (r.ok) return normItems(await r.json());
        } catch {}
      }
      return [];
    }

    async function fetchEdge(id, ep) {
      const c = CFG();
      if (c.provider !== "edge" || !c.endpoint) return [];
      try {
        const r = await fetch(`${c.endpoint.replace(/\/$/, "")}/${encodeURIComponent(id)}/${ep}`, { cache: "no-cache" });
        if (r.ok) return normItems(await r.json());
      } catch {}
      return [];
    }

    let loadSeq = 0;
    async function load(id, ep) {
      curId = id; curEp = ep;
      const seq = ++loadSeq;
      const [st, ed] = await Promise.all([fetchStatic(id, ep), fetchEdge(id, ep)]);
      if (seq !== loadSeq) return;
      const loc = readLocal(id, ep);
      items = mergeItems(st, ed, loc);
      edgeSeen = { id, ep, n: ed.length };
      clearLayer();
      lastT = Math.max(0, (video.currentTime || 0) - 0.05);
      kick();
      startPoll();
    }

    // 静默拉取共享弹幕：只追加新出现的条目（去重），不打断当前画面
    let pollTimer = 0;
    let edgeSeen = { id: "", ep: 0, n: 0 };
    async function pollEdge() {
      const c = CFG();
      if (!curId || c.provider !== "edge" || !c.endpoint) return;
      const ed = await fetchEdge(curId, curEp);
      const hasNew = ed.length > (edgeSeen.id === curId && edgeSeen.ep === curEp ? edgeSeen.n : 0);
      if (hasNew) items = mergeItems(items, ed);
      edgeSeen = { id: curId, ep: curEp, n: Math.max(edgeSeen.id === curId && edgeSeen.ep === curEp ? edgeSeen.n : 0, ed.length) };
    }
    function startPoll() {
      clearInterval(pollTimer);
      pollTimer = setInterval(() => { if (!document.hidden) pollEdge(); }, 20000);
    }

    async function send(text, mode = 0, color = "#fff") {
      const t = Math.round((video.currentTime || 0) * 10) / 10;
      const it = { t, text, mode, color, id: uid(), token: getToken() };
      if (!curId) return { shared: false };
      // 先存本地：即使共享接口失败，自己也能看到
      const loc = readLocal(curId, curEp);
      loc.push(it);
      writeLocal(curId, curEp, loc);
      items = mergeItems(items, [it]);
      // 自动提交到共享接口（provider=edge）
      const c = CFG();
      if (c.provider === "edge" && c.endpoint) {
        try {
          const r = await fetch(`${c.endpoint.replace(/\/$/, "")}/${encodeURIComponent(curId)}/${curEp}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(it),
          });
          if (!r.ok) throw new Error("HTTP " + r.status);
          if (edgeSeen.id === curId && edgeSeen.ep === curEp) edgeSeen.n += 1;
          // 已提交共享：从本地存储移除，避免线上+本地两份重复
          const rest = readLocal(curId, curEp).filter((x) => itemKey(x) !== itemKey(it));
          writeLocal(curId, curEp, rest);
          items = mergeItems(items);
          return { shared: true, id: it.id };
        } catch (e) {
          return { shared: false, error: String(e.message || e), id: it.id };
        }
      }
      return { shared: false, local: true };
    }

    /* ── 设置面板 ── */
    function paintPanel() {
      const locN = curId ? readLocal(curId, curEp).length : 0;
      panel.innerHTML = `
        <div class="dm-head"><b>弹幕设置</b>
          <button type="button" class="dm-close" id="dmClose">×</button></div>
        <label class="dm-switch"><input type="checkbox" id="dmOn" ${settings.on ? "checked" : ""}> 显示弹幕</label>
        <div class="dm-row"><span>不透明度</span><input type="range" id="dmOp" min="20" max="100" value="${settings.opacity}"><i id="dmOpV">${settings.opacity}</i></div>
        <div class="dm-row"><span>字号</span><input type="range" id="dmFs" min="14" max="44" value="${settings.fontSize}"><i id="dmFsV">${settings.fontSize}</i></div>
        <div class="dm-row"><span>速度</span><input type="range" id="dmSp" min="0.5" max="2" step="0.1" value="${settings.speed}"><i id="dmSpV">${settings.speed}x</i></div>
        <div class="dm-row"><span>屏蔽词</span><input type="text" id="dmBlock" placeholder="逗号分隔" value="${String(settings.block).replace(/"/g, "&quot;")}"></div>
        <div class="dm-send">
          <input type="text" id="dmText" maxlength="60" placeholder="发一条弹幕（Enter 发送）">
          <select id="dmMode"><option value="0">滚动</option><option value="1">顶部</option><option value="2">底部</option></select>
          <input type="color" id="dmColor" value="#ffffff" title="弹幕颜色">
          <button type="button" id="dmSend">发送</button>
        </div>
        <div class="dm-mine" id="dmMine"></div>
        <div class="dm-foot">本集本地弹幕 ${locN} 条 · <button type="button" id="dmExport" class="dm-link">导出我的弹幕</button><span id="dmStatus">${lastStatus}</span></div>`;

      panel.querySelector("#dmClose").onclick = (e) => { e.stopPropagation(); togglePanel(false); };
      // 打开时面板位置与字幕设置面板一致（由 CSS 定位）
      panel.querySelector("#dmOn").onchange = (e) => { settings.on = e.target.checked; saveSet(); apply(); syncBtn(); };
      const bindRange = (id, key, vid, fmt) => {
        const el = panel.querySelector(id), v = panel.querySelector(vid);
        el.oninput = () => { settings[key] = Number(el.value); v.textContent = fmt(el.value); saveSet(); apply(); };
      };
      bindRange("#dmOp", "opacity", "#dmOpV", (x) => x);
      bindRange("#dmFs", "fontSize", "#dmFsV", (x) => x);
      bindRange("#dmSp", "speed", "#dmSpV", (x) => x + "x");
      panel.querySelector("#dmBlock").oninput = (e) => { settings.block = e.target.value; saveSet(); };
      const doSend = async () => {
        const inp = panel.querySelector("#dmText");
        const txt = inp.value.trim();
        if (!txt) return;
        const mode = Number(panel.querySelector("#dmMode").value);
        const color = panel.querySelector("#dmColor").value || "#ffffff";
        inp.value = "";
        const res = await send(txt, mode, color);
        lastStatus = res.shared ? " · 已提交共享，其他用户刷新可见"
          : res.local ? " · 仅本地（未配置共享接口）"
          : " · 共享提交失败（已存本地）";
        if (!panel.hidden) paintPanel();
        const inp2 = panel.querySelector("#dmText");
        if (inp2) inp2.focus();
      };
      panel.querySelector("#dmSend").onclick = doSend;
      panel.querySelector("#dmText").onkeydown = (e) => { if (e.key === "Enter") doSend(); };
      const refreshFoot = () => {
        const f = panel.querySelector(".dm-foot");
        if (f && curId) {
          const n = readLocal(curId, curEp).length;
          f.firstChild.textContent = `本集本地弹幕 ${n} 条 · `;
        }
      };
      // 我的弹幕（本地 + 共享里自己发的）可删除
      const paintMine = () => {
        const box = panel.querySelector("#dmMine");
        if (!box || !curId) return;
        const tk = getToken();
        const mine = items.filter((x) => x.token === tk || readLocal(curId, curEp).some((l) => itemKey(l) === itemKey(x)));
        if (!mine.length) { box.innerHTML = `<div class="dm-mine-head">我的弹幕（0）</div>`; return; }
        box.innerHTML = `<div class="dm-mine-head">我的弹幕（${mine.length}）</div>` +
          mine.slice(0, 30).map((x, i) => `
            <div class="dm-mine-row" data-mi="${i}">
              <span class="dm-mine-t">${Math.floor(x.t / 60)}:${String(Math.floor(x.t % 60)).padStart(2, "0")}</span>
              <span class="dm-mine-x">${esc(x.text)}</span>
              <button type="button" class="dm-del" data-del="${i}" title="删除">删除</button>
            </div>`).join("");
        box._mine = mine;
        box.querySelectorAll("[data-del]").forEach((b) => {
          b.onclick = async (e) => {
            e.stopPropagation();
            const it = box._mine[Number(b.dataset.del)];
            if (!it) return;
            b.disabled = true; b.textContent = "…";
            const r = await removeItem(it);
            lastStatus = r.shared ? " · 已删除（本地+共享）"
              : r.local ? " · 已删除（本地）"
              : r.isMine ? " · 共享删除失败" : " · 已从本页移除";
            if (!panel.hidden) paintPanel();
          };
        });
      };
      paintMine();

      panel.querySelector("#dmExport").onclick = () => {
        const data = readLocal(curId, curEp);
        const blob = new Blob([JSON.stringify(data, null, 1)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${curId}-ep${curEp}-danmaku.json`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      };
    }

    // 删除一条弹幕：本地直接删；共享带 id+token 通知 edge
    async function removeItem(it) {
      const key = itemKey(it);
      const isMine = it.token && it.token === getToken();
      // 本地
      const loc = readLocal(curId, curEp);
      const rest = loc.filter((x) => !(it.id ? x.id === it.id : itemKey(x) === key));
      if (rest.length !== loc.length) writeLocal(curId, curEp, rest);
      // 共享
      const c = CFG();
      let sharedOk = false;
      if (isMine && c.provider === "edge" && c.endpoint && it.id) {
        try {
          const r = await fetch(`${c.endpoint.replace(/\/$/, "")}/${encodeURIComponent(curId)}/${curEp}`, {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ op: "del", id: it.id, token: it.token }),
          });
          const d = await r.json().catch(() => ({}));
          sharedOk = !!d.ok;
        } catch {}
      }
      // 本地可见项移除
      items = items.filter((x) => !(it.id ? x.id === it.id : itemKey(x) === key));
      const before = edgeSeen.n;
      if (sharedOk && edgeSeen.id === curId && edgeSeen.ep === curEp) edgeSeen.n = Math.max(0, before - 1);
      paintPanel();
      return { local: rest.length !== loc.length, shared: sharedOk, isMine };
    }

    function togglePanel(force) {
      const show = force ?? panel.hidden;
      if (show) {
        const sp = document.querySelector("#subPanel");
        if (sp) sp.hidden = true;
        lastStatus = "";
      }
      panel.hidden = !show;
      if (show) paintPanel();
    }

    video.addEventListener("seeked", () => { clearLayer(); lastT = video.currentTime || 0; });
    video.addEventListener("play", kick);
    video.addEventListener("loadedmetadata", () => { lastT = 0; });
    document.addEventListener("click", (e) => {
      if (panel.hidden) return;
      if (!panel.contains(e.target) && e.target.id !== "bDm" && e.target.id !== "bDmGear") togglePanel(false);
    });
    window.addEventListener("resize", () => { clearLayer(); });

    layer._dm = { load, send, pollEdge, closePanel: () => { panel.hidden = true; }, setOn: (v) => { settings.on = !!v; saveSet(); apply(); syncBtn(); } };
    window.Danmaku = { ...(window.Danmaku || {}), instance: layer._dm };

    applyStyle();
    syncBtn();
    window.addEventListener("ah:episode", (e) => {
      const d = e.detail || {};
      if (d.id && d.ep) load(d.id, d.ep);
    });

    // 页面直接打开时（无 ah:episode 事件）按 URL 参数兜底加载
    setTimeout(() => {
      if (curId) return;
      const p = new URLSearchParams(location.search);
      const id = p.get("id");
      const ep = Number(p.get("ep")) || 1;
      if (id) load(id, ep);
    }, 0);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", create);
  else create();

  window.Danmaku = Object.assign(window.Danmaku || {}, { readLocal, localKey });
})();
