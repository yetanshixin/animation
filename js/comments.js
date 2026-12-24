/* ============================================================================
 * 评论区：Giscus（评论存到本仓库 GitHub Discussions，零后端）
 *   · 懒加载：评论区滚入视口才插入 iframe，不影响播放
 *   · 按「动画 id + 集数」建独立讨论串（data-mapping="specific"）
 *   · 未配置 / 加载失败时安静隐藏
 * ==========================================================================*/
(() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const section = () => document.querySelector("#commentsSection");
  const host = () => document.querySelector("#giscusHost");
  let currentTerm = "";
  let currentEpisodeTerm = "";
  let visible = false;
  let pendingDetail = null;

  function cfg() {
    const c = window.SITE_CONFIG?.comments || {};
    if (!c.enabled || c.provider !== "giscus" || !c.repo || !c.repoId || !c.categoryId) return null;
    return c;
  }

  function build(term) {
    const c = cfg();
    const h = host();
    const s = section();
    if (!c || !h || !s) return;
    currentTerm = term;
    s.hidden = false;
    // Giscus 只认脚本加载时的 data-term，换集时重新插入脚本
    h.innerHTML = "";
    // 评论区右上角「在 GitHub 管理评论」（登录后可在 GitHub 删除自己的评论）
    let manage = s.querySelector(".comments-manage");
    if (!manage) {
      manage = document.createElement("a");
      manage.className = "comments-manage";
      manage.target = "_blank";
      manage.rel = "noopener";
      manage.textContent = "在 GitHub 管理评论 ↗";
      (s.querySelector(".section-head") || s).appendChild(manage);
    }
    manage.href = discussionUrl(term);
    lastMetaUrl = "";
    const sc = document.createElement("script");
    sc.src = "https://giscus.app/client.js";
    sc.async = true;
    sc.crossOrigin = "anonymous";
    sc.setAttribute("data-repo", c.repo);
    sc.setAttribute("data-repo-id", c.repoId);
    sc.setAttribute("data-category", c.category || "General");
    sc.setAttribute("data-category-id", c.categoryId);
    sc.setAttribute("data-mapping", "specific");
    sc.setAttribute("data-term", term);
    sc.setAttribute("data-strict", "1");
    sc.setAttribute("data-reactions-enabled", "1");
    sc.setAttribute("data-emit-metadata", "1");
    sc.setAttribute("data-input-position", "top");
    sc.setAttribute("data-theme", "transparent_dark");
    sc.setAttribute("data-lang", c.lang || "zh-CN");
    sc.setAttribute("data-loading", "lazy");
    let tried = 0;
    sc.onerror = () => {
      // giscus.app 偶发失败：重试一次，仍失败则隐藏
      if (tried < 1) {
        tried += 1;
        setTimeout(() => build(term), 1500);
      } else if (s) s.hidden = true;
    };
    h.appendChild(sc);
    // 8 秒内没长出 iframe（被墙 / 未安装 giscus App）就隐藏，不占版面
    setTimeout(() => {
      if (!h.querySelector("iframe") && s) s.hidden = true;
    }, 8000);
  }

  // giscus 通过 postMessage 回报状态；首次在某集发评论时它内部会先 404 再自动建 Discussion，
  // 期间的 “Discussion not found” 属于瞬时状态，不能直接当失败显示。仅在持续无响应时给诊断。
  function discussionUrl(term) {
    const c = cfg();
    const repo = c?.repo || "yetanshixin/animation";
    return `https://github.com/${repo}/discussions?discussions_q=${encodeURIComponent(term)}`;
  }
  let lastMetaUrl = "";
  let errCount = 0, lastErr = "";
  let errTimer = 0;
  function showCommentError(msg) {
    const s = section();
    const h = host();
    if (!s || !h) return;
    let box = h.querySelector(".comments-error");
    if (!box) {
      box = document.createElement("div");
      box.className = "comments-empty comments-error";
      h.appendChild(box);
    }
    box.innerHTML = `评论区加载异常：${esc(msg)}<br>
      请确认已在本仓库安装 <a href="https://github.com/apps/giscus" target="_blank" rel="noopener">giscus App</a> 且 Discussions 已开启。
      <button type="button" class="comments-retry" id="commentsRetry">重试</button>`;
    box.querySelector("#commentsRetry").onclick = () => {
      errCount = 0; lastErr = ""; box.remove();
      const p = new URLSearchParams(location.search);
      update({ id: p.get("id"), ep: Number(p.get("ep")) || 1 });
    };
  }
  function clearCommentError() {
    host()?.querySelector(".comments-error")?.remove();
  }
  window.addEventListener("message", (e) => {
    if (!/giscus\.app$/.test(new URL(e.origin).hostname || "")) return;
    const d = e.data;
    if (!d || typeof d !== "object") return;
    if (Array.isArray(d.giscus) || d.giscus?.resizeHeight != null) { clearCommentError(); errCount = 0; return; }
    // metadata：giscus 发送讨论信息（discussionId / title 等），用于「管理评论」直达当前 Discussion
    const g = d.giscus || {};
    if (g.discussion && (g.discussion.url || g.discussion.number)) {
      const a = section()?.querySelector(".comments-manage");
      if (a) {
        a.href = g.discussion.url || `${a.href.split("?")[0]}/${g.discussion.number}`;
        a.textContent = "在 GitHub 管理/删除评论 ↗";
      }
      return;
    }
    const err = d.giscus?.error || d.error;
    if (!err) return;
    lastErr = String(err);
    errCount += 1;
    clearTimeout(errTimer);
    // 瞬时错误（如首次建讨论的 Discussion not found）等 4 秒；若期间成功渲染则清除
    errTimer = setTimeout(() => {
      const h = host();
      if (errCount >= 2 && h && !h.querySelector("iframe")) showCommentError(lastErr);
    }, 4000);
  });

  function termOf(detail) {
    const p = new URLSearchParams(location.search);
    const id = detail?.id || p.get("id");
    const ep = detail?.ep || Number(p.get("ep")) || 1;
    return id ? `anime:${id}:ep${ep}` : "";
  }

  function onEpisode(detail) {
    const term = termOf(detail);
    if (!term) return;
    if (!cfg()) return;                 // 未配置评论：整块保持隐藏
    pendingDetail = { ...(pendingDetail || {}), ...detail, id: term.split(":")[1] };
    currentEpisodeTerm = term;
    if (!visible) return;               // 还没滚到评论区，等进入视口再建
    if (term !== currentTerm) build(term);
  }

  function update(detail) {
    const term = termOf(detail);
    if (!term || !cfg()) return;
    visible = true;
    if (term !== currentTerm) build(term);
  }

  function observe() {
    const s = section();
    if (!s) return;
    // giscus 登录回调带 ?giscus=token：应立即加载（giscus client.js 会消费该参数并写入 localStorage 后清理 URL）
    const hasGiscusParam = new URLSearchParams(location.search).has("giscus");
    if (cfg()) s.hidden = false;
    if (hasGiscusParam) {
      visible = true;
      const p = new URLSearchParams(location.search);
      pendingDetail = { id: p.get("id"), ep: Number(p.get("ep")) || 1 };
      currentEpisodeTerm = termOf(pendingDetail);
      if (currentEpisodeTerm && cfg()) build(currentEpisodeTerm);
      window.addEventListener("ah:episode", (e) => onEpisode(e.detail));
      return;
    }
    if (!("IntersectionObserver" in window)) {
      visible = true;
      const term = currentEpisodeTerm || termOf(pendingDetail);
      if (term && cfg()) build(term);
      window.addEventListener("ah:episode", (e) => onEpisode(e.detail));
      return;
    }
    const io = new IntersectionObserver((es) => {
      es.forEach((en) => {
        if (!en.isIntersecting) return;
        visible = true;
        io.disconnect();
        // 用最新一集的 term（ah:episode 可能早于进入视口触发）
        const term = currentEpisodeTerm || termOf(pendingDetail);
        if (term && cfg() && term !== currentTerm) build(term);
      });
    }, { rootMargin: "300px" });
    io.observe(s);
    window.addEventListener("ah:episode", (e) => onEpisode(e.detail));
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", observe);
  else observe();
})();
