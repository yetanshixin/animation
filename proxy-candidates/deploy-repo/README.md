# AnimeHub 备用视频代理
# 零搬运：视频永远只在 GitHub Releases，这里只是路过转发（补 CORS/Range）
#
# 同一仓库可部署到三个平台：
#   - Netlify  : 用 netlify.toml + netlify/edge-functions/proxy.js
#   - Deno Deploy: 入口 main.ts
#   - Koyeb    : 镜像 ghcr.io/denoland/deno:latest，命令 deno run --allow-net main.ts，端口 8000
