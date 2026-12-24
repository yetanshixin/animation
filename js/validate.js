/* ============================================================================
 * 数据自检：加载完所有动漫后，把数据问题打到控制台
 * 目的：把"页面静默不播 / 卡片消失 / 封面空白"变成一条明确的红字
 * 只在 console 输出，不影响正常渲染；无问题时不输出任何内容
 * ==========================================================================*/
(() => {
  const REQUIRED = ["id", "title"];
  const KNOWN = new Set([
    "id", "title", "titleRomaji", "year", "season", "genres", "status",
    "rating", "studio", "summary", "featured", "release", "episodeCount",
    "episodeTitles", "episodes", "kind", "cover", "banner",
    "series", "cast",
  ]);

  function check() {
    const list = window.__ANIMES__ || window.LIBRARY?.animes || [];
    const errors = [];
    const warns = [];
    const ids = new Map();

    list.forEach((a, i) => {
      const who = a?.id ? `「${a.title || a.id}」(${a.id})` : `第 ${i + 1} 个条目`;

      // 必填
      REQUIRED.forEach((k) => {
        if (!a?.[k]) errors.push(`${who} 缺少必填字段 ${k}`);
      });

      // id 重复
      if (a?.id) {
        if (ids.has(a.id)) errors.push(`id 重复：${a.id}（第 ${ids.get(a.id) + 1} 个和 第 ${i + 1} 个）`);
        else ids.set(a.id, i);
      }

      // id 字符集（会拼进 URL 和封面文件名）
      if (a?.id && !/^[a-z0-9][a-z0-9-]*$/i.test(a.id)) {
        warns.push(`${who} 的 id 含特殊字符，建议只用字母数字和连字符`);
      }

      // release
      if (!a?.release?.file) {
        errors.push(`${who} 缺少 release.file（视频文件名模板）`);
      } else {
        const f = a.release.file;
        const n = Number(a.episodeCount) || 1;
        const hasTpl = /\{ep(2|3)?\}/.test(f);
        if (n > 1 && !hasTpl) {
          errors.push(`${who} 有 ${n} 集，但 release.file 里没有 {ep}/{ep2}/{ep3} 占位符，所有集会指向同一个文件`);
        }
        if (n === 1 && hasTpl) {
          warns.push(`${who} 只有 1 集，但 file 里用了 {ep} 占位符，确认文件名对得上`);
        }
        // 未知占位符
        const bad = f.match(/\{[^}]*\}/g) || [];
        bad.forEach((b) => {
          if (!["{ep}", "{ep2}", "{ep3}"].includes(b)) {
            errors.push(`${who} 的 file 里有无法识别的占位符 ${b}`);
          }
        });
        if (!/\.(mp4|m4v|webm|mkv|mov)$/i.test(f)) {
          warns.push(`${who} 的视频扩展名不是常见格式：${f}`);
        }
        if (/\.mkv$/i.test(f)) {
          warns.push(`${who} 用的是 .mkv，浏览器无法播放，需要先转成 mp4`);
        }
        if (!a.release.tag) {
          warns.push(`${who} 缺少 release.tag，默认会用 v1`);
        }
      }

      // 集数
      if (a?.episodeCount != null && (!Number.isInteger(Number(a.episodeCount)) || Number(a.episodeCount) < 1)) {
        errors.push(`${who} 的 episodeCount 必须是正整数，当前是 ${a.episodeCount}`);
      }

      // episodeTitles 键是否越界
      if (a?.episodeTitles) {
        const n = Number(a.episodeCount) || 0;
        Object.keys(a.episodeTitles).forEach((k) => {
          if (!/^\d+$/.test(k)) errors.push(`${who} 的 episodeTitles 键 "${k}" 不是数字`);
          else if (n && Number(k) > n) warns.push(`${who} 的 episodeTitles 有第 ${k} 集，但只有 ${n} 集`);
        });
      }

      // 未知字段（拼错会静默失效）
      Object.keys(a || {}).forEach((k) => {
        if (!KNOWN.has(k)) warns.push(`${who} 有未知字段 "${k}"（拼错了？）`);
      });

      // 类型与集数一致性
      const n = Number(a?.episodeCount) || (Array.isArray(a?.episodes) ? a.episodes.length : 0);
      if (a?.kind && n) {
        const expect = n > 1 ? "tv" : "movie";
        if (a.kind !== expect) {
          warns.push(`${who} 写了 kind="${a.kind}"，但有 ${n} 集（按规则应为 ${expect}）`);
        }
      }

      // genres 类型
      if (a?.genres && !Array.isArray(a.genres)) {
        errors.push(`${who} 的 genres 必须是数组`);
      }
    });

    if (!errors.length && !warns.length) return;

    const tag = "background:#7c5cff;color:#fff;padding:2px 6px;border-radius:3px";
    console.groupCollapsed(
      `%c动漫数据自检：${errors.length} 个错误，${warns.length} 个提示`,
      tag
    );
    errors.forEach((e) => console.error("[错误]", e));
    warns.forEach((w) => console.warn("[提示]", w));
    console.groupEnd();

    // 有错误时在页面上也给一个不打扰的角标
    if (errors.length) {
      const b = document.createElement("div");
      b.textContent = `数据有 ${errors.length} 处错误，按 F12 查看`;
      b.style.cssText =
        "position:fixed;right:12px;bottom:12px;z-index:9999;padding:8px 12px;" +
        "border-radius:8px;background:#3a1020;color:#ff9db4;border:1px solid #6b2038;" +
        "font:12px/1.4 system-ui,sans-serif;opacity:.9;pointer-events:none";
      document.body.appendChild(b);
      setTimeout(() => b.remove(), 12000);
    }
  }

  if (window.__ANIMES_READY__) check();
  else window.addEventListener("animeReady", check, { once: true });
})();
