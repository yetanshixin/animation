# AnimeHub · 纯前端动漫站

纯静态、零依赖、零构建。
- **页面** 放 GitHub Pages
- **视频** 放 GitHub Releases（单文件上限 2GB）
- **代理** 用 Cloudflare Pages Function（把 Releases 转成浏览器能播的流，支持拖进度条）

线上示例：https://yetanshixin.github.io/animation/

---

## 一、加一部新动漫（最常做的事）

### 最快：一条命令

```bash
# TV 番（多集）
python add_anime.py --id slamdunk --title "灌篮高手" --year 1993 --episodes 101 \
    --genres 热血,运动,校园 --tag v2 --file "ep{ep3}.mp4" --cover D:/封面/slamdunk.jpg

# 剧场版（单集）
python add_anime.py --id your-name-2016 --title "你的名字。" --year 2016 \
    --genres 奇幻,恋爱 --file "your-name-2016.mp4" --cover cover.jpg --rating 8.4
```

它会自动：生成 `data/animes/<id>.js` → 处理封面（海报 600×840 + 横幅 1280×720）→ 登记进 `index.js`。

只补封面：`python add_anime.py --id esper-mami --cover-only D:/mami/魔美.jpg`

### 手动：三步

封面靠**文件名自动识别**，不用写路径。

### 1. 新建动漫文件
在 `data/animes/` 下新建一个文件，比如 `slamdunk.js`，内容：

```js
registerAnime({
  id: "slamdunk",                    // 唯一 id（英文/数字/连字符），URL 和封面文件名都用它
  title: "灌篮高手",
  titleRomaji: "Slam Dunk",
  year: 1993,
  season: "秋",
  genres: ["热血", "运动", "校园"],
  status: "已完结",
  rating: 9.6,
  studio: "东映动画",
  summary: "一句话简介，支持两三句。",
  featured: true,                            // 可选：设为首页精选
  release: {
    tag: "v2",                               // Releases 的 tag
    file: "slamdunk-ep{ep3}.mp4"             // {ep3}=001  {ep2}=01  {ep}=1
  },
  episodeCount: 101,
  // 可选：覆盖个别集标题
  episodeTitles: { "1": "第一话 · 天才篮球手" },
});
```

> 直接复制 `data/animes/esper-mami.js` 改内容最快。

### 2. 丢封面图进 `assets/cover/`

**把图片命名为动漫的 id 就行**，放到 `assets/cover/`，页面自动用它当封面：

```
assets/cover/slamdunk.jpg          ← 海报（卡片、详情页）
assets/cover/slamdunk-banner.jpg   ← 首页大图（可选，没有就用海报）
```

- 支持 `.jpg` `.jpeg` `.png` `.webp`，横竖图都可以
- 只放一张 `slamdunk.jpg` 也能用，会自动铺满卡片
- 一张都不放 → 显示占位图，不会报错
- 想用别的文件名/路径，才在 `registerAnime` 里显式写 `cover:` / `banner:`

### 3. 在索引里登记
打开 `data/animes/index.js`，在列表里加一行：

```js
window.__ANIME_FILES__ = [
  "esper-mami.js",
  "slamdunk.js",      // ← 加这行
];
```

保存、推送，页面自动出现新动漫。**不用改任何其它文件。**

### 视频放哪
上传到对应 tag 的 Release。文件名按 `release.file` 模板拼，例如 `slamdunk-ep001.mp4 … slamdunk-ep101.mp4`。

---

## 二、站点全局配置

改 `data/site.js`：

```js
window.SITE_CONFIG = {
  title: "超能力魔美",
  tagline: "...",
  repo: "yetanshixin/animation",
  github: "https://github.com/yetanshixin/animation",
  proxy: "https://anime-proxy-pages.pages.dev",   // 备用视频代理（CF Pages），见下文
  mirrors: [],                                     // 国内可达的自建源前缀，最优先；目前空
  notice: "本站为纯静态展示站，片源由 GitHub Releases 提供。",
};
```

---

