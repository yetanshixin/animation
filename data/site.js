/* 站点全局配置 —— 改这里：站点名、代理地址、GitHub 链接 */
window.SITE_CONFIG = {
  "title": "番剧馆",
  "tagline": "纯前端动漫站 · 片源托管于 GitHub Releases",
  "repo": "yetanshixin/animation",

  // 自建代理（Cloudflare Pages Function）。
  // 注意：*.pages.dev 在国内被解析到洛杉矶机房，实测 0~30 KB/s，
  // 所以它只作为第一个候选，播放器会在超时后自动切到下面的 mirrors。
  "proxy": "https://anime-proxy-pages.pages.dev",

  // 备用片源（GitHub Releases 反代）。
  // 数组里每项是一个前缀，实际地址 = 前缀 + GitHub 原始下载链接。
  // 顺序即优先级；某个源 6 秒内没响应就自动跳下一个。
  "mirrors": [
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
    "https://ghfast.top/"
  ],

  "github": "https://github.com/yetanshixin/animation",
  "notice": "本站为纯静态展示站，片源由 GitHub Releases 提供。"
};
