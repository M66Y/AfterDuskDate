# `deploy/` — 脱敏服务端配置与运维脚本

本目录将原本散落在会话临时目录（`scratch/`）中的服务端配置纳入版本控制。

> **安全红线**：本目录**不包含**任何真实密码、API 密钥、Cloudflare Tunnel Token、SQLite 数据库或音频文件。`/etc/twilight/env` 仅提供占位符模板 `env/twilight.env.example`。

## 目录清单

| 路径 | 对应 RK3566 路径 | 说明 |
| :--- | :--- | :--- |
| `api/twilight_api.py` | `/opt/twilight/twilight_api.py` | 加固版零依赖留言/听歌 API（WAL、线程锁、页面白名单、蜜罐、Origin 校验、全局限流、HEAD 支持、CST 时区、HMAC 盐化 `ip_hash`） |
| `api/test_twilight_api.py` | 本地测试 | API 单元与 HTTP 集成测试（`python3 -m unittest`） |
| `env/twilight.env.example` | `/etc/twilight/env`（手动填写真实值并 `chmod 600`） | 环境变量模板 |
| `nginx/security-headers.conf` | `/etc/nginx/snippets/security-headers.conf` | 主站 6 个安全响应头（在每个含 `add_header` 的 `location` 中 `include`） |
| `nginx/music-security-headers.conf` | `/etc/nginx/snippets/music-security-headers.conf` | 音乐站 HSTS + Report-Only CSP（不重复 Navidrome 原生 4 个安全头） |
| `nginx/twilight.nginx` | `/etc/nginx/sites-available/twilight` | 双站点 Nginx 配置（`absolute_redirect off;`、移除 `www`、`location /audio/` 缓存、音乐站 `lang`/`theme-color`/`og:*` `sub_filter`） |
| `navidrome/navidrome.toml` | `/etc/navidrome/navidrome.toml` | 扫描改为 `@every 1h`，关闭真实路径上报、开发面板与插件 |
| `music/music.css` | `/var/www/twilight-music/music.css` | Navidrome 浅色晴空毛玻璃主题 |
| `systemd/*.service` / `*.timer` | `/etc/systemd/system/` | 非 root 加固服务单元（`User=twilight` / `User=navidrome`）与每周备份定时器 |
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
```

## 执行状态（2026-12-25）

- **P0 #1 / #2 / #3 / #4**：已全部上线并验证（`twilight`/`navidrome` 非 root 运行、`/etc/twilight/env` 隔离、`/archive` 相对 `301`、Always Use HTTPS、`POST []` → `400`、移除未启用 `www`）。
- **P1**：`vsftpd` 已停用、`40410` 已确认为 `tailscaled`、安全响应头与 `twilight-backup.timer` 已启用、Cloudflare `/audio/*` Cache Rule 已验证 `HIT`。
