# 手动加新番剧 · 操作手册

面向自己动手传片的场景。以「加一部 TV 番《轻音少女》第一季 13 集」为例，最后附剧场版做法。

---

## 0. 一次性准备（只做一次）

确认 ffmpeg 可用：

```bash
pip install imageio-ffmpeg
```

脚本路径在 `transcode_any.py` 顶部，如果换了 Python 环境，改这一行：

```python
FFMPEG = r"D:/develop/Python/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v9.0.2.exe"
```

**打开代理**（7897）。GitHub 直连不稳，转码不受影响，但上传需要。

---

## 1. 转码：把片源压到 2GB 以内

GitHub Releases 单文件硬上限 **2GB**，超过传不上去。720p 一般够看，也够小。

### 单部剧场版

```bash
python transcode_any.py "D:/片子/你的名字.mkv"
```

### 整季 TV（目录）

```bash
python transcode_any.py "D:/片子/轻音少女S1/"
```

输出到 `_transcoded/`，每部一个 mp4。

### 常用参数

| 参数 | 作用 | 什么时候用 |
|---|---|---|
| `--max-gb 1.85` | 大小上限（默认 1.85） | 想留余量 |
| `--height 720` | 分辨率（默认 720） | 片源太糊可降 480 |
| `--cpu` | 不用显卡，走 CPU | 显卡被占用 / 转码花屏时 |
| `--test-seconds 30` | 只转 30 秒 | **改参数后先试这个** |

**先试跑再全转：**

```bash
python transcode_any.py "D:/片子/轻音少女S1/" --test-seconds 30
```

看一眼输出大小和画面，没问题再跑全量。

### 转完检查

```bash
ls -la _transcoded/
```

每个文件都应小于 1.85GB。脚本会直接标 `[超限！]` 提醒。

> 已经小于 2GB 的 mp4 会被**直接复制**，不重新编码，很快。

---

## 2. 上传到 GitHub Releases

```bash
python release_upload.py <tag> _transcoded/*.mp4
```

`<tag>` 是分组名，随便起，但**要好记**，因为数据文件里要写它。

| 场景 | 建议 tag |
|---|---|
| 吉卜力系列 | `ghibli`（已存在） |
| 2024 秋季番 | `tv-2024-q4` |
| 某部剧场版合集 | `movies-2024` |

**用新 tag 不用建 Release**，脚本会自动创建。

### 单独传一个

```bash
python release_upload.py tv-2024-q4 "_transcoded/轻音少女 第01话.mp4"
```

### 改名上传（源文件名太乱时）

```bash
python release_upload.py tv-2024-q4 "_transcoded/乱码名字.mkv@@k-on-s1-ep001.mp4"
```

`@@` 前面是本地路径，后面是线上文件名。

### 断点续传

脚本会跳过已存在的 asset，直接重跑同一条命令即可。

> **注意**：如果上次传到一半被中断，线上会留下 `starter` 状态的残缺 asset，脚本会误判"已存在"而跳过。去 Releases 页面删掉那个残缺文件再重跑。

---

## 3. 加数据文件（页面才认得出）

一条命令生成数据文件 + 处理封面 + 登记索引：

### TV 番

```bash
python add_anime.py \
  --id k-on-s1 \
  --title "轻音少女 第一季" \
  --title-en "K-On! Season 1" \
  --year 2009 \
  --season 春 \
  --genres 日常,音乐,校园 \
  --studio "京都动画" \
  --rating 8.9 \
  --summary "四个女生组建轻音部，用音乐填满高中时光。" \
  --episodes 13 \
  --tag tv-2024-q4 \
  --file "k-on-s1-ep{ep3}.mp4" \
  --cover "D:/封面/kon.jpg"
```

**关键参数：**

| 参数 | 说明 |
|---|---|
| `--id` | 唯一标识，只能是**小写字母、数字、连字符**。也是封面文件名 |
| `--episodes` | 集数，决定 TV 还是剧场版 |
| `--tag` | 跟第 2 步上传用的 tag **必须一致** |
| `--file` | 线上文件名模板。`{ep3}`→`001`，`{ep2}`→`01`，`{ep}`→`1` |
| `--cover` | 封面原图路径，自动裁成海报 + 横幅 |

