# 架构文档 · 资源存放方式与播放源/代理链路

> 纯前端番剧站 https://yetanshixin.github.io/animation/
> 页面托管在 GitHub Pages；视频本体在 GitHub Releases；浏览器通过多层代理拿到可播放的视频流。
> 本文描述 **数据在哪、从哪里来、怎么到达播放器、失败时如何兜底**。

---

## 1. 一句话概括

```
前端页面（Pages 静态文件）  ──读──►  片库数据 data/animes/*.js
                                       │
                                       ▼
                       buildSources() 生成候选源列表（同一集的多个 URL）
                                       │
                                       ▼
              <video> 依次尝试：自建 Netlify 代理 → 反代(gh-proxy) → CF Pages → 慢反代 → 原链
                                       │
                                       ▼
                       所有代理最终都转发到同一个 GitHub Releases 文件
```

**核心思想：视频只存一份（GitHub Releases），前端只存"怎么拼出地址"的规则（tag + 文件名模板），地址由多个免费代理入口兜底。**

---

## 2. 资源存放方式（各类资源放在哪）

| 资源 | 存放位置 | 数量级 | 更新方式 | 说明 |
|---|---|---|---|---|
| 页面 / JS / CSS | 本仓库 `main` 分支 | 几十个文件 | `git push` | GitHub Pages 直接发布仓库根目录 |
| 番剧数据 | `data/animes/<id>.js` | 33 部 | 一个文件一部 | `registerAnime({...})` 调用 |
| 片库索引 | `data/animes/index.js` | 1 | 列表加一行 | 决定加载哪些动漫文件 |
| 站点配置 | `data/site.js` | 1 | 手改 | `repo`、`proxy`(CF Pages 备用源)、`mirrors`(自建源，目前空) |
| 封面 / 横幅 | `assets/cover/` | ~66 张 | 命名 = 动漫 id | `<id>.jpg` 海报、`<id>-banner.jpg` 首页大图，缺省回退占位图 |
| 外挂字幕 | `assets/subs/` + `index.json` | 20+ 个 vtt | 清单登记 | 只有部分影片有（如宫崎骏剧场版多语字幕） |
| **视频** | **GitHub Releases**（仓库 `yetanshixin/animation`） | 33 个 tag，总 ~20GB+ | `release_upload.py` 上传 | 每个 tag 一个 Release，里面是该片所有集 |
| 代理代码 | `proxy-candidates/deploy-repo/netlify/` | — | 推送到 Netlify 站点仓库 | Netlify Edge Function 源码 |
| 代理代码(备用) | `worker/pages-deploy/_worker.js` | — | `wrangler pages deploy` | Cloudflare Pages Function 源码 |

### 2.1 Releases 的组织方式

**一个影片 = 一个 Release tag，一个 tag 里 N 个 mp4 资产。**

```
GitHub Releases
├── ghibli/                      ← tag，宫崎骏合集
│   ├── spirited-away-2001.mp4
│   ├── howls-moving-castle-2004.mp4
│   └── ...
├── v2/                          ← tag，第二批片源
│   └── xxx-ep001.mp4 ...
├── arcane-s1/                   ← tag，双城之战 S1（9 集）
│   ├── arcane-s1-ep001.mp4
│   └── ... ep009
└── arcane-s2/                   ← tag，双城之战 S2（9 集）
    └── ...
```

- 单文件上限 **2GB**（Releases 资产限制），所以原始 20GB 级 mkv 必须先转码（见 §2.3）。
- 文件名规则由数据文件里的 `release.file` 模板决定，例如 `"arcane-s1-ep{ep3}.mp4"`。

### 2.2 数据文件与地址的对应（关键约定）

```js
// data/animes/arcane-s1.js
release: {
  tag:  "arcane-s1",                 // → Releases 的 tag
  file: "arcane-s1-ep{ep3}.mp4"      // → 第 3 集 = arcane-s1-ep003.mp4
}
```

`{ep3}` / `{ep2}` / `{ep}` = 集号补 3 位 / 2 位 / 不补零。
**前端不存任何视频 URL**，只在运行时把模板拼成各代理下的地址。

### 2.3 视频入库前的转码流水线（离线工具）

