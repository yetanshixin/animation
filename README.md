# AnimeHub · 纯前端动漫站

纯静态、零依赖、零构建。页面放 GitHub Pages，视频放 GitHub Releases。
浏览器原生 `<video>` 播放，支持拖动进度条（Releases 返回 `Accept-Ranges: bytes`）。

---

## 一、改两处就能部署

### 1. 填你的仓库信息
打开 `data/library.js`，把 `site` 里这两行改成你自己的：

```js
repo:   "你的用户名/你的仓库名",
github: "https://github.com/你的用户名/你的仓库名",
```

### 2. 上传视频到 Releases
119 集 × 50MB ≈ 6GB，**gzip 体积无所谓，单文件上限 2GB，你 50MB 很宽裕**。

推荐按「部」分 Release（一个 Release = 一部动漫的全部集数），tag 用 `v1`、`v2`…：

```
Release v1   附加文件：ep001.mp4, ep002.mp4, … ep119.mp4
Release v2   附加文件：…
```

直链格式固定为：

```
https://github.com/你的用户名/你的仓库/releases/download/<tag>/<文件名>
```

> 也可以一个 Release 装多部，只要文件名不重复、每集的 `release` 模板能拼对就行。
> 上传方式：GitHub 网页 Releases 页面手动拖拽，或 `gh release upload v1 ep001.mp4`。

---

## 二、加一部动漫

只改 `data/library.js` 的 `animes[]`。最少写这几项：

```js
{
  id: "slamdunk",                 // 唯一 id，URL 用，英文/数字/连字符
  title: "灌篮高手",
  year: 1993, season: "秋",
  genres: ["热血", "运动", "校园"],
  status: "已完结",
  rating: 9.6,
  summary: "一句话简介。",
  cover: "assets/cover/slamdunk.jpg",   // 3:4.2 竖版海报
  banner: "assets/cover/slamdunk.jpg",  // 首页大图，可与 cover 相同
  featured: true,                       // 可选：指定为首页 Hero
  release: {
    base: "https://github.com/你的用户名/你的仓库/releases/download/v1/",
    file: "slamdunk-ep{ep3}.mp4"        // {ep3}=001 {ep2}=01 {ep}=1
  },
  episodeCount: 101,
}
```

`release` 模板会自动拼出 1..`episodeCount` 全部直链，**不用手写 119 条**。

需要给某几集单独指定文件或标题时：

```js
"episodeTitles": { "1": "第一话 · 天才篮球手" },
"episodes": [ { "ep": 101, "title": "最终话", "url": "https://.../special.mp4" } ],
```

---

## 三、部署到 GitHub Pages

1. 仓库 Settings → Pages → Source 选 `Deploy from a branch`，分支 `main`，目录 `/ (root)`。
2. 访问 `https://你的用户名.github.io/你的仓库/`。

纯静态，无需 Actions、无需构建。

### 本地预览
必须用本地服务器（`file://` 直开也能用，但 `?id=` 参数和锚点行为更稳）：

```bash
python -m http.server 8000
# 打开 http://127.0.0.1:8000
```

---

## 四、已知限制（看清楚再用）

| 项 | 说明 |
|---|---|
| **MIME 头** | Releases 直链的 `Content-Type` 通常是 `application/octet-stream`，**Chrome/Edge/Firefox 能播**，**Safari 可能拒绝**。页面已内置兜底：加载失败会显示「用直链打开 / 复制直链」。 |
| **国内速度** | GitHub 国内访问慢，播放首帧会等。 |
| **拖进度条** | 支持（Range）；但每个断点请求都走 GitHub，网络差时缓冲慢。 |
| **AUP** | Releases 定位是软件发布，不是视频 CDN。个人小站一般没问题，**量特别大时 GitHub 可能限流**。真要长期、大流量，只能换对象存储/CDN。 |
| **弹幕/评论** | 静态站没有写入端，**已按要求移除**。以后要加，评论可用 Giscus（存在 GitHub Discussions），弹幕必须配一个轻后端（如 Cloudflare Workers + D1）。 |
| **搜索** | 前端本地过滤，片库大到几百部仍然很快。 |

---

## 五、目录

```
index.html          首页（Hero / 继续观看 / 分类 / 搜索）
watch.html          播放页（播放器 / 选集 / 进度记忆 / 相关推荐）
css/style.css       全站样式（移动端优先）
js/common.js        片库标准化 + 通用工具 + 进度存储
js/app.js           首页逻辑
js/watch.js         播放页逻辑
data/library.js     片库数据（唯一要维护的文件）
assets/cover/       封面（现在是占位 SVG，换成真图即可）
```

### 功能清单
- 海报网格、分类筛选、实时搜索（片名/罗马音/类型/简介）
- 首页 Hero 精选、继续观看（记到哪集/集内百分比）
- 播放器：上一/下一集、±10s、进度条（可拖）、音量、倍速、全屏、静音
- 断点续播、自动下一集、集数完成标记、119 集分段选集
- 键盘快捷键：空格/←→/↑↓/F/M/N/?
- 深色影院风、玻璃拟态、进场动画、骨架屏、空状态
- 320px 起移动端适配，底部安全区处理
