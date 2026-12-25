<div align="center">

# 黄昏之时 · AfterDusk

*如果醒来后总会忘记，那就把这一刻系成红绳，留在天光里。*

基于 **Astro 5** 构建、自托管于 **RK3566** 开发板的个人空间与博客。  
主站与自建 **Navidrome** 音乐站均通过 **Cloudflare Tunnel** 提供公网 HTTPS 访问。

<p>
  <a href="https://afterdusk.date"><img src="https://img.shields.io/badge/Live-afterdusk.date-d94858?style=flat-square&logo=cloudflare&logoColor=white" alt="Live Site" /></a>
  <a href="https://music.afterdusk.date"><img src="https://img.shields.io/badge/Music-Navidrome_v0.66.0-5b8fd9?style=flat-square&logo=musicbrainz&logoColor=white" alt="Navidrome Music" /></a>
  <img src="https://img.shields.io/badge/Astro-5.x-ff5d01?style=flat-square&logo=astro&logoColor=white" alt="Astro 5" />
  <img src="https://img.shields.io/badge/Host-RK3566_Ubuntu_24.04-e95420?style=flat-square&logo=ubuntu&logoColor=white" alt="RK3566 Ubuntu" />
  <img src="https://img.shields.io/badge/API-Python_3_%2B_SQLite-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python SQLite" />
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="MIT License" /></a>
</p>

<p>
  <a href="https://afterdusk.date">在线访问</a> ·
  <a href="https://music.afterdusk.date">音乐站</a> ·
  <a href="./docs/00-总览与名词解释.md">文档目录</a> ·
  <a href="./docs/03-从零部署指南.md">从零部署</a> ·
  <a href="./docs/06-故障排查手册.md">故障排查</a>
</p>

<br />

<img src="./public/images/hero.jpg" alt="黄昏之时主视觉" width="88%" />

</div>

---

## ✨ 项目亮点

| 模块 | 说明 |
| :--- | :--- |
| **双主题视觉** | 支持「星空之夜」与「黄昏之时」切换，偏好持久化于浏览器 `localStorage` |
| **星轨归档与阅读页** | 浅色晴空毛玻璃排版，支持分类筛选（折腾笔记 / 游戏 / 日常随笔）、关键词搜索、字号切换与阅读进度条 |
| **收藏画廊** | 支持「二次元 / 生活记录 / 游戏」分区筛选、自动轮播与全屏灯箱预览 |
| **全网免登录留言** | 直连 RK3566 上零依赖 Python + SQLite API（`/api/comments`），内置屏蔽词过滤与 IP 冷却防刷；本地开发离线时自动回退 `localStorage` |
| **此刻近况与实时听歌** | 接入 Open-Meteo 实时天气，并通过 `/api/now-playing` 同步自建 Navidrome 当前播放状态（未播放时回落至随机歌单池） |
| **悬浮背景音乐（BGM）** | 全站常驻可暂停悬浮播放器（`katawaredoki.m4a`，`transition:persist` 跨页不断音，`preload="none"` + `localStorage` 记忆静音，音频文件仅部署于服务端、不入公开仓库） |
| **音乐站主题定制** | 通过 Nginx `sub_filter` 非侵入式注入浅色晴空毛玻璃 CSS，不改动 Navidrome 本体 |

---

## 🏗 系统架构

```mermaid
flowchart LR
    Visitor["访客浏览器"]
    CF["Cloudflare\nDNS · HTTPS · Tunnel"]

    subgraph Board["RK3566 · Ubuntu 24.04.5 (arm64)"]
        CFD["cloudflared\n(IPv4 + HTTP/2)"]
        Nginx["Nginx (:80)\n域名分流与 CSS 注入"]
        Static["Astro 静态站\n/var/www/twilight"]
        API["twilight-api\n127.0.0.1:8787"]
        ND["Navidrome\n127.0.0.1:4533"]
        DB["SQLite\ncomments.db"]

        CFD --> Nginx
        Nginx -->|"afterdusk.date /"| Static
        Nginx -->|"afterdusk.date /api/"| API
        Nginx -->|"music.afterdusk.date"| ND
        API --> DB
        API -->|"getNowPlaying"| ND
    end

    Visitor <-->|"HTTPS"| CF
    CF <-->|"加密长连接"| CFD
```