```
原始 mkv (20GB+，多音轨，可能是 HDR/杜比视界)
   │  transcode_any.py
   ├─ 探测：视频流(排除 mkv 内嵌封面 attached_pic)、音轨列表、HDR 标记
   ├─ 选轨：优先中文音轨(国配/国语/简体等关键字)；HDR→SDR tonemap (zscale+hable)
   ├─ 编码：x265/H.264 720p，单集控制在 ~2GB 内；-sn 去字幕流 -map_chapters -1 去假轨
   ├─ 断点续传：输出存在且时长在 ±5s 内则跳过
   ▼
720p H.264 + AAC 中文音轨 mp4（单集 ~0.7-0.9GB）
   │  release_upload.py
   ▼
GitHub Releases 的对应 tag 下
```

> 浏览器 `<video>` 不支持 mp4 内嵌多音轨切换，所以**成品只保留一条中文音轨**（双城之战两季即如此，也因此不附带字幕文件）。

---

## 3. 播放源与代理的结构关系

### 3.1 全景图

```
                     ┌─────────────────────────────────────────────┐
                     │          用户的浏览器（大陆为主）             │
                     │   index.html / watch.html / js/*.js         │
                     │   data/animes/*.js  → buildSources(ep)      │
                     └──────────────────────┬──────────────────────┘
                                            │ 候选源数组(同一集, 按优先级)
                                            ▼
     ┌───────────────────────────────────────────────────────────────────────┐
     │ ① 自建 Netlify Edge Function       https://anime-proxy-backup.netlify.app │
     │    /<tag>/<file>  →  GitHub Releases 原链            ← 默认第一源        │
     ├───────────────────────────────────────────────────────────────────────┤
     │ ② 公共 GitHub 反代                                                    │
     │    gh-proxy.org / gh-proxy.com   + GitHub 原链                       │
     ├───────────────────────────────────────────────────────────────────────┤
     │ ③ 自建 Cloudflare Pages Function   https://anime-proxy-pages.pages.dev │
     │    （国内解析到洛杉矶，慢；仅作备用）                                  │
     ├───────────────────────────────────────────────────────────────────────┤
     │ ④ 冷启动慢但能播的反代：ghfast.top / ghproxy.net                      │
     ├───────────────────────────────────────────────────────────────────────┤
     │ ⑤ GitHub Releases 原链（无 CORS、强制附件下载，浏览器多半播不了）      │
     └───────────────────────────────────────┬───────────────────────────────┘
                                             ▼
                         https://github.com/yetanshixin/animation/releases/download/<tag>/<file>
```

### 3.2 为什么必须有代理

| GitHub Releases 原链的问题 | 代理做的事 |
|---|---|
| 响应**没有 CORS 头** | 加 `Access-Control-Allow-Origin: *` |
| `Content-Type: application/octet-stream` + `Content-Disposition: attachment` | 改成 `video/mp4`，去掉 attachment |
| 浏览器 `<video>` 需要 `Range` 分段请求 | 透传 `Range` / `If-Range`，原样返回 206 |

没有代理，`<video src=原链>` 在绝大多数浏览器里直接报错（error 4）。

### 3.3 buildSources() 的优先级（js/common.js）

| 序 | 源 | 地址形态 | 备注 |
|---|---|---|---|
| 1 | 自建 mirrors（`site.js` 的 `mirrors[]`） | `前缀 + 原链` | 目前为空，留给将来国内可达的自建源 |
| 2 | **Netlify 自建代理** | `anime-proxy-backup.netlify.app/<tag>/<file>` | 实测 3~4.6MB/s，**默认第一源** |
| 3 | gh-proxy 双入口 | `gh-proxy.org/` + 原链 | 起播快但速度抖动大（1KB/s~1.1MB/s） |
| 4 | CF Pages 自建代理 | `anime-proxy-pages.pages.dev/<tag>/<file>` | 国内 ~0-30KB/s，备用 |
| 5 | 慢反代 | `ghfast.top/`、`ghproxy.net/` + 原链 | 冷启动 26~30s |
| 6 | Releases 原链 | `release.base + file` | 最后兜底 |

播放器行为：
- **开始播放**：从第一源开始，**不自动竞速**，起不来由用户切源。
- **预热**：开始播放时对其余前 3 个源发 `HEAD`（无 body），提前触发函数冷启动 / 建连。
- **播放页心跳**：每 60s 对**当前源**发一个 `HEAD`，保持 Netlify/Edge 函数实例常热，避免长时间暂停后拖动时的 ~0.9s 冷启动。