### 剧场版

```bash
python add_anime.py \
  --id your-name-2016 \
  --title "你的名字。" \
  --year 2016 \
  --genres 奇幻,恋爱 \
  --studio "CoMix Wave" \
  --rating 8.4 \
  --summary "少年少女交换身体的故事。" \
  --tag movies-2024 \
  --file "your-name-2016.mp4" \
  --cover "D:/封面/yourname.jpg"
```

单集不用写 `--episodes`，自动判定为剧场版。

### 生成结果

1. `data/animes/<id>.js` —— 数据文件
2. `assets/cover/<id>.jpg` + `<id>-banner.jpg` —— 封面
3. `data/animes/index.js` 自动加一行

### 只换封面

```bash
python add_anime.py --id k-on-s1 --cover-only "D:/新封面.jpg"
```

### 集名（TV 自动查）

TV 番在上面的 `add_anime.py` 命令里会**自动按标题+年份到 Bangumi 查分集标题并填好**（像封面一样自动）。查不到时按下面补：

```bash
# 列出所有缺集名的 TV
python fill_episode_titles.py --scan

# 自动查询并补齐全部缺集名的 TV
python fill_episode_titles.py --scan --fix

# 只补某一部；匹配不准时手动指定 Bangumi 条目 id
python fill_episode_titles.py --id k-on-s1
python fill_episode_titles.py --id k-on-s1 --bgm-id 12345
```

- 匹配规则：名字归一后互相包含 + 年份（当年/次年）吻合；支持「第二季 / Part 2 / R2」后缀自动拼接多条目
- 也支持手动给：`--titles "第1话名|第2话名|..."`（`--force` 覆盖已有集名）
- 特摄等非动画条目会自动尝试 Bangumi 三次元（type=6）分类
- 仅补空缺：已有集名不会被覆盖

---

## 4. 本地预览

```bash
python -m http.server 8792
```

浏览器打开 <http://127.0.0.1:8792/index.html>

**必看两件事：**

1. 卡片有没有出现、封面对不对
2. 按 **F12** 看控制台有没有红字 —— `validate.js` 会把数据错误打出来

> 常见报错：
> - `有 13 集，但 release.file 里没有 {ep} 占位符` → `--file` 写错了
> - `缺少 release.file` → 没传 `--file`
> - `id 重复` → 换个 `--id`
> - `未知字段 "xxx"` → 字段名拼错

点进一部片子，确认视频能播、能拖进度条。

---

## 5. 推送上线

```bash
git add -A
git commit -m "feat: 加入轻音少女第一季"
git -c http.proxy=http://127.0.0.1:7897 push origin main
```

等 1~2 分钟，GitHub Pages 自动部署。

打开 <https://yetanshixin.github.io/animation/> 确认。

---

---

## 推荐：一条命令入库（ingest.py）

> 上面的手动流程仍然可用；这一节是自动化版本，一次完成元数据/封面/字幕/转码/上传/数据/总时长。

### 1. 写一个配置（可选）

不写也行，直接命令行参数；想复用就把参数放进 `_ingest/<id>/args.txt`（每行一个参数）。

### 2. 一条命令做完

```bash
# TV：源目录里 N 集视频，自动识别内封/外挂字幕、自动查豆瓣+Bangumi
python ingest.py --id k-on-s1 --title "轻音少女 第一季" --year 2009     --src "D:/片子/轻音少女S1" --episodes 13 --genres 日常,音乐,校园 --studio 京都动画
```

```bash
# 剧场版
python ingest.py --id your-name-2016 --title "你的名字。" --year 2016 --src "D:/片子/你的名字.mkv"
```

它会自动：

