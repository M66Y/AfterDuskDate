# 02 · 域名与 Cloudflare 面板操作

本文档说明 `afterdusk.date` 域名、Cloudflare Tunnel 路由规则、HTTPS、缓存机制以及面板常用操作步骤。

---

## 1. 流量走向与路由映射图

```mermaid
flowchart LR
    U1["访客访问\nhttps://afterdusk.date"]
    U2["站主访问\nhttps://music.afterdusk.date"]

    subgraph CF["Cloudflare Zero Trust / 隧道面板"]
        R1["路由 1: afterdusk.date\n→ http://127.0.0.1:80"]
        R2["路由 2: music.afterdusk.date\n→ http://127.0.0.1:80"]
    end

    subgraph RK["RK3566 Nginx (:80)"]
        S1["server_name afterdusk.date\n(静态站 + /api/ 反代)"]
        S2["server_name music.afterdusk.date\n(CSS 注入 + :4533 反代)"]
    end

    U1 --> R1 --> S1
    U2 --> R2 --> S2
```

> **为什么两条路由都指向 `127.0.0.1:80`？**  
> 因为 Nginx 监听在 `80` 端口，并通过 HTTP 请求头里的 `Host`（即域名）区分 `afterdusk.date` 与 `music.afterdusk.date`。这样 `music.afterdusk.date` 才能经过 Nginx 的 `sub_filter` 注入自定义主题 CSS，而不需要暴露 `4533` 端口。

---

## 2. Cloudflare 面板导航路径