## 三、视频代理（关键）

GitHub Releases 直链**没有 CORS 头 + 强制附件下载**，浏览器 `<video>` 播不了。
所以需要一个代理把响应改成：`Content-Type: video/mp4` + CORS + 去 attachment + 透传 Range。

> 完整的资源存放、播放源与代理链路结构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

### 当前源顺序（`js/common.js` 的 `buildSources`）

| 序 | 源 | 角色 |
|---|---|---|
| 1 | `site.js` 的 `mirrors[]` | 自建源，目前空 |
| 2 | **Netlify 自建代理** `anime-proxy-backup.netlify.app` | **默认第一源**（实测 3~4.6MB/s） |
| 3 | `gh-proxy.org` / `gh-proxy.com` | 公共反代兜底（速度抖动大） |
| 4 | Cloudflare Pages 自建代理 `anime-proxy-pages.pages.dev` | 备用（国内 ~0-30KB/s） |
| 5 | `ghfast.top` / `ghproxy.net` | 冷启动慢（26~30s） |
| 6 | Releases 原链 | 最后兜底（多半播不了） |

播放页从第一源开始播，**不自动切源**；起播时 HEAD 预热其余前 3 个源；播放中每 60s 对当前源发 HEAD 保持函数实例常热。

### 主代理：Netlify Edge Function

代码在 `proxy-candidates/deploy-repo/netlify/edge-functions/proxy.js`，用 `proxy-candidates/push_proxy.py` 推送到 Netlify 站点仓库。职责：

- `/<tag>/<file>` → `https://github.com/yetanshixin/animation/releases/download/<tag>/<file>`，只允许本仓库
- 回源 6s 首跳超时，失败后 25s 重试（缓解国际段间歇拥塞）
- **分块缓存**：把 Range 对齐到 9MB 整块，每块以完整 200 存进 Netlify Cache API（`ah-video-chunks-v1`，key 带 ETag 版本），命中块直接走缓存不再回源；每调用上限 100 lookup / 20 put，超出退回直连；同区域共享，重新部署清空
- 直连兜底：完整 200 走 CDN 缓存 24h；带 Range 的 206 一律 no-store（防不同 Range 错位花屏）；HEAD / 多段 Range 等直接透传
- `/__ping` 健康检查端点

**定时心跳**：`proxy-candidates/deploy-repo/.github/workflows/netlify-keepwarm.yml`，GitHub Actions 每 30 分钟（`7,37 * * * *`）打一次 `/__ping` + 一次 256KB Range 请求，保持边缘实例与回源出口常热。

### 备用代理：Cloudflare Pages Function

代码在 `worker/pages-deploy/_worker.js`，部署到 **Cloudflare Pages**（不要用 Workers，本项目账号的 workers.dev 有运行时故障）：

```bash
cd worker
wrangler pages project create anime-proxy-pages --production-branch main --force
wrangler pages deploy pages-deploy --project-name anime-proxy-pages --branch main
```

部署后得到 `https://anime-proxy-pages.pages.dev`，填进 `data/site.js` 的 `proxy`。

---

## 四、部署到 GitHub Pages

仓库 Settings → Pages → Source 选 `Deploy from a branch`，分支 `main`，目录 `/ (root)`。

访问 `https://你的用户名.github.io/你的仓库/`。

---

## 五、目录结构

```
index.html              首页
watch.html              播放页
css/style.css           样式（移动端优先）
js/common.js            片库加载/标准化 + 源顺序(buildSources) + 字幕清单 + 进度存储
js/app.js               首页逻辑
js/watch.js             播放页逻辑（预热 / 心跳 / 切源 / 字幕）
js/validate.js          数据自检
data/site.js            站点全局配置（repo / proxy / mirrors）
data/animes/index.js    动漫索引（登记要加载哪些文件）
data/animes/*.js        每部动漫一个文件
assets/cover/           封面图
assets/subs/            外挂字幕 vtt + index.json 字幕清单
docs/ARCHITECTURE.md    资源存放与播放源/代理结构文档
worker/pages-deploy/    Cloudflare Pages 代理（备用源）
proxy-candidates/
  deploy-repo/netlify/edge-functions/proxy.js   Netlify 代理（默认源）
  deploy-repo/.github/workflows/netlify-keepwarm.yml  30 分钟心跳
  push_proxy.py                                 推送 Netlify 代理仓库
transcode_any.py        视频转码（多音轨 / HDR→720p mp4）
release_upload.py       上传到 Releases
add_anime.py            加新动漫（数据 + 封面 + 登记）
upload.js               批量上传脚本（可选）
```