### 3.4 Netlify 代理内部结构（proxy.js）

```
浏览器 GET /arcane-s1/arcane-s1-ep003.mp4   (可带 Range)
        │
        ▼
Netlify Edge 边缘节点（就近接入）
        │
        ├─ CORS / OPTIONS / __ping 健康端点直接应答
        ├─ 校验 tag、file 只含 [\w.-]（防路径穿越）
        ├─ 解析 Range → 对齐到 9MB 整块（CHUNK）
        │     ├─ 块命中 Cache API → 直接从缓存流式输出（不再回源）
        │     └─ 块未命中 → 回源拉整块（Range: cs-ce）→ 边流给浏览器边写入 Cache API
        │                      ├─ 第 1 跳：6s 超时  ── 失败/5xx/429 ──►  第 2 跳：25s 超时
        │                      └─ 只缓存完整 206 整块；客户端只要半块时不缓存
        ├─ 块缓存 key 带 ETag 版本：…/<idx>?v=<etag>，文件更新不会读到旧块
        ├─ HEAD / 后缀 Range / 多段 Range / 分块路径异常 → 直连透传兜底
        ▼
   流式输出 body → 浏览器（不整片读进内存）
```

**分块缓存（缓解 206 不能缓存的问题）**：
- Netlify Cache API 不能缓存 `206`，所以代理把浏览器的任意单段 Range 映射成若干 **9MB 整块**，每块以完整 `200` 存入 Cache API（`ah-video-chunks-v1`），返回给浏览器时再按请求的 `[start,end]` 裁剪首尾。
- 缓存 key：`https://ah-chunk.local/<tag>/<file>/<idx>?v=<etag>`；元数据 `{total, etag}` 存 `https://ah-meta.local/<tag>/<file>`（6h），块本身 30 天。
- Cache API 官方限制：每次调用最多 **100 次 lookup / 20 次 put**、单条响应 **≤10MB**（块 9MB 留余量）、**只在同区域共享**、**站点重新部署会清空**。代码里显式计数，超出后自动退回直连回源，不报错。
- 渐进预热：一次播放最多写入 20 个块（180MB）；再次播放时已缓存的块命中、接着缓存后面 20 块，几轮播放后整集（≤900MB）全部命中。

**直连透传（兜底）**：完整 200（无 Range）→ CDN 缓存 24h；带 Range 的 206 → `no-store`（防不同 Range 错位）；6s 首跳 + 25s 重试。

**设计目标**：缓解"大陆 → GitHub/AWS 国际段"的间歇性拥塞。实测瓶颈不在 Netlify 本身（Netlify 侧 20 次测速全成功、100MB 可跑到 10.7MB/s），而在国际回源段，因此用「6s 首跳快速判定 + 25s 重试」扛住秒级抖动，用「块级 Cache API」让已缓存块不回源。

### 3.5 定时心跳（GitHub Actions）

```
.github/workflows/netlify-keepwarm.yml      (cron 7,37 * * * *)
   ├── 1) GET  /__ping                         保持 Edge 函数实例常热
   └── 2) GET  /ghibli/spirited-away-2001.mp4  Range: 0-262143 (256KB)
            ×3 次重试                         保持"Netlify 边缘→GitHub"出口连接常热
```

两处心跳的分工：

| 心跳 | 位置 | 频率 | 保持热的是什么 |
|---|---|---|---|
| 播放页心跳 | `js/watch.js` keepAlive | 每集播放中 60s | **当前访客所在区域**的 Netlify 函数实例 |
| Actions 心跳 | GitHub Actions | 每 30 分钟 | Netlify 公共边缘实例 + 回源出口连接（访客空闲时也热） |

### 3.6 备用代理：Cloudflare Pages Function

`worker/pages-deploy/_worker.js`，同一个 `/<tag>/<file>` 协议，同样透传 Range。
国内 `*.pages.dev` 被解析到 LAX，速度差，所以排在反代之后，仅备用。
（历史：曾用 Workers，但本项目账号 workers.dev 有 1101 运行时故障，改用 Pages。）

---

## 4. 字幕链路（独立于视频代理）

