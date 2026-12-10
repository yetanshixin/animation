/* 站点全局配置 —— 改这里：站点名、代理地址、GitHub 链接 */
window.SITE_CONFIG = {
  "title": "番剧馆",
  "tagline": "纯前端动漫站 · 片源托管于 GitHub Releases",
  "repo": "yetanshixin/animation",

  // 备用片源（若将来有国内可达的自建源，可填到这里，按数组顺序最优先）。
  // 每项是一个前缀，实际地址 = 前缀 + GitHub 原始下载链接（结尾带 /）。
  // 目前为空：实测 EdgeOne 免费版对大陆 IP 直接 401、pages.dev 被限速，
  // 均不可用，所以只用下面的内置 GitHub 反代。
  "mirrors": [],

  // 内置 GitHub 反代（buildSources 里默认已含，这里不用重复写）。

  // 自建 Cloudflare Pages 代理。
  // 注意：*.pages.dev 在国内被解析到洛杉矶机房，实测 0~30 KB/s，
  // 因此它排在 mirrors 和 GitHub 反代之后，只作备用。
  "proxy": "https://anime-proxy-pages.pages.dev",

  "github": "https://github.com/yetanshixin/animation",
  "notice": "本站为纯静态展示站，片源由 GitHub Releases 提供。"
};
