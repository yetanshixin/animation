/* ============================================================================
 * 字幕工具（纯函数）：SRT → VTT、VTT 文本 → cue 数组
 * 与页面渲染解耦，供 watch.js 的本地字幕功能复用
 * ==========================================================================*/
(() => {
  function srtToVtt(srt) {
    const body = srt.replace(/^﻿/, "").replace(/\r\n?/g, "\n");
    const blocks = body.split(/\n{2,}/);
    const out = ["WEBVTT", ""];
    for (const b of blocks) {
      const lines = b.split("\n");
      const ti = lines.findIndex((l) => l.includes("-->"));
      if (ti < 0) continue;
      const tm = lines[ti].replace(/(\d+):(\d+):(\d+)[,](\d+)/g, "$1:$2:$3.$4");
      out.push(tm, ...lines.slice(ti + 1), "");
    }
    return out.join("\n");
  }
  function parseVttCues(vttText) {
    const cues = [];
    const body = vttText.replace(/^﻿/, "").replace(/\r\n?/g, "\n");
    const blocks = body.split(/\n{2,}/);
    const toSec = (s) => {
      const m = s.trim().match(/^(\d+):(\d+):(\d+)[.](\d+)$/);
      if (m) return Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) + Number(m[4]) / 1000;
      const m2 = s.trim().match(/^(\d+):(\d+)[.](\d+)$/);
      if (m2) return Number(m2[1]) * 60 + Number(m2[2]) + Number(m2[3]) / 1000;
      return 0;
    };
    for (const b of blocks) {
      const lines = b.split("\n");
      const ti = lines.findIndex((l) => l.includes("-->"));
      if (ti < 0) continue;
      const [a, z] = lines[ti].split("-->");
      const st = toSec(a), en = toSec((z || "").trim().split(" ")[0]);
      const text = lines.slice(ti + 1).join("\n").replace(/<[^>]+>/g, "").replace(/\{[^}]*\}/g, "").trim();
      if (text && en > st) cues.push({ start: st, end: en, text });
    }
    return cues;
  }
  window.AH = window.AH || {};
  AH.SubsUtils = { srtToVtt, parseVttCues };
})();
