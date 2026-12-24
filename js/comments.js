/* ============================================================================
 * 评论区：Giscus（评论存到本仓库 GitHub Discussions，零后端）
 *   · 懒加载：评论区滚入视口才插入 iframe，不影响播放
 *   · 按「动画 id + 集数」建独立讨论串（data-mapping="specific"）
 *   · 未配置 / 加载失败时安静隐藏
 * ==========================================================================*/
(() => {
  const section = () => document.querySelector("#commentsSection");
  const host = () => document.querySelector("#giscusHost");
  let currentTerm = "";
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
    sc.setAttribute("data-emit-metadata", "0");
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

  function termOf(detail) {
    const p = new URLSearchParams(location.search);
    const id = detail?.id || p.get("id");
    const ep = detail?.ep || Number(p.get("ep")) || 1;
    return id ? `anime:${id}:ep${ep}` : "";
  }

  function onEpisode(detail) {
    pendingDetail = detail;
    const term = termOf(detail);
    if (!term) return;
    if (!cfg()) return;                 // 未配置评论：整块保持隐藏
    if (!visible) return;               // 还没滚到评论区，等进入视口再建
    if (term !== currentTerm) build(term);
  }

  function observe() {
    const s = section();
    if (!s) return;
    // hidden 元素不会被 IntersectionObserver 命中：配置有效时先显示占位容器再观察
    if (cfg()) s.hidden = false;
    if (!("IntersectionObserver" in window)) {
      visible = true;
      onEpisode(pendingDetail);
      window.addEventListener("ah:episode", (e) => onEpisode(e.detail));
      return;
    }
    const io = new IntersectionObserver((es) => {
      es.forEach((en) => {
        if (!en.isIntersecting) return;
        visible = true;
        io.disconnect();
        onEpisode(pendingDetail);
      });
    }, { rootMargin: "300px" });
    io.observe(s);
    window.addEventListener("ah:episode", (e) => onEpisode(e.detail));
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", observe);
  else observe();
})();
