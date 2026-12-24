# 弹幕静态数据

把只读弹幕放在这里，前端 `js/danmaku.js` 会在播放时按集自动加载：

```
assets/danmaku/<动漫id>/<集号>.json     # TV：例 assets/danmaku/mob-psycho-100/1.json
assets/danmaku/<动漫id>.json            # 单集/剧场版：例 assets/danmaku/spirited-away-2001.json
```

格式（两种都支持）：

```json
[
  {"t": 12.3, "text": "2333", "mode": 0, "color": "#fff"},
  {"t": 45.0, "text": "名场面", "mode": 1, "color": "#ffe066"},
  [61.5, "简化写法（默认滚动白色）"]
]
```

- `t`：出现时间（秒）
- `mode`：`0` 滚动（默认）、`1` 顶部固定、`2` 底部固定
- `color`：十六进制颜色

用户在播放页发的弹幕默认存在浏览器 localStorage；若 `data/site.js` 的 `danmaku.provider = "edge"`，
会同时写入共享弹幕接口 `POST <endpoint>/<id>/<ep>`（当前接在 Netlify Edge Function `/dm/`，数据存 Netlify Blobs）。