```
data/animes/<id>.js  ─(可选 subtitles 字段)─┐
                                            ├─► AH.Subs.resolve()
assets/subs/index.json  (字幕清单) ─────────┘
        │ 值形式： "x.vtt" | { "1": "x-ep001.vtt" } | [ {src,label,lang}, ... ]
        ▼
assets/subs/*.vtt  (同站点静态托管，<track src="assets/subs/...">)
        ▼
播放页：textTracks[i].mode = hidden → 自绘字幕层；面板可切换语言，选择记忆在 localStorage
```

字幕走**和页面同一个 GitHub Pages 域名**，不经过任何视频代理；因为页面和字幕同源，不受 CORS 影响。

---

## 5. 数据流（从点击播放到出画）

```
① 首页 index.html
   └─ 加载 js/app.js + data/animes/index.js
       └─ 按 index.js 列表动态 <script> 加载 data/animes/*.js → registerAnime() 入 window.__ANIMES__
       └─ AH.normalize() 标准化：由 release 模板 + episodeCount 生成每集 {ep,title,url,sources}
          └─ 封面：assets/cover/<id>.jpg（失败沿封面链回退到 placeholder.svg）
② 点击某集 → watch.html?id=arcane-s1&ep=3
   └─ AH.findAnime(id) → 取 episode.sources（= buildSources 的数组）
   └─ startSources()：用第一源；HEAD 预热其余前 3 个源
   └─ startKeepAlive(当前源)：60s 心跳
   └─ <video> Range 请求 → 代理 → Releases → 出画
   └─ 进度写入 localStorage（animehub:watched:v1）；字幕 languages 记忆（animehub:sublang:v1）
```

---

## 6. 目录结构总览

```
animation/
├── index.html / watch.html          页面
├── css/style.css
├── js/
│   ├── common.js                    片库标准化 + buildSources(源顺序) + 字幕清单 + 进度存储
│   ├── app.js                       首页
│   ├── watch.js                     播放页 + 预热 + 心跳 + 字幕/切源
│   └── validate.js                  数据自检
├── data/
│   ├── site.js                      站点配置（repo / proxy / mirrors）
│   └── animes/
│       ├── index.js                 动漫索引
│       └── <id>.js                  ×33
├── assets/
│   ├── cover/                       封面 + 横幅
│   └── subs/                        字幕 vtt + index.json
├── worker/pages-deploy/_worker.js   Cloudflare Pages 代理（备用源）
├── proxy-candidates/
│   ├── deploy-repo/netlify/edge-functions/proxy.js      Netlify 代理（默认源）
│   ├── deploy-repo/.github/workflows/netlify-keepwarm.yml   30 分钟心跳
│   └── push_proxy.py                推送代理仓库
├── transcode_any.py                 视频转码（多音轨/HDR→720p mp4）
├── release_upload.py                上传到 Releases
└── add_anime.py                     加新动漫（数据+封面+登记）
```

---

## 7. 外部依赖与限额

| 组件 | 免费额度 | 用途 |
|---|---|---|
| GitHub Pages | 1GB 仓库 / 100GB 流量每月（建议） | 页面与封面、字幕 |
| GitHub Releases | 单文件 ≤2GB，仓库存储不限 | 视频 |
| Netlify Edge Functions | 免费计划每月 100 万次调用 | 视频代理（默认源） |
| Cloudflare Pages Functions | 每天 10 万请求 | 备用视频代理 |
| GitHub Actions | 公共仓库免费 | 30 分钟心跳 |

---

## 8. 故障排查速查

| 现象 | 先看哪里 | 处理 |
|---|---|---|
| 卡片无封面 | `assets/cover/<id>.jpg` 是否存在、命名是否等于 id | 换占位图正常即缺图 |
| 播放报错 4 | 源列表内所有源都失败 | 看 Releases tag/文件名是否和数据模板一致 |
| 起播很慢 / 拖动卡 | 当前源是否 Netlify、是否撞上国际段拥塞 | 手动切 gh-proxy；看 Actions 心跳运行记录 |
| 拖动后画面花 | 查代理是否对 206 返回了可缓存头 | proxy.js 必须 206 → `no-store` |
| 某集播了但没字幕 | `assets/subs/index.json` 是否有该 id、该集 | 登记到清单；同源无需 CORS |

---

## 9. 部署与运行时

### 9.1 每个组件部署在哪