### 加新动漫速查
1. `python add_anime.py --id xxx --title "片名" ...` （自动生成数据 + 封面 + 登记）
2. 视频传到对应 Release
3. 推送

### 数据自检
`js/validate.js` 会在数据加载完后检查所有条目，有问题在 F12 控制台打红字，并在右下角提示。会抓：
- 缺 `id` / `title` / `release.file`
- `id` 重复
- 多集但 `file` 模板没 `{ep}` 占位符（会导致所有集指向同一文件）
- 未知占位符、非 mp4 扩展名、`.mkv`（浏览器播不了）
- `episodeTitles` 键不是数字或超出集数
- 字段名拼错（未知字段）

**无问题时完全静默，不影响页面。**

---

## 六、已知限制

| 项 | 说明 |
|---|---|
| 视频必须走代理 | Releases 无 CORS，必须经代理（首选 Netlify，CF Pages 备用）才能播 |
| 国际链路拥塞 | 实测瓶颈在"大陆→GitHub/AWS"国际段，非 Netlify 本身；靠 6s/25s 重试 + 双心跳缓解，无法根治 |
| workers.dev | 本项目账号的 workers.dev 有账号级运行时故障（1101），改用 pages.dev |
| 代理额度 | Cloudflare 免费版 Workers/Pages Functions 每天 10 万请求，个人站够用 |
| 国内速度 | GitHub Pages / Releases 国内偏慢，首帧等待较久 |
| 搜索 | 前端本地过滤，几百部也很快 |

---

## 二、站点功能一览（播放页 / 首页）

| 功能 | 说明 | 相关文件 |
|---|---|---|
| 首页排序 | 评分 / 上映时间 / 总时长 + 正倒序 | `js/app.js` `js/common.js` |
| Hero 轮播 | 多季只推第一季，左右滑动切换 | `js/app.js` |
| 搜索 | 片名 / 罗马音 / 拼音全拼 / 首字母 / 制作公司 / 类型 | `data/search-index.js` |
| 系列聚合 | 多季作品显示「系列作品」区 + 上一季/下一季切换 | 数据里的 `series` 字段 |
| 弹幕 | 自绘弹幕层：滚动/顶部/底部、透明度/字号/速度/屏蔽词、本地发送、静态数据、可选共享接口 | `js/danmaku.js` `assets/danmaku/` |
| 评论 | Giscus（GitHub Discussions，每集独立讨论串，懒加载） | `data/site.js` `js/comments.js` |
| 下载 | 单集/剧场版 + 整部 TV（File System Access 流式写盘，回退 blob） | `js/download.js` |
| 本地字幕 | 拖入或 `L` 键选择 .vtt/.srt | `js/watch.js` |
| 播放偏好 | 记住倍速 / 音量 / 静音 | `js/watch.js` |
| 分享 | `?t=秒` 直达、「分享当前时间」、动态 og:title/og:image | `js/watch.js` |
| 画中画 | 控制栏画中画按钮 | `js/watch.js` |
| 数据校验 | `python tools/validate_data.py`，push 时 GitHub Actions 自动跑 | `tools/` `.github/workflows/` |

### 弹幕 / 评论配置（data/site.js）

- `comments`：Giscus 配置（需仓库安装 giscus App）
- `danmaku.provider`：`static` 只读静态+本地，或 `edge` 接 `<endpoint>/<id>/<ep>` 共享弹幕（Netlify Edge Function `/dm/` 已部署）
