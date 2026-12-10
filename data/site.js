/* 站点全局配置 —— 改这里：站点名、代理地址、GitHub 链接 */
window.SITE_CONFIG = {
  "title": "番剧馆",
  "tagline": "纯前端动漫站 · 片源托管于 GitHub Releases",
  "repo": "yetanshixin/animation",

  // 备用片源（最优先使用，按数组顺序）。
  // 每项是一个前缀，实际地址 = 前缀 + GitHub 原始下载链接。
  // 推荐把国内可达的 EdgeOne 等自建源放这里，它比 pages.dev 快且稳。
  // 例：部署好 EdgeOne 后把它的地址填进来（结尾带 /）
  "mirrors": [],

  // 内置 GitHub 反代（buildSources 里默认已含，这里不用重复写）。

  // 自建 Cloudflare Pages 代理。
  // 注意：*.pages.dev 在国内被解析到洛杉矶机房，实测 0~30 KB/s，
  // 因此它排在 mirrors 和 GitHub 反代之后，只作备用。
  "proxy": "https://anime-proxy-pages.pages.dev",

  "github": "https://github.com/yetanshixin/animation",
  "notice": "本站为纯静态展示站，片源由 GitHub Releases 提供。"
};