---

## 🚀 本地运行与构建

环境要求：**Node.js `18.20.8` / `20.3.0` 或更高版本**

```sh
# 1. 安装依赖
npm install

# 2. 启动本地开发预览
npm run dev

# 3. 构建生产环境静态文件到 dist/
npm run build

# 4. 本地预览构建产物
npm run preview
```

> [!TIP]
> 增删或重命名 `src/content/notes/*.md` 后，建议先清理 `.astro/`、`dist/` 和 `node_modules/.astro/` 再执行 `npm run build`，避免 Astro 5 内容集合缓存残留旧条目。

---

## 📁 目录结构

```text
AfterDuskDate/
├── astro.config.mjs       # 站点地址与本地 dev 仅监听 127.0.0.1
├── deploy/                # 脱敏服务端配置与运维脚本（API、Nginx、Navidrome、备份定时器）
├── docs/                  # RK3566 部署、维护、排障、安全备份与学习文档（共 9 篇）
├── public/                # 静态资源（site.js、sky-canvas.js、robots.txt、manifest、图标、images/）
├── src/
│   ├── components/        # 共享组件（InnerNav、Comments）
│   ├── content/notes/     # 笔记 Markdown 目录
│   ├── content.config.ts  # 内容集合与分类校验
│   ├── data/site.ts       # 站点信息、轮播池、画廊与屏蔽词配置
│   ├── layouts/           # 公共布局、SEO 元标签与 View Transitions
│   ├── pages/             # 首页 / 归档 / 笔记详情 / 404 / sitemap / rss
│   └── styles/            # 模块化样式（base / components / home / inner）
├── package.json
└── README.md
```

---

## 📚 文档导航（`docs/`）

完整的部署、连接、运维与排障资料见 `docs/` 目录，所有命令均标明执行终端（`[Windows PowerShell]` / `[RK3566 终端]`）并配有 Mermaid 流程图：

| 文档 | 适用场景 |
| :--- | :--- |
| [00 · 总览与名词解释](./docs/00-总览与名词解释.md) | 架构图、请求时序图、目录对照表与核心术语说明 |
| [01 · 连接与基础操作](./docs/01-连接与基础操作.md) | USB ADB / 局域网 SSH / Tailscale、常用 Linux 命令 |
| [02 · 域名与 Cloudflare 面板操作](./docs/02-域名与Cloudflare面板操作.md) | Tunnel 路由、缓存机制与 `?v=` 版本号规则 |
| [03 · 从零部署指南](./docs/03-从零部署指南.md) | 完整复现 Astro、Nginx、API、Navidrome 与 Tunnel |
| [04 · 日常维护与更新](./docs/04-日常维护与更新.md) | 更新主站与主题、管理留言、修改密码与日志巡检 |
| [05 · 音乐库与音频处理](./docs/05-音乐库与音频处理.md) | `ffmpeg` 压制 AAC `192k`、无损改标签、收藏与计次规则 |
| [06 · 故障排查手册](./docs/06-故障排查手册.md) | 12 条实战排障记录（`1033/502`、缓存、ADB、样式等） |
| [07 · 安全与备份清单](./docs/07-安全与备份清单.md) | 权限红线、敏感信息隔离、ADB 备份与恢复 |
| [08 · 学习笔记与进阶路线](./docs/08-学习笔记与进阶路线.md) | 知识地图与后续升级方向 |

---

## 🔒 隐私与安全说明

> [!NOTE]
> 本仓库**不包含**任何服务端凭据、环境变量文件（`/etc/twilight/env`）、Cloudflare Tunnel Token、SQLite 数据库或本地音频文件。如需自行部署，请按 [03 · 从零部署指南](./docs/03-从零部署指南.md) 自行配置凭据并保持 `chmod 600`。

---

## 📄 开源协议

本项目源代码与文档基于 [MIT License](./LICENSE) 开源（Copyright © 2026 Johnny Lin / M66Y）。  
仓库内 `public/images/` 中的壁纸图片与个人文字/站点标识仅用于本项目展示，版权归原作者所有，二次使用时请替换为自己的素材。

---

<div align="center">
  <sub>© 2026 林（Johnny Lin）· 黄昏之时 · <i>Until we meet again.</i></sub>
</div>
