# Worker 部署指南

视频在 GitHub Releases，但 Releases 直链**没有 CORS 头 + 强制附件下载**，浏览器 `<video>` 播不了。
这个 Worker 做代理：透传 Range（可拖进度条）、改 `Content-Type: video/mp4`、加 CORS。

代码：`worker/worker.js`。免费额度：10 万请求/天、出站无限，个人站足够。

---

## 方式 A：网页部署（推荐，无需装软件）

1. 打开 **https://dash.cloudflare.com/** 登录（没有就免费注册，邮箱即可）。
2. 左侧 **Workers & Pages** → **Create** → **Workers** → **Create Worker**。
3. 名字随便填，比如 `anime-proxy` → **Deploy**（先部署默认模板）。
4. 点 **Edit code**，把编辑器里的内容**全部删掉**，粘贴 `worker/worker.js` 全文。
5. 右上角 **Deploy**。
6. 复制你的 Worker 地址，形如：
   ```
   https://anime-proxy.你的子域.workers.dev
   ```
7. 浏览器访问 `https://anime-proxy.你的子域.workers.dev/health`，看到
   `AnimeHub video proxy OK` 就说明部署成功。
8. 实测一集：访问
   `https://anime-proxy.你的子域.workers.dev/v1/ep001.mp4`
   —— 浏览器应**直接在页面里播放视频**（而不是下载）。

## 方式 B：wrangler CLI

```bash
npm i -g wrangler
wrangler login
cd worker
wrangler deploy --name anime-proxy --compatibility-date 2024-11-01
```
部署后会打印 `https://anime-proxy.<子域>.workers.dev`。

---

## 填进站点

拿到地址后，打开 `data/library.js`，把 `site.proxy` 改成你的地址：

```js
site: {
  ...
  proxy: "https://anime-proxy.你的子域.workers.dev",   // ← 填这里
},
```

改完推到 GitHub：

```bash
git add data/library.js
git commit -m "chore: 配置视频代理"
git push
```

等 1 分钟 Pages 重新部署，刷新线上站点即可播放。

---

## 安全说明

- Worker 里 `REPO` 写死为 `yetanshixin/animation`，路径只允许 `/<tag>/<file>` 且字符白名单，
  **无法被当成开放代理**去代理其它网站。
- `Cache-Control: max-age=86400` 让 Cloudflare 边缘缓存 1 天，减少回源、提速。
- 每次播放按 Range 分段请求，浏览器拖进度条会发新的分段请求，都走 Worker 透传。

---

## 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| `/health` 打不开 | Worker 没部署成功，回后台看代码是否粘贴完整 |
| `/v1/ep001.mp4` 返回 404 | tag 不是 `v1` 或文件名不是 `ep001.mp4`，核对 Releases |
| 返回 502 | Worker 访问 GitHub 失败（极少数网络问题），重试 |
| 视频能下载不能播 | 检查 Worker 是否真的去掉了 `Content-Disposition`，代码里已处理 |
| 拖进度条卡 | Range 透传已实现，卡是源站速度问题；`Cache-Control` 会逐步缓存 |