登录 [Cloudflare 控制台](https://dash.cloudflare.com/) 后，常见功能入口如下：

```mermaid
flowchart TD
    Home["Cloudflare 控制台首页"]
    Dom["域名 (Domains) → afterdusk.date"]
    DNS["DNS → 记录"]
    Cache["缓存 (Caching) → 配置 / 清除缓存"]
    SSL["SSL/TLS → 概述"]
    Net["网络 (Network) → 隧道 (Tunnels)"]
    TunnelDetail["选择 rk3566-afterdusk 隧道"]
    Routes["路由 (Routes) → 已发布的申请"]

    Home --> Dom
    Dom --> DNS
    Dom --> Cache
    Dom --> SSL
    Home --> Net --> TunnelDetail --> Routes
```

---

## 3. 查看隧道健康状态

进入 **网络 → 隧道 → 对应隧道概览**，正常状态应满足：
- **状态**：绿色「健康」（Healthy）
- **活动副本**：`1`（表示 RK3566 上的 `cloudflared.service` 正在在线连接）
- **路由**：至少 `2` 条（`afterdusk.date` 与 `music.afterdusk.date`）

如果状态显示异常或副本为 `0`，到 RK3566 检查服务：

**`[RK3566 终端]`**

```bash
systemctl status cloudflared.service --no-pager
journalctl -u cloudflared.service -n 40 --no-pager
```

---

## 4. 新增一条子域名服务（操作流程）

假设以后你要在 RK3566 上新增一个服务（例如监听 `127.0.0.1:9000` 的新应用）：

```mermaid
flowchart TD
    Step1["1. RK3566 启动新服务 (仅监听 127.0.0.1:端口)"]
    Step2["2. 打开 Cloudflare → 网络 → 隧道 → 路由 → 添加路线"]
    Step3["3. 选择类型: 已发布的申请 (Published Application)"]
    Step4["4. 填子域名 + 选域名 afterdusk.date + 填服务网址"]
    Step5["5. 保存 (Cloudflare 自动创建 DNS CNAME 记录)"]
    Step6["6. 浏览器访问新子域名验证 HTTPS"]

    Step1 --> Step2 --> Step3 --> Step4 --> Step5 --> Step6
```

### 当前已配置的路由与子域名清单

| 子域名 | 域名 | 完整主机名 | 后端/服务指向 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| （留空） | `afterdusk.date` | `afterdusk.date` | Tunnel → `http://127.0.0.1:80` | 主站静态页 + `/api/` 后端（含 `/stats/`、`/owner/`、`/news/`） |
| `music` | `afterdusk.date` | `music.afterdusk.date` | Tunnel → `http://127.0.0.1:80` | 经 Nginx 注入主题后转 `:4533`（Navidrome） |
| `relay` | `afterdusk.date` | `relay.afterdusk.date` | Cloudflare Worker (`afterdusk-news-relay`) | 私有白名单信源中转（需 `X-Relay-Token`，供 RK3566 拉取 BBC 等海外源） |

### 何时填 `:80`，何时填服务端口？
- **需要 Nginx 分流、自定义响应头或注入 CSS/JS**：服务网址填 `http://127.0.0.1:80`，同时在 `/etc/nginx/sites-available/twilight` 中新增一个 `server_name 新子域名;` 块。
- **纯独立应用、无需 Nginx 加工**：可直接填 `http://127.0.0.1:实际端口`。

---

## 5. Cloudflare 缓存机制与防旧版坑

本项目曾出现「代码已更新推送到开发板，但用户端仍运行旧版 JS/CSS」的问题，核心原因是 Cloudflare 默认会缓存 `.js` / `.css` 等静态资源（例如返回 `Cache-Control: max-age=14400`，即 **4 小时**）。

```mermaid
flowchart LR
    Edit["修改 site.js / sky-canvas.js / music.css"]
    Bump["递增引用版本号 ?v=YYYYMMDD-N"]
    Deploy["推送到 RK3566 并重载 (若改了 Nginx)"]
    Req["访客请求新 URL (?v= 新值)"]
    Fresh["Cloudflare 判定为新资源 → 回源拉取最新版"]

    Edit --> Bump --> Deploy --> Req --> Fresh
```

### 缓存策略对照表

| 资源类型 | Nginx 响应头 | Cloudflare 行为 | 更新后必须做的操作 |
| :--- | :--- | :--- | :--- |
| HTML 页面（`/`、`/archive/`） | `no-cache` | 每次协商验证 | 刷新页面即可 |
| `/_astro/*`（Astro 构建产物） | `public, immutable`（365 天） | 强缓存 | 无需手动改，Astro 会自动生成新文件名哈希 |
| `/images/*` | `public, max-age=2592000`（30 天） | 强缓存 | 若同名覆盖图片，需去面板清除缓存或换文件名 |
| `/audio/*`（悬浮 BGM `katawaredoki.m4a`） | `public, max-age=2592000`（30 天，已上线） | 已配 Cache Rule，`cf-cache-status: HIT` | 更新音频时递增 `Layout.astro` 中的 `?v=YYYYMMDD-N` |
| `/site.js`、`/sky-canvas.js` | `no-cache, must-revalidate` | **可能覆盖为 `max-age=14400`** | **必须递增 `Layout.astro` 中的 `?v=YYYYMMDD-N`** |
| `/_twilight/music.css` | `no-cache, must-revalidate` | 按 URL 缓存/重验证 | **必须递增 `twilight.nginx` 中的 `?v=YYYYMMDD-N`** |
| `/api/*` | `no-store`（后端返回） | 不缓存 | 无需操作 |

### 为 `/audio/*` 配置 Cloudflare Cache Rule（已于 2026-12-25 完成并验证 `HIT`）
Cloudflare 默认不会缓存 `.m4a` 音频文件，已在控制台添加规则：
1. 进入 **缓存（Caching）→ Cache Rules → Create rule**。
2. 匹配条件：`URI Path` **starts with** `/audio/`（可按需同时限定主机名 `afterdusk.date`）。
3. 缓存资格：选择 **Eligible for cache**，Edge TTL 设为 **30 days / 1 month**。
4. 实测验证：`curl.exe -sI "https://afterdusk.date/audio/katawaredoki.m4a?v=20261225-1"` 返回 **`cf-cache-status: HIT`**（4.07 MB 完整拉取从 `14.63s` 降至 `1.25s`）。

### 手动清除 Cloudflare 缓存（备用）
如果覆盖了同名图片等没有 `?v=` 参数的资源：
1. 进入 Cloudflare 控制台 → 选中 `afterdusk.date`。
2. 左侧 **缓存（Caching）→ 配置（Configuration）**。
3. 选择 **自定义清除（Custom Purge）**，填入完整 URL（推荐，不影响其他资源缓存），或仅在必要时使用「清除所有内容」。

---

## 6. 中国大陆网络环境特别说明

`cloudflared` 在国内直连 Cloudflare 边缘节点时，默认的 IPv6 或 QUIC（UDP 7844）协议容易超时导致服务启动失败（报错 `Job for cloudflared.service failed because a timeout was exceeded`）。

因此 RK3566 上的 `cloudflared.service` 固定使用了以下参数：

| 参数 | 作用 |
| :--- | :--- |
| `--no-autoupdate` | 禁止自动更新二进制，避免国内拉取更新失败或版本突变 |
| `--edge-ip-version 4` | 强制使用 IPv4 连接边缘节点，规避 IPv6 不通超时 |
| `--protocol http2` | 强制使用 TCP HTTP/2，规避 UDP QUIC 被限速/丢包 |
| `--token-file /etc/cloudflared/token` | 从受保护文件读取隧道 Token，避免明文出现在命令行或文档中 |
| `TimeoutStartSec=60` | 将 systemd 启动超时放宽至 60 秒 |

同时 `/etc/resolv.conf` 配置了国内可用 DNS（`223.5.5.5`、`114.114.114.114`、`1.1.1.1`）。

---

## 7. Cloudflare 边缘安全、GeoIP 与 Worker 中转配置（已上线）

### 7.1 访客地区请求头（Managed Transforms）
为让 `/owner/` 私有看板零延迟显示访客省市地区，已在 Cloudflare 开启免费托管转换：
- **入口（新版面板）**：**Rules → Settings → Managed Transforms**（或左上角 `Ctrl + K` 搜索 `Managed Transforms`）。
- **操作**：在 **HTTP request headers** 中开启 **`Add visitor location headers`**，Cloudflare 会在每次请求头中注入 `CF-IPCountry`、`CF-Region`、`CF-IPCity`，经 Nginx 转发给 `twilight-api`。

### 7.2 AI 爬虫拦截与 Bot Fight Mode（保护热点回源流量）
Cloudflare Free 计划本身不按流量计费，但未命中缓存的爬虫请求会回源消耗 RK3566 所连平板/手机热点的流量。已在边缘开启两项免费拦截：
- **Security → Overview（Bot traffic）**：
  - **`Bot fight mode`**：开启（在边缘挑战恶意自动化机器人）；
  - **`Training`（AI 训练爬虫）**：设为 **`Block`**；
  - **`Search`（谷歌/必应等搜索引擎）**：保持 **`Allow (do not block)`**。
- **AI Crawl Control → Overview**：开启 **`Enable Bot Preference Sync`**，自动将拦截策略同步至 `robots.txt` 头部。

### 7.3 私有海外信源中转 Worker（`relay.afterdusk.date`）
- **源码**：[deploy/cloudflare/news-relay-worker.js](../deploy/cloudflare/news-relay-worker.js)（仅放行白名单域名 + 校验 `X-Relay-Token`，无 Token 返回 `401`）。
- **部署要点**：
  1. 在 **Compute → Workers & Pages → + Create application** 创建 `afterdusk-news-relay`（**不要**开启 `Protect with Cloudflare Access`，否则脚本请求会被拦成网页登录）。
  2. **Domains → + Add Domain**：两步选择，先点 `afterdusk.date`，再填子域名前缀 `relay`（`Production`），并关闭默认的 `*.workers.dev` 入口（国内网络无法直连 `workers.dev`）。
  3. **Settings → Variables and Secrets**：添加 Secret 类型环境变量 **`RELAY_TOKEN`**（值与 RK3566 `/etc/twilight/env` 中的 `NEWS_RELAY_TOKEN` 一致）。

### 7.4 公网真实 DNS 解析与本机 Fake-IP 差异
2026-12-28 通过 Cloudflare DoH（加密 DNS）实测，`afterdusk.date`、`music.afterdusk.date`、`relay.afterdusk.date` 均解析为 Cloudflare 公网 Anycast 边缘节点 IP（IPv4：`104.21.70.172` / `172.67.138.7`，IPv6：`2606:4700:...`），**完全隐藏了家庭宽带、平板热点与 RK3566 的真实 IP**。

> **排障提示**：在开启 Clash Verge（`any:53` DNS 劫持）的 Windows 电脑上直接执行 `nslookup` 或 `Resolve-DnsName`，会看到代理软件分配的虚拟网段 `198.18.x.x`（Fake-IP）；如需确认全球公网真实记录，应改查 DoH（如 `https://cloudflare-dns.com/dns-query`）或在未开代理的设备查询。

---

## 8. 域名与 SSL 安全注意事项

- **不要随意在 Cloudflare 关闭代理（橙色云朵）**：本方案依赖 Tunnel 代理隐藏开发板真实网络位置并自动提供 HTTPS。
- **不要在公开仓库或聊天中泄露 Tunnel Token**：拥有 Token 的人可以伪造副本接入你的隧道。
- **如需更换/轮换 Token**：在 Cloudflare 隧道面板重新生成 Token 后，更新 RK3566 的 `/etc/cloudflared/token`（保持权限 `600`）并执行 `systemctl restart cloudflared.service`。
- **注意域名拼写**：域名为 **`afterdusk.date`**（`.date`，不是 `.data`）。

---

## 9. 我的补充笔记 / 待办

- [x] 在 Cloudflare 面板为 `/audio/*` 添加 Cache Rule（已验证 `cf-cache-status: HIT`）
- [x] 开启 **Always Use HTTPS**（实测 `http://afterdusk.date/` → `301 https://afterdusk.date/`）、Nginx 增加 `absolute_redirect off;` 并移除未使用的 `www.afterdusk.date`
- [x] 开启 `Add visitor location headers`、`Bot fight mode`、`Training → Block` 与私有 Worker `relay.afterdusk.date`
- [ ] 记录域名每年续费日期与绑定支付方式提醒（**不要写卡号/CVV**）
- [ ] 需要新增子域名时，在第 4 节表格中同步追加记录
