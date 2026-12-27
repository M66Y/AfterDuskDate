# `deploy/` — 脱敏服务端配置与运维脚本

本目录将原本散落在会话临时目录（`scratch/`）中的服务端配置纳入版本控制。

> **安全红线**：本目录**不包含**任何真实密码、API 密钥、Cloudflare Tunnel Token、SQLite 数据库或音频文件。`/etc/twilight/env` 仅提供占位符模板 `env/twilight.env.example`。

## 目录清单

| 路径 | 对应 RK3566 路径 | 说明 |
| :--- | :--- | :--- |
| `api/twilight_api.py` | `/opt/twilight/twilight_api.py` | 加固版零依赖后端 API：留言、听歌代理、公开观测台 `/api/hit` & `/api/stats`、站长私有看板 `/api/owner/*`，以及私有每日简报 `/api/news` & `/api/news/refresh` |
| `api/test_twilight_api.py` | 本地测试 | API、采集与简报单元/HTTP 集成测试（21 项用例，`python -m unittest`） |
| `scripts/fetch-news.py` | `/opt/twilight/fetch-news.py` | 每日 12:30 由 `twilight-news.timer`（非 root `twilight`）运行：优先 IPv4 + 自动降级 Cloudflare Worker 中转，抓取 15 路信源（AI / 技术 / 终末地·星铁·绝区零·PUBG / 国际），去重去噪后调 DeepSeek 生成 10~15 条 JSON 写入 `/var/lib/twilight/news.db`，并经 QQ SMTP 465 推送全量 HTML 简报邮件 |
| `cloudflare/news-relay-worker.js` | Cloudflare Workers（绑定 `relay.afterdusk.date`） | 白名单 + 私有 Token 鉴权的免费海外信源抓取中转 Worker（用于打通 BBC World 等国内阻断源） |
| `scripts/install-news.sh` | 手动执行 | 私有每日简报 `/news/` 一键部署脚本（默认 dry-run，`--apply` 生效并自动执行信源 `--dry-run` 连通测试） |
| `scripts/collect-stats.py` | `/opt/twilight/collect-stats.py` | 每 5 分钟由 root 定时器运行：只读采集 `navidrome.db`、解析 `music_access.log`（`twilight_cf` 格式含 CF IP/地区）、巡检 `/var/backups/twilight` 快照、补充公网 IP 地区缓存 `geo_cache.json`，原子写入 `0640 twilight:twilight` |
| `scripts/install-stats.sh` | 手动执行 | 方案 A 观测台一键部署脚本（默认 dry-run，`--apply` 生效：按需生成 `TWILIGHT_ADMIN_TOKEN`、安装 API/采集器/定时器、更新 Nginx 并回滚保护、覆盖 `dist/` 并清理旧 `_astro/*`） |
| `env/twilight.env.example` | `/etc/twilight/env`（手动填写真实值并 `chmod 600`） | 环境变量模板（含 `TWILIGHT_ADMIN_TOKEN` 占位符） |
| `nginx/security-headers.conf` | `/etc/nginx/snippets/security-headers.conf` | 主站 6 个安全响应头（在每个含 `add_header` 的 `location` 中 `include`） |
| `nginx/music-security-headers.conf` | `/etc/nginx/snippets/music-security-headers.conf` | 音乐站 HSTS + Report-Only CSP（不重复 Navidrome 原生 4 个安全头） |
| `nginx/twilight.nginx` | `/etc/nginx/sites-available/twilight` | 双站点 Nginx 配置（`absolute_redirect off;`、移除 `www`、`location /audio/` 缓存、音乐站 `lang`/`theme-color`/`og:*` `sub_filter`） |
| `navidrome/navidrome.toml` | `/etc/navidrome/navidrome.toml` | 扫描改为 `@every 1h`，关闭真实路径上报、开发面板与插件 |
| `music/music.css` | `/var/www/twilight-music/music.css` | Navidrome 浅色晴空毛玻璃主题 |
| `systemd/*.service` / `*.timer` | `/etc/systemd/system/` | 非 root 加固服务单元（`User=twilight` / `User=navidrome`）、每周备份定时器与 5 分钟观测采集定时器（`twilight-stats.{service,timer}`） |
| `scripts/backup-twilight.py` | `/opt/twilight/backup-twilight.py` | 使用 SQLite 在线 `.backup()` 的快照脚本（预建 `0600`、`PRAGMA quick_check`、保留最近 4 份，不含凭据） |
| `scripts/p1-disable-vsftpd-and-check.sh` | 手动执行 | 检查 `vsftpd`、`40410` 端口与 `ufw` 状态；加 `--apply` 停用 `vsftpd` |
| `scripts/p1-apply-configs.sh` | 手动执行 | 备份并应用 P1 配置（含 `nginx -t` 回滚与 API 就绪重试）、启用备份定时器、清理 `_astro_old_bak` 与未引用 `_astro/*` |
| `scripts/p0-harden.sh` | 手动执行 | 创建非 root `twilight`/`navidrome` 账号、收紧全量权限、部署新版 `dist/`、`absolute_redirect off;` 与加固单元 |

## 在 RK3566 上执行（需 `sudo` 密码）

```bash
# 1. 从 Windows 上传 deploy/ 至 /tmp/twilight-deploy，dist/ 至 /tmp/twilight-dist
# 2. 巡检并停用 vsftpd
sudo bash /tmp/twilight-deploy/scripts/p1-disable-vsftpd-and-check.sh --apply

# 3. 备份并应用 P1 配置
sudo bash /tmp/twilight-deploy/scripts/p1-apply-configs.sh /tmp/twilight-deploy --apply

# 4. 执行 P0 加固（最小权限账号、收紧 777/666、上线最新 dist 与 Nginx）
sudo bash /tmp/twilight-deploy/scripts/p0-harden.sh /tmp/twilight-deploy /tmp/twilight-dist --apply

# 5. 部署方案 A 站点观测台（/stats/ + /owner/ + 5 分钟采集定时器）
sudo bash /tmp/twilight-deploy/scripts/install-stats.sh /tmp/twilight-deploy /tmp/twilight-dist --apply

# 6. 部署站长私有每日简报（/news/ + 每日 12:30 定时器 + QQ 邮箱推送）
sudo bash /tmp/twilight-deploy/scripts/install-news.sh /tmp/twilight-deploy /tmp/twilight-dist --apply
```

## 执行状态（2026-12-27）

- **P0 #1 / #2 / #3 / #4**：已全部上线并验证（`twilight`/`navidrome` 非 root 运行、`/etc/twilight/env` 隔离、`/archive` 相对 `301`、Always Use HTTPS、`POST []` → `400`、移除未启用 `www`）。
- **P1**：`vsftpd` 已停用、`40410` 已确认为 `tailscaled`、安全响应头与 `twilight-backup.timer` 已启用、Cloudflare `/audio/*` Cache Rule 已验证 `HIT`。
- **公开观测台（`/stats/`）与独立站长私有后台（`/owner/`）**：已全部上线并验证。
- **站长私有每日简报（`/news/` + 12:30 QQ 邮箱推送 + `relay.afterdusk.date`）**：已全部上线并验证（21 项单测通过、15 路信源 + Cloudflare Worker 私有中转、每日 12:30 `twilight-news.timer` 与 QQ SMTP 推送）。
