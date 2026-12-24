# AnimeHub 备用代理候选（proxy-candidates/）

目的：gh-proxy 系反代随时可能全灭，这里备三条**零搬运**的代理管道——
视频永远只存在 GitHub Releases，这些函数只是"路过转发"（fetch → 补 CORS/Range → 透传）。

| 目录 | 平台 | 免费额度 | 部署方式 |
|---|---|---|---|
| `netlify/` | Netlify Edge Functions | 100GB/月 | 拖拽文件夹 |
| `deno/` | Deno Deploy | 100GB/月 | 网页/Git 连接 |
| `koyeb/` | Koyeb(容器) | 1 个免费服务 | 网页选镜像 |

部署拿到域名后，用 `测速.py` 或手机实测哪个大陆落地快，能用的加进
`js/common.js` 的 `buildSources()`。

## 部署后如何验证

浏览器直接开 `https://<域名>/v1/ep001.mp4`——能出画面=能用。
或命令行：
```
curl -sI https://<域名>/v1/ep001.mp4 -r 0-1023
```
看返回 `206` + `video/mp4` 即正常。