| 组件 | 部署目标 | 计算由谁提供 | 部署方式 | 运行形态 |
|---|---|---|---|---|
| 网页 / JS / CSS / 封面 / 字幕 / 数据 | **GitHub Pages**（仓库 `yetanshixin/animation`，分支 `main`，目录 `/`） | GitHub 全球 CDN 静态节点 | `git push` 到 `main` | 纯静态文件，无可执行后端 |
| 视频 | **GitHub Releases** | GitHub 对象存储 | `release_upload.py` | 静态文件 |
| **主视频代理** | **Netlify** 站点 `anime-proxy-backup` | Netlify 边缘节点（Deno 运行时） | `proxy-candidates/push_proxy.py` 推送 `proxy-candidates/deploy-repo/netlify/` | **边缘函数**：随请求创建、随请求结束释放 |
| 备用视频代理 | **Cloudflare Pages** 项目 `anime-proxy-pages` | CF 边缘节点（V8 isolate） | `cd worker && wrangler pages deploy pages-deploy --project-name anime-proxy-pages --branch main` | **边缘函数** |
| 定时心跳 | **GitHub Actions** | GitHub 托管 runner | 推送到代理仓库的 `.github/workflows/` | 每 30 分钟跑一次临时任务 |
| 片库数据 | 本仓库 `data/` | — | 见 §2 | 随页面一起发布 |

> **没有常驻服务器**：整个站点没有一台需要开机、需要保活的服务器进程。前端是静态文件，代理是边缘函数，心跳是定时任务。

### 9.2 为什么代理不需要像 Render 那样"保活"

Render 的 Web Service 是**独立容器/进程**：空闲一段时间后平台会把实例回收（休眠），下次请求要重新拉镜像、启动进程、初始化框架，冷启动常见几秒到几十秒。

本项目的代理跑在 Netlify / Cloudflare 的**边缘函数**上，两者机制不同：

| | Render 容器 | Netlify Edge / CF Pages Functions |
|---|---|---|
| 运行单元 | 独立容器，一个服务一个实例 | 边缘节点里的小函数，节点上运行时由平台共享 |
| 空闲后 | 几分钟无请求即休眠、进程被杀 | **不存在"进程"可睡**：请求来就执行，执行完释放 |
| 冷启动是什么 | 拉镜像 → 起进程 → 应用初始化 | 函数入口执行一次（几十行 JS） |
| 冷启动耗时 | 几秒 ~ 几十秒 | ~0.1–0.9 秒（Netlify 实测 ~0.9s） |
| 为什么快 | — | 代码不到 150 行，无数据库连接池、无框架初始化；最慢的一步是建到 GitHub 的 TLS 连接 |

所以不是"不冷启动"，而是**冷启动成本只有几百毫秒，且不会被"不访问"放大**。

### 9.3 那心跳有什么意义

心跳和"防休眠"无关（边缘函数本来就不睡）。它解决的是另外两件事：

1. **压掉那 0.9 秒的首字节延迟**：函数实例和"边缘→GitHub"的出口连接保持热，Range 请求直接走已建立的连接。
2. **缓解国际段拥塞**：真正拖慢起播的是"大陆→GitHub/AWS"国际链路，心跳帮不上忙；能扛住秒级抖动的是 `proxy.js` 里的 6s 首跳超时 + 25s 重试。

| 心跳 | 保持热的是什么 | 频率 |
|---|---|---|
| 播放页（`js/watch.js`） | 当前访客所在区域的函数实例 | 播放中每 60s |
| GitHub Actions | 公共边缘实例 + 回源出口 | 每 30 分钟 |

### 9.4 未接入的代理实现

| 目录 | 平台 | 状态 |
|---|---|---|
| `proxy-candidates/deploy-repo/main.ts`、`proxy-candidates/deno/` | Deno Deploy | **未接入**：代码在，但 `buildSources` 里没有它；保留为候选 |
| `proxy-candidates/koyeb/` | Koyeb | **不可用**：Koyeb 已被 Mistral 收购，停止新建服务 |
| `worker/edgeone/` | 腾讯 EdgeOne | **未接入**：大陆加速区需 ICP 备案 |
| `worker/worker-simple.js`、`worker/worker.js` | Cloudflare Workers | **未使用**：本项目账号 workers.dev 有 1101 运行时故障，改用 Pages |