| 步骤 | 做什么 |
|---|---|
| 元数据 | 豆瓣查评分/简介/海报；Bangumi 查集名（简繁转简体） |
| 封面 | 下载海报 → `assets/cover/<id>.jpg` + 横幅；`--cover 本地图` 可指定 |
| 字幕 | 内封 ASS/SRT 或 `--subs-dir` 外挂字幕 → 自动分正文/歌词（简日双语合并）→ VTT + 字幕索引 |
| 转码 | 按规范：1080p 3500k / 4K 5000k，1.80GiB 预算；伪 MP4（Annex-B）自动抽流重编码；已完成自动跳过 |
| 上传 | 建 Release、直连 IP、断点续传、校验大小（`--no-upload` 可跳过） |
| 数据 | `data/animes/<id>.js` + `index.js` + `data/durations.js`（总时长） |

### 3. 常用选项

| 参数 | 说明 |
|---|---|
| `--tag` | Release 名（默认 = id） |
| `--file` | 线上文件名模板（默认 `<id>-ep{ep3}.mp4`） |
| `--height` / `--vcap` | 强制分辨率 / 码率上限 |
| `--sub-mode auto\|embedded\|folder\|none` | 字幕来源 |
| `--subs-dir DIR` | 外挂字幕目录 |
| `--episode-titles FILE` | 手动指定集名 JSON（`{"1": "标题"}`） |
| `--cover-bgm` | 封面用 Bangumi 图（默认豆瓣） |
| `--no-transcode` / `--no-upload` | 只做前半段 |

### 4. 后台跑 + 监工

```bash
# 完成前面步骤后，后台转码上传（断点续传）
python watchdog.py ingest 2>&1 &
```

`uploader.py` 还提供校验和通用监工：

```bash
python uploader.py verify <tag1> <tag2>     # 校验资产数量与大小
python uploader.py watchdog <脚本名> --done "全部流程结束"
```

### 5. 单独查元数据

```bash
python meta_fetch.py --title "灵能百分百" --year 2016      # 评分/简介/海报/集名
```

---

## 快速对照表

```bash
# 1. 转码（先试 30 秒）
python transcode_any.py "D:/片子/轻音少女S1/" --test-seconds 30
python transcode_any.py "D:/片子/轻音少女S1/"

# 2. 上传
python release_upload.py tv-2024-q4 _transcoded/*.mp4

# 3. 生成数据
python add_anime.py --id k-on-s1 --title "轻音少女 第一季" --year 2009 \
  --episodes 13 --tag tv-2024-q4 --file "k-on-s1-ep{ep3}.mp4" --cover "D:/封面/kon.jpg"

# 4. 预览
python -m http.server 8792

# 5. 推送
git add -A && git commit -m "feat: 加入轻音少女第一季"
git -c http.proxy=http://127.0.0.1:7897 push origin main
```

---

## 踩过的坑

| 现象 | 原因 | 解决 |
|---|---|---|
| 上传 404 | DNS 污染，上传域名解析错 | 已内置 IP 固定，无需处理 |
| 上传 422 / 超时 | GitHub 边缘节点抖动 | 脚本自动重试 3 次，仍失败就重跑 |
| 线上是 `starter` 状态 | 上传中断留下的残缺 asset | Releases 页面删掉后重传 |
| 页面卡片不出现 | 忘了登记 index.js | `add_anime.py` 会自动登记 |
| 视频播不了 | 传的是 mkv | 用 `transcode_any.py` 转成 mp4 |
| 所有集指向同一文件 | `--file` 没写 `{ep}` 占位符 | 改了重新生成数据文件 |
| 转码超 2GB | 片太长或 `--max-gb` 设太高 | 降 `--height 480` 或 `--max-gb 1.7` |

---

## 配额提醒

GitHub Releases 单 tag 已存 45GB（吉卜力）。**按系列/季度分 tag**，别全塞一个：

- `ghibli` — 吉卜力 28 部
- `tv-2024-q4` — 2024 秋季番
- `movies-2024` — 2024 剧场版

代理按 `/<tag>/<file>` 路由，分 tag 不需要改任何代码。
