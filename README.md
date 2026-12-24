# 黄昏之时（afterdusk.date）

以《你的名字。》为灵感的个人空间与博客项目，使用 **Astro 5** 构建静态前端，部署于 **RK3566（Ubuntu 24.04.5 LTS）** 开发板，并通过 **Cloudflare Tunnel** 提供外网 HTTPS 访问。

- 主站：`https://afterdusk.date`
- 音乐站：`https://music.afterdusk.date`（自建 Navidrome `v0.66.0` + 浅色晴空毛玻璃主题）
- 维护文档：见 [docs/00-总览与名词解释.md](./docs/00-总览与名词解释.md)

---

## 本地运行与构建

需要 Node.js 18.20.8、20.3.0 或更高版本：

```sh
npm install
npm run dev       # 启动本地开发预览
npm run build     # 构建生产静态文件到 dist/
npm run preview   # 本地预览构建产物
```

> 增删或重命名 `src/content/notes/*.md` 后，建议先清理 `.astro/`、`dist/` 与 `node_modules/.astro/` 再执行 `npm run build`。

---

## 目录结构

- `src/pages/index.astro`：沉浸式首页（星空/黄昏切换、笔记精选、画廊轮播、轨迹、此刻近况、免登录留言板）
- `src/pages/archive.astro`：星轨时间线归档与分类/关键词检索
- `src/pages/notes/[slug].astro`：单篇笔记阅读页
- `src/pages/404.astro`：自定义 404 页面
- `src/content/notes/*.md`：笔记 Markdown 内容（分类：`折腾笔记` / `游戏` / `日常随笔`）
- `src/data/site.ts`：站主资料、歌单/书单/状态轮播池、画廊分类与屏蔽词配置
- `src/components/`、`src/layouts/`：共享布局、内页导航与免登录留言组件
- `src/styles/`：模块化样式（`base.css` / `components.css` / `home.css` / `inner.css`）
- `public/`：`site.js`、`sky-canvas.js`、`favicon.svg` 与图片资源
- `docs/`：RK3566 部署、维护、Cloudflare Tunnel、音乐库、排障与安全备份手册

---

## 主要特性

- **双主题视觉**：星空之夜与「黄昏之时」模式切换（状态保存在浏览器 `localStorage`）。
- **无登录全网留言板**：前端直连 RK3566 上的轻量 Python + SQLite API（`/api/comments`），支持屏蔽词过滤与 IP 冷却防刷；本地离线开发时自动兜底 `localStorage`。
- **此刻近况卡片**：接入 Open-Meteo 成都实时天气，并支持通过 `/api/now-playing` 同步自建 Navidrome 当前播放状态（未播放时回落至随机歌单池）。
- **完整运维文档**：`docs/` 目录包含架构图、连接方式、部署/维护流程、音频压缩规范、故障排查与安全备份清单。

---

## 隐私与安全说明

本仓库不包含任何服务端凭据、环境变量文件（`/etc/twilight/env`）、Cloudflare Tunnel Token、数据库文件或音频文件。如需自行部署，请参考 `docs/03-从零部署指南.md` 并自行配置敏感信息。
