#!/usr/bin/env python3
"""Daily de-noised personal news briefing generator & QQ Mail sender for RK3566.
Zero third-party dependencies (pure Python 3 standard library).
- Fetches verified RSS/Atom feeds (AI, Computer Tech, World News) and official game APIs
  (Arknights: Endfield, Honkai: Star Rail, Zenless Zone Zero, PUBG Steam Announcements).
- Deduplicates by URL & title similarity and filters clickbait/noise before calling DeepSeek API.
- Persists structured JSON briefings to /var/lib/twilight/news.db (SQLite WAL).
- Sends a clean 10-15 item HTML digest to QQ Mail via SMTP_SSL (port 465) with archive link.
Never logs API keys or SMTP auth codes.
"""
import argparse
import contextlib
import datetime
import difflib
import email.header
import email.mime.multipart
import email.mime.text
import email.utils
import hashlib
import html
import json
import os
import re
import smtplib
import socket
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

try:
    from zoneinfo import ZoneInfo

    CST_TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    CST_TZ = datetime.timezone(datetime.timedelta(hours=8))

NEWS_DB = os.environ.get("TWILIGHT_NEWS_DB", "/var/lib/twilight/news.db")
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"

QQ_MAIL_USER = os.environ.get("QQ_MAIL_USER", "").strip()
QQ_MAIL_AUTH_CODE = os.environ.get("QQ_MAIL_AUTH_CODE", "").strip()
QQ_MAIL_TO = (os.environ.get("QQ_MAIL_TO", "").strip() or QQ_MAIL_USER)
SITE_NEWS_URL = os.environ.get("TWILIGHT_NEWS_URL", "https://afterdusk.date/news/")
NEWS_RELAY_URL = os.environ.get("NEWS_RELAY_URL", "").strip().rstrip("/")
NEWS_RELAY_TOKEN = os.environ.get("NEWS_RELAY_TOKEN", "").strip()
PREFER_IPV4 = os.environ.get("TWILIGHT_PREFER_IPV4", "1") != "0"

USER_AGENT = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) AfterDuskNews/1.0"

_ORIG_GETADDRINFO = socket.getaddrinfo


def _install_ipv4_preference() -> None:
    if not PREFER_IPV4:
        return

    def _ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
        if family in (0, socket.AF_UNSPEC):
            try:
                res = _ORIG_GETADDRINFO(host, port, socket.AF_INET, type, proto, flags)
                if res:
                    return res
            except OSError:
                pass
        return _ORIG_GETADDRINFO(host, port, family, type, proto, flags)

    socket.getaddrinfo = _ipv4_first


RSS_FEEDS = [
    # AI
    ("ai", "量子位", "https://www.qbitai.com/feed"),
    ("ai", "OpenAI Blog", "https://openai.com/news/rss.xml"),
    ("ai", "HuggingFace", "https://hf-mirror.com/blog/feed.xml"),
    # Computer Tech
    ("tech", "Hacker News", "https://hnrss.org/frontpage?count=20"),
    ("tech", "IT之家", "https://www.ithome.com/rss/"),
    ("tech", "Solidot", "https://www.solidot.org/index.rss"),
    ("tech", "开源中国", "https://www.oschina.net/news/rss"),
    ("tech", "阮一峰博客", "https://www.ruanyifeng.com/blog/atom.xml"),
    # World News
    ("world", "中新网国际", "https://www.chinanews.com.cn/rss/world.xml"),
    ("world", "中新网要闻", "https://www.chinanews.com.cn/rss/importnews.xml"),
    ("world", "BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
]

CLICKBAIT_KEYWORDS = [
    "震惊", "刚刚！", "彻底疯狂", "全网沸腾", "重磅炸弹", "看完哭了",
    "不转不是", "史诗级利好", "一夜变天", "千万别", "惊呆了", "爆雷",
    "限时特惠", "领券", "双十一", "双十二", "好价", "补贴价", "立减",
]

GAME_NOISE_KEYWORDS = [
    "二创", "同人", "壁纸", "表情包", "cosplay", "征集活动", "绘画大赛",
    "攻略征集", "创作者激励", "周报", "精选作品",
]

SECTION_META = [
    ("ai", "人工智能", "AI"),
    ("tech", "计算机技术", "TECH"),
    ("games", "游戏官方动态", "GAMES"),
    ("world", "国际新闻", "WORLD"),
]

DEFAULT_RADAR_KEYWORDS = [
    "终末地", "星穹铁道", "绝区零", "PUBG", "兑换码",
    "开源", "Linux", "DeepSeek", "前瞻", "维护",
]


def log(msg: str) -> None:
    sys.stderr.write(f"[twilight-news] {msg}\n")
    sys.stderr.flush()


def strip_html(text: str, max_len: int = 280) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.S | re.I)
    cleaned = re.sub(r"<style[^>]*>.*?</style>", " ", cleaned, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def url_hash(url: str) -> str:
    return hashlib.sha256((url or "").strip().encode("utf-8")).hexdigest()[:24]


def norm_title(title: str) -> str:
    return re.sub(r"[\s\W_]+", "", (title or "").lower())


def open_db() -> sqlite3.Connection:
    parent = os.path.dirname(NEWS_DB)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(NEWS_DB, timeout=10.0)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    with contextlib.closing(open_db()) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS digests (
                day TEXT PRIMARY KEY,
                generated_at TEXT NOT NULL,
                model TEXT NOT NULL,
                headline_note TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                item_count INTEGER NOT NULL DEFAULT 0,
                source_stats_json TEXT NOT NULL DEFAULT '{}',
                mail_sent INTEGER NOT NULL DEFAULT 0,
                extras_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(digests)").fetchall()}
        if "extras_json" not in cols:
            conn.execute("ALTER TABLE digests ADD COLUMN extras_json TEXT NOT NULL DEFAULT '{}'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS seen_items (
                url_hash TEXT PRIMARY KEY,
                day TEXT NOT NULL,
                title TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_seen_day ON seen_items(day)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bookmarks (
                url_hash TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                one_liner TEXT NOT NULL,
                details TEXT NOT NULL,
                source TEXT NOT NULL,
                sector TEXT NOT NULL DEFAULT 'tech',
                day TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            )
            """
        )


def http_get_text(url: str, timeout: float = 8.0, referer: str = "https://afterdusk.date/") -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, application/xml, text/xml, text/html;q=0.9, */*;q=0.8",
        "Referer": referer,
    }
    last_exc = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(2 * 1024 * 1024)
            return raw.decode("utf-8", errors="replace")
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.4)

    # Automatic fallback via private Cloudflare Worker relay (for overseas feeds like BBC World)
    if NEWS_RELAY_URL and NEWS_RELAY_TOKEN:
        relay_target = f"{NEWS_RELAY_URL}/?url={urllib.parse.quote(url, safe='')}"
        relay_headers = {
            "User-Agent": USER_AGENT,
            "X-Relay-Token": NEWS_RELAY_TOKEN,
            "Accept": headers["Accept"],
        }
        req = urllib.request.Request(relay_target, headers=relay_headers)
        with urllib.request.urlopen(req, timeout=max(timeout, 12.0)) as resp:
            raw = resp.read(2 * 1024 * 1024)
        return raw.decode("utf-8", errors="replace")

    raise last_exc


def parse_pub_ts(raw_date: str) -> float:
    if not raw_date:
        return 0.0
    s = raw_date.strip()
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST_TZ)
        return dt.timestamp()
    except Exception:
        pass
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST_TZ)
        return dt.timestamp()
    except Exception:
        return 0.0


def parse_rss_xml(xml_text: str, sector: str, source: str):
    items = []
    root = ET.fromstring(xml_text.strip().encode("utf-8", errors="ignore"))

    def local_tag(tag: str) -> str:
        return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()

    def child_text(elem, names):
        for ch in elem:
            if local_tag(ch.tag) in names and ch.text:
                return ch.text.strip()
        return ""

    root_name = local_tag(root.tag)
    if root_name == "feed":
        # Atom
        for entry in root:
            if local_tag(entry.tag) != "entry":
                continue
            title = strip_html(child_text(entry, {"title"}), 140)
            link = ""
            for ch in entry:
                if local_tag(ch.tag) == "link":
                    href = ch.attrib.get("href", "").strip()
                    rel = ch.attrib.get("rel", "alternate")
                    if href and (not link or rel == "alternate"):
                        link = href
            summary = strip_html(child_text(entry, {"summary", "content"}), 260)
            pub_raw = child_text(entry, {"published", "updated"})
            ts = parse_pub_ts(pub_raw)
            if title and link:
                items.append(
                    {
                        "sector": sector,
                        "source": source,
                        "title": title,
                        "snippet": summary,
                        "url": link,
                        "ts": ts,
                    }
                )
    else:
        # RSS 2.0 / RDF
        for item in root.iter():
            if local_tag(item.tag) != "item":
                continue
            title = strip_html(child_text(item, {"title"}), 140)
            link = child_text(item, {"link"})
            summary = strip_html(child_text(item, {"description", "encoded", "summary"}), 260)
            pub_raw = child_text(item, {"pubdate", "date", "updated"})
            ts = parse_pub_ts(pub_raw)
            if title and link:
                items.append(
                    {
                        "sector": sector,
                        "source": source,
                        "title": title,
                        "snippet": summary,
                        "url": link,
                        "ts": ts,
                    }
                )
    return items


def fetch_miyoushe_game(game_name: str, gid: int, game_slug: str):
    out = []
    seen_ids = set()
    for news_type in (1, 2, 3):  # 1=公告, 2=活动, 3=资讯
        u = (
            f"https://bbs-api-static.miyoushe.com/painter/wapi/getNewsList"
            f"?gids={gid}&page_size=8&type={news_type}"
        )
        raw = http_get_text(u, timeout=8.0, referer="https://www.miyoushe.com/")
        data = json.loads(raw)
        rows = (data.get("data") or {}).get("list") or []
        for entry in rows:
            post = entry.get("post") if isinstance(entry, dict) else None
            if not isinstance(post, dict):
                continue
            pid = str(post.get("post_id") or "").strip()
            if not pid or pid in seen_ids:
                continue
            seen_ids.add(pid)
            title = strip_html(str(post.get("subject") or ""), 140)
            snippet = strip_html(str(post.get("content") or ""), 260)
            ts = float(post.get("created_at") or 0)
            url = f"https://www.miyoushe.com/{game_slug}/article/{pid}"
            if title:
                out.append(
                    {
                        "sector": "games",
                        "source": game_name,
                        "title": title,
                        "snippet": snippet,
                        "url": url,
                        "ts": ts,
                    }
                )
    return out


def parse_endfield_html(html_text: str):
    unesc = html_text.replace('\\"', '"')
    idx = unesc.find('"bulletins":[')
    if idx < 0:
        return []
    start = unesc.find("[", idx)
    if start < 0:
        return []
    depth = 0
    in_str = False
    esc = False
    end = -1
    for i in range(start, min(len(unesc), start + 120000)):
        ch = unesc[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
    if end < 0:
        return []
    try:
        arr = json.loads(unesc[start:end])
    except Exception:
        return []
    out = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("cid") or "").strip()
        title = strip_html(str(item.get("title") or ""), 140)
        brief = strip_html(str(item.get("brief") or ""), 260)
        ts = float(item.get("displayTime") or 0)
        if cid and title:
            out.append(
                {
                    "sector": "games",
                    "source": "明日方舟：终末地",
                    "title": title,
                    "snippet": brief,
                    "url": f"https://endfield.hypergryph.com/news/{cid}",
                    "ts": ts,
                }
            )
    return out


def fetch_endfield():
    html_text = http_get_text("https://endfield.hypergryph.com/news", timeout=10.0)
    return parse_endfield_html(html_text)


def fetch_pubg_steam():
    u = (
        "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
        "?appid=578080&count=10&maxlength=360&feeds=steam_community_announcements"
    )
    raw = http_get_text(u, timeout=8.0)
    data = json.loads(raw)
    newsitems = (data.get("appnews") or {}).get("newsitems") or []
    out = []
    for n in newsitems:
        if not isinstance(n, dict):
            continue
        title = strip_html(str(n.get("title") or ""), 140)
        url = str(n.get("url") or "").strip()
        contents = strip_html(str(n.get("contents") or ""), 260)
        ts = float(n.get("date") or 0)
        if title and url:
            out.append(
                {
                    "sector": "games",
                    "source": "PUBG",
                    "title": title,
                    "snippet": contents,
                    "url": url,
                    "ts": ts,
                }
            )
    return out


def collect_all_candidates():
    raw_items = []
    stats = {"ok": [], "failed": []}

    for sector, source, url in RSS_FEEDS:
        try:
            text = http_get_text(url, timeout=8.0)
            parsed = parse_rss_xml(text, sector, source)
            raw_items.extend(parsed)
            stats["ok"].append({"source": source, "count": len(parsed)})
        except Exception as exc:
            stats["failed"].append({"source": source, "error": exc.__class__.__name__})

    game_fetchers = [
        ("明日方舟：终末地", fetch_endfield),
        ("崩坏：星穹铁道", lambda: fetch_miyoushe_game("崩坏：星穹铁道", 6, "sr")),
        ("绝区零", lambda: fetch_miyoushe_game("绝区零", 8, "zzz")),
        ("PUBG", fetch_pubg_steam),
    ]
    for name, fn in game_fetchers:
        try:
            parsed = fn()
            raw_items.extend(parsed)
            stats["ok"].append({"source": name, "count": len(parsed)})
        except Exception as exc:
            stats["failed"].append({"source": name, "error": exc.__class__.__name__})

    return raw_items, stats


def load_recent_seen_hashes(days_back: int = 14):
    cutoff_day = (datetime.datetime.now(tz=CST_TZ).date() - datetime.timedelta(days=days_back)).strftime("%Y-%m-%d")
    with contextlib.closing(open_db()) as conn:
        rows = conn.execute("SELECT url_hash FROM seen_items WHERE day >= ?", (cutoff_day,)).fetchall()
    return {r[0] for r in rows}


def filter_and_dedup(raw_items, seen_hashes, now_ts: float):
    by_sector = {"ai": [], "tech": [], "games": [], "world": []}
    seen_urls = set(seen_hashes)
    kept_norm_titles = []

    # Sort newest first
    ordered = sorted(raw_items, key=lambda x: float(x.get("ts") or 0), reverse=True)

    for item in ordered:
        sector = item.get("sector")
        if sector not in by_sector:
            continue
        title = (item.get("title") or "").strip()
        url = (item.get("url") or "").strip()
        if not title or not url:
            continue

        uh = url_hash(url)
        if uh in seen_urls:
            continue

        ts = float(item.get("ts") or 0)
        max_age = 7 * 86400 if sector == "games" else 36 * 3600
        if ts > 0 and (now_ts - ts) > max_age:
            continue

        # Clickbait / noise filter
        low_title = title.lower()
        if any(k.lower() in low_title for k in CLICKBAIT_KEYWORDS):
            continue
        if sector == "games" and any(k.lower() in low_title for k in GAME_NOISE_KEYWORDS):
            continue

        nt = norm_title(title)
        if len(nt) < 4:
            continue
        is_dup = False
        for prev in kept_norm_titles:
            if difflib.SequenceMatcher(None, nt, prev).ratio() >= 0.72:
                is_dup = True
                break
        if is_dup:
            continue

        seen_urls.add(uh)
        kept_norm_titles.append(nt)
        by_sector[sector].append(item)

    caps = {"ai": 16, "tech": 18, "games": 16, "world": 16}
    trimmed = {}
    for sec, cap in caps.items():
        trimmed[sec] = by_sector[sec][:cap]
    return trimmed


def fetch_github_trending(days_window: int = 14):
    since = (datetime.datetime.now(tz=CST_TZ).date() - datetime.timedelta(days=days_window)).strftime("%Y-%m-%d")
    u = (
        f"https://api.github.com/search/repositories"
        f"?q=created:%3E{since}+stars:%3E50&sort=stars&order=desc&per_page=8"
    )
    raw = http_get_text(u, timeout=8.0, referer="https://github.com/")
    data = json.loads(raw)
    repos = []
    for it in (data.get("items") or [])[:6]:
        if not isinstance(it, dict):
            continue
        name = str(it.get("full_name") or "").strip()
        url = str(it.get("html_url") or "").strip()
        if not name or not url:
            continue
        repos.append(
            {
                "name": name,
                "stars": int(it.get("stargazers_count") or 0),
                "language": str(it.get("language") or "未知"),
                "description": strip_html(str(it.get("description") or ""), 200),
                "url": url,
            }
        )
    return repos


def load_radar_keywords():
    try:
        with contextlib.closing(open_db()) as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key = 'radar_keywords'").fetchone()
        if row and row[0]:
            arr = json.loads(row[0])
            if isinstance(arr, list):
                return [str(x).strip() for x in arr if str(x).strip()]
    except Exception:
        pass
    return list(DEFAULT_RADAR_KEYWORDS)


def load_recent_408_titles(days_back: int = 21):
    titles = []
    try:
        cutoff = (datetime.datetime.now(tz=CST_TZ).date() - datetime.timedelta(days=days_back)).strftime("%Y-%m-%d")
        with contextlib.closing(open_db()) as conn:
            rows = conn.execute(
                "SELECT extras_json FROM digests WHERE day >= ? ORDER BY day DESC LIMIT 21",
                (cutoff,),
            ).fetchall()
        for r in rows:
            try:
                ex = json.loads(r[0] or "{}")
                t = ((ex.get("cs408_tip") or {}).get("title") or "").strip()
                if t:
                    titles.append(t)
            except Exception:
                continue
    except Exception:
        pass
    return titles


def match_radar(text: str, keywords):
    low = (text or "").lower()
    hits = []
    for kw in keywords or []:
        k = str(kw).strip()
        if k and k.lower() in low and k not in hits:
            hits.append(k)
    return hits


def build_llm_messages(candidates_by_sector, day_str: str, github_repos=None, recent_408=None):
    github_repos = github_repos or []
    recent_408 = recent_408 or []
    system_prompt = (
        "你是个人去噪情报编辑，为一名准备 28 考研 11408 的计算机专业大学生编写每天 5 分钟可读完的极简日报。"
        "你必须严格遵守以下规则：\n"
        "1. 新闻总条目严格控制在 10~15 条之间（若某板块确实没有高价值新消息，可以少选甚至 0 条，绝不凑数、绝不编造）。\n"
        "2. 按四大板块输出：\n"
        "   - ai（人工智能）：屏蔽标题党/营销号/重复搬运；提炼新模型/新工具发布了什么、核心性能变化、是否开源。\n"
        "   - tech（计算机技术）：偏工程/开源/系统/硬件/开发工具实干内容；屏蔽促销软文。\n"
        "   - games（游戏官方动态，仅限《明日方舟：终末地》《崩坏：星穹铁道》《绝区零》《PUBG》）：屏蔽社区节奏/二创/同人；仅提炼版本更新、前瞻、PV、停服维护、活动与福利兑换码等官方动态。\n"
        "   - world（国际新闻）：屏蔽情绪化口水仗；提炼重大地缘动态、宏观经济与影响科技行业的政策。\n"
        "3. 每条新闻必须严格使用简体中文输出（英文信源请翻译并提炼成中文），并包含字段：\n"
        "   - title: 精炼标题（≤32字）\n"
        "   - one_liner: 一句话核心结论（≤50字，直白给结论）\n"
        "   - details: 2~3句核心细节（60~140字，包含关键数字/版本/时间/是否开源等干货）\n"
        "   - source: 来源名称（游戏板块必须写明具体游戏名）\n"
        "   - url: 必须原样复制候选列表里的 url，严禁修改或编造任何链接。\n"
        "4. 额外输出两个极简「每日 1 项小模块」：\n"
        "   - github_pick: 从下方给出的真实 GitHub 近期热门仓库候选中选出最值得计算机学生关注的 1 个（若候选为空则输出 null），包含 {name, stars, language, summary(≤60字中文说明它解决什么问题与亮点), url(必须原样复制候选中的 html_url)}。\n"
        "   - cs408_tip: 生成 1 条高质量 408 考研核心知识点（在 计算机网络 / 操作系统 / 计算机组成原理 / 数据结构 间轮换，避开近期已讲过的话题），包含 {subject, title(≤24字), summary(70~130字直白原理解析), key_point(≤45字高频考点或易错辨析)}。\n"
        "5. 必须严格输出合法 JSON 对象，结构为：\n"
        '{"headline_note":"一句话概括今日最值得关注的事（≤45字）","sections":{"ai":[...],"tech":[...],"games":[...],"world":[...]},"github_pick":{...},"cs408_tip":{...}}'
    )

    lines = [f"日期：{day_str}（北京时间）", "以下是已初步去重的候选条目，请按规则筛选并总结为 JSON："]
    for sec_key, sec_zh, _ in SECTION_META:
        lines.append(f"\n### 板块：{sec_key} ({sec_zh})")
        items = candidates_by_sector.get(sec_key) or []
        if not items:
            lines.append("（今日无新候选）")
            continue
        for idx, it in enumerate(items, 1):
            pub = (
                datetime.datetime.fromtimestamp(it["ts"], tz=CST_TZ).strftime("%m-%d %H:%M")
                if it.get("ts")
                else "近期"
            )
            lines.append(
                f"{idx}. [{it['source']} | {pub}] {it['title']}\n"
                f"   摘要: {it.get('snippet') or '无'}\n"
                f"   URL: {it['url']}"
            )

    lines.append("\n### GitHub 近期热门开源项目候选（仅限从中挑选 1 个）")
    if github_repos:
        for idx, rp in enumerate(github_repos, 1):
            lines.append(
                f"{idx}. {rp['name']} (★ {rp['stars']} | {rp['language']})\n"
                f"   简介: {rp['description'] or '无'}\n"
                f"   URL: {rp['url']}"
            )
    else:
        lines.append("（今日暂未抓到 GitHub 候选，请将 github_pick 设为 null）")

    if recent_408:
        lines.append("\n### 近期已讲过的 408 知识点（请避开重复）：" + "、".join(recent_408[:14]))

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n".join(lines)},
    ]


def call_deepseek(messages):
    if not DEEPSEEK_API_KEY:
        raise RuntimeError("DEEPSEEK_API_KEY is not configured")
    url = f"{DEEPSEEK_BASE_URL}/chat/completions"
    body = json.dumps(
        {
            "model": DEEPSEEK_MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 3600,
            "response_format": {"type": "json_object"},
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=90.0) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    choices = payload.get("choices") or []
    if not choices:
        raise ValueError("Empty choices from DeepSeek")
    content = (choices[0].get("message") or {}).get("content") or ""
    usage = payload.get("usage") or {}
    parsed = json.loads(content)
    return parsed, usage


def sanitize_digest_payload(raw_payload: dict, candidates_by_sector: dict, github_repos=None):
    allowed_urls = {}
    for sec, items in candidates_by_sector.items():
        for it in items:
            allowed_urls[it["url"]] = it

    sections_in = raw_payload.get("sections") if isinstance(raw_payload, dict) else {}
    if not isinstance(sections_in, dict):
        sections_in = {}

    clean_sections = {}
    used_urls = set()
    total = 0

    for sec_key, _, _ in SECTION_META:
        clean_list = []
        raw_list = sections_in.get(sec_key) if isinstance(sections_in.get(sec_key), list) else []
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            url = str(entry.get("url") or "").strip()
            if url not in allowed_urls or url in used_urls:
                continue
            title = str(entry.get("title") or allowed_urls[url]["title"]).strip()[:60]
            one_liner = str(entry.get("one_liner") or title).strip()[:120]
            details = str(entry.get("details") or allowed_urls[url].get("snippet") or "").strip()[:320]
            source = str(entry.get("source") or allowed_urls[url]["source"]).strip()[:30]
            used_urls.add(url)
            clean_list.append(
                {
                    "title": title,
                    "one_liner": one_liner,
                    "details": details,
                    "source": source,
                    "url": url,
                }
            )
            total += 1
        clean_sections[sec_key] = clean_list

    # Validate github_pick strictly against fetched real GitHub repos (anti-hallucination)
    repo_map = {r["url"]: r for r in (github_repos or []) if isinstance(r, dict) and r.get("url")}
    github_pick = None
    raw_gh = raw_payload.get("github_pick") if isinstance(raw_payload, dict) else None
    if isinstance(raw_gh, dict) and raw_gh.get("url") in repo_map:
        src_rp = repo_map[raw_gh["url"]]
        github_pick = {
            "name": src_rp["name"],
            "stars": int(src_rp["stars"]),
            "language": src_rp["language"],
            "summary": str(raw_gh.get("summary") or src_rp.get("description") or "").strip()[:160],
            "url": src_rp["url"],
        }
    elif github_repos:
        top_rp = github_repos[0]
        github_pick = {
            "name": top_rp["name"],
            "stars": int(top_rp["stars"]),
            "language": top_rp["language"],
            "summary": str(top_rp.get("description") or "GitHub 近期高星热门开源项目").strip()[:160],
            "url": top_rp["url"],
        }

    # Validate 408 knowledge card
    cs408_tip = None
    raw_408 = raw_payload.get("cs408_tip") if isinstance(raw_payload, dict) else None
    if isinstance(raw_408, dict) and str(raw_408.get("title") or "").strip():
        cs408_tip = {
            "subject": str(raw_408.get("subject") or "408 核心").strip()[:20],
            "title": str(raw_408.get("title") or "").strip()[:40],
            "summary": str(raw_408.get("summary") or "").strip()[:260],
            "key_point": str(raw_408.get("key_point") or "").strip()[:100],
        }

    headline_note = str(raw_payload.get("headline_note") or "今日精选去噪情报已送达。").strip()[:100]
    return {
        "headline_note": headline_note,
        "sections": clean_sections,
        "item_count": total,
        "extras": {
            "github_pick": github_pick,
            "cs408_tip": cs408_tip,
        },
    }


def build_fallback_digest(candidates_by_sector: dict, reason: str, github_repos=None):
    clean_sections = {}
    total = 0
    for sec_key, _, _ in SECTION_META:
        picked = []
        for it in (candidates_by_sector.get(sec_key) or [])[:3]:
            picked.append(
                {
                    "title": it["title"][:60],
                    "one_liner": it["title"][:80],
                    "details": it.get("snippet") or "（自动降级模式：点击下方原文链接查看完整内容）",
                    "source": it["source"],
                    "url": it["url"],
                }
            )
            total += 1
        clean_sections[sec_key] = picked
    github_pick = None
    if github_repos:
        rp = github_repos[0]
        github_pick = {
            "name": rp["name"],
            "stars": int(rp["stars"]),
            "language": rp["language"],
            "summary": rp.get("description") or "GitHub 近期热门开源项目",
            "url": rp["url"],
        }
    return {
        "headline_note": f"今日大模型总结暂不可用（{reason}），已切换为去重原始精选。",
        "sections": clean_sections,
        "item_count": total,
        "extras": {"github_pick": github_pick, "cs408_tip": None},
    }


def save_digest(day_str: str, generated_at: str, model: str, digest: dict, source_stats: dict, mail_sent: int) -> None:
    extras = digest.get("extras") if isinstance(digest.get("extras"), dict) else {}
    with contextlib.closing(open_db()) as conn, conn:
        conn.execute(
            """
            INSERT INTO digests (day, generated_at, model, headline_note, payload_json, item_count, source_stats_json, mail_sent, extras_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET
                generated_at = excluded.generated_at,
                model = excluded.model,
                headline_note = excluded.headline_note,
                payload_json = excluded.payload_json,
                item_count = excluded.item_count,
                source_stats_json = excluded.source_stats_json,
                mail_sent = excluded.mail_sent,
                extras_json = excluded.extras_json
            """,
            (
                day_str,
                generated_at,
                model,
                digest["headline_note"],
                json.dumps(digest["sections"], ensure_ascii=False),
                int(digest["item_count"]),
                json.dumps(source_stats, ensure_ascii=False),
                int(mail_sent),
                json.dumps(extras, ensure_ascii=False),
            ),
        )
        for sec_items in digest["sections"].values():
            for it in sec_items:
                conn.execute(
                    "INSERT OR IGNORE INTO seen_items (url_hash, day, title) VALUES (?, ?, ?)",
                    (url_hash(it["url"]), day_str, it["title"][:120]),
                )
        cutoff = (datetime.datetime.now(tz=CST_TZ).date() - datetime.timedelta(days=60)).strftime("%Y-%m-%d")
        conn.execute("DELETE FROM seen_items WHERE day < ?", (cutoff,))


def render_email_html(day_str: str, digest: dict, generated_at: str, radar_keywords=None) -> str:
    esc = html.escape
    radar_keywords = radar_keywords if radar_keywords is not None else DEFAULT_RADAR_KEYWORDS
    blocks = []
    for sec_key, sec_zh, sec_tag in SECTION_META:
        items = digest["sections"].get(sec_key) or []
        if not items:
            continue
        rows = []
        for it in items:
            hits = match_radar(f"{it['source']} {it['title']} {it['one_liner']} {it['details']}", radar_keywords)
            border_style = "border:1.5px solid #d9a043;background:#fffcf4;" if hits else "border:1px solid #e8e4dc;background:#ffffff;"
            hit_badge = (
                f'<span style="display:inline-block;margin-left:8px;padding:1px 7px;border-radius:999px;background:#fef0cc;color:#9a6200;font-size:11px;font-weight:700;">★ 雷达：{" · ".join(esc(h) for h in hits[:3])}</span>'
                if hits
                else ""
            )
            rows.append(
                f"""
                <div style="margin:0 0 14px;padding:12px 14px;{border_style}border-radius:10px;">
                  <div style="font-size:12px;color:#c83e54;font-weight:600;margin-bottom:4px;">{esc(it['source'])}{hit_badge}</div>
                  <div style="font-size:15px;font-weight:700;color:#182038;line-height:1.45;margin-bottom:6px;">{esc(it['one_liner'])}</div>
                  <div style="font-size:13.5px;color:#46506b;line-height:1.68;margin-bottom:8px;">{esc(it['details'])}</div>
                  <a href="{esc(it['url'])}" style="font-size:12.5px;color:#3d6fb6;text-decoration:none;">查看原文：{esc(it['title'])} &rarr;</a>
                </div>
                """
            )
        blocks.append(
            f"""
            <div style="margin:22px 0 0;">
              <div style="font-size:11px;letter-spacing:1.6px;color:#c83e54;font-weight:700;">{esc(sec_tag)}</div>
              <h2 style="margin:2px 0 12px;font-size:18px;color:#182038;border-bottom:1px solid #e6dfd5;padding-bottom:6px;">{esc(sec_zh)}（{len(items)}）</h2>
              {''.join(rows)}
            </div>
            """
        )

    # Daily 1-item bonus module (GitHub Pick + 408 Tip)
    extras = digest.get("extras") if isinstance(digest.get("extras"), dict) else {}
    gh = extras.get("github_pick")
    tip = extras.get("cs408_tip")
    bonus_parts = []
    if isinstance(gh, dict) and gh.get("name"):
        bonus_parts.append(
            f"""
            <div style="margin:0 0 12px;padding:12px 14px;background:#f5f8ff;border:1px solid #d5e2f7;border-radius:10px;">
              <div style="font-size:11px;letter-spacing:1.2px;color:#3d6fb6;font-weight:700;">GITHUB 每日精选开源 · ★ {int(gh.get('stars') or 0):,} · {esc(gh.get('language') or '开源')}</div>
              <div style="font-size:15px;font-weight:700;color:#182038;margin:4px 0 6px;">{esc(gh['name'])}</div>
              <div style="font-size:13.5px;color:#46506b;line-height:1.65;margin-bottom:6px;">{esc(gh.get('summary') or '')}</div>
              <a href="{esc(gh.get('url') or '#')}" style="font-size:12.5px;color:#3d6fb6;text-decoration:none;">打开仓库 &rarr;</a>
            </div>
            """
        )
    if isinstance(tip, dict) and tip.get("title"):
        bonus_parts.append(
            f"""
            <div style="margin:0;padding:12px 14px;background:#fff8f4;border:1px solid #f0dfd2;border-radius:10px;">
              <div style="font-size:11px;letter-spacing:1.2px;color:#c83e54;font-weight:700;">408 每日一知 · {esc(tip.get('subject') or '核心基础')}</div>
              <div style="font-size:15px;font-weight:700;color:#182038;margin:4px 0 6px;">{esc(tip['title'])}</div>
              <div style="font-size:13.5px;color:#46506b;line-height:1.65;margin-bottom:6px;">{esc(tip.get('summary') or '')}</div>
              <div style="font-size:12.5px;color:#9a4620;font-weight:600;">考点速记：{esc(tip.get('key_point') or '')}</div>
            </div>
            """
        )
    bonus_html = (
        f"""
        <div style="margin:24px 0 0;">
          <div style="font-size:11px;letter-spacing:1.6px;color:#3d6fb6;font-weight:700;">DAILY PICK · 每日小模块</div>
          <h2 style="margin:2px 0 12px;font-size:17px;color:#182038;border-bottom:1px solid #e6dfd5;padding-bottom:6px;">开源项目 &amp; 408 每日一知</h2>
          {''.join(bonus_parts)}
        </div>
        """
        if bonus_parts
        else ""
    )

    body_html = "".join(blocks) or "<p style='color:#545e78;'>今日暂无符合筛选条件的高价值新条目。</p>"
    return f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8" /></head>
<body style="margin:0;padding:18px 12px;background:#f4f1eb;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;color:#182038;">
  <div style="max-width:640px;margin:0 auto;background:#faf7f2;border:1px solid #e6e0d6;border-radius:14px;padding:24px 22px;">
    <div style="font-size:11px;letter-spacing:1.8px;color:#c83e54;font-weight:700;">AFTERDUSK · DAILY BRIEFING</div>
    <h1 style="margin:6px 0 8px;font-size:22px;color:#182038;">黄昏之时 · 每日去噪简报（{esc(day_str)}）</h1>
    <p style="margin:0 0 16px;padding:10px 14px;background:#fff7f0;border-left:3px solid #c83e54;border-radius:0 8px 8px 0;font-size:14px;color:#2b3550;line-height:1.6;">
      {esc(digest['headline_note'])}（共 {int(digest['item_count'])} 条）
    </p>
    {body_html}
    {bonus_html}
    <div style="margin-top:26px;padding-top:16px;border-top:1px solid #e6dfd5;font-size:12.5px;color:#646e88;line-height:1.7;">
      <div>完整历史归档、收藏夹与关键词雷达：<a href="{esc(SITE_NEWS_URL)}" style="color:#c83e54;font-weight:600;text-decoration:none;">{esc(SITE_NEWS_URL)}</a></div>
      <div>生成时间：{esc(generated_at)}（北京时间） · RK3566 自动推送</div>
    </div>
  </div>
</body>
</html>"""


def send_qq_email(subject: str, html_body: str, text_fallback: str) -> None:
    if not QQ_MAIL_USER or not QQ_MAIL_AUTH_CODE:
        raise RuntimeError("QQ_MAIL_USER or QQ_MAIL_AUTH_CODE is not configured")
    msg = email.mime.multipart.MIMEMultipart("alternative")
    msg["From"] = email.utils.formataddr((str(email.header.Header("黄昏之时简报", "utf-8")), QQ_MAIL_USER))
    msg["To"] = QQ_MAIL_TO
    msg["Subject"] = email.header.Header(subject, "utf-8")
    msg.attach(email.mime.text.MIMEText(text_fallback, "plain", "utf-8"))
    msg.attach(email.mime.text.MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=20) as smtp:
        smtp.login(QQ_MAIL_USER, QQ_MAIL_AUTH_CODE)
        smtp.sendmail(QQ_MAIL_USER, [QQ_MAIL_TO], msg.as_string())


def main() -> int:
    _install_ipv4_preference()
    parser = argparse.ArgumentParser(description="Generate daily de-noised news digest and send via QQ Mail.")
    parser.add_argument("--dry-run", action="store_true", help="Fetch & filter feeds only; skip LLM, DB write, and email")
    parser.add_argument("--no-mail", action="store_true", help="Generate and save digest to DB without sending QQ email")
    parser.add_argument("--force", action="store_true", help="Regenerate even if today's digest already exists")
    parser.add_argument("--test-mail", action="store_true", help="Send a minimal QQ SMTP test email and exit")
    args = parser.parse_args()

    if args.test_mail:
        now_label = datetime.datetime.now(tz=CST_TZ).strftime("%Y.%m.%d %H:%M")
        send_qq_email(
            f"[测试] 黄昏之时每日简报 SMTP 连通测试 ({now_label})",
            f"<p>你好！这是一封来自 RK3566 的 QQ 邮箱 SMTP 连通测试邮件（{html.escape(now_label)}）。</p>"
            f"<p>私有简报归档页：<a href='{html.escape(SITE_NEWS_URL)}'>{html.escape(SITE_NEWS_URL)}</a></p>",
            f"RK3566 QQ 邮箱 SMTP 测试成功（{now_label}）。归档页：{SITE_NEWS_URL}",
        )
        print("Test email sent successfully.")
        return 0

    init_db()
    now_dt = datetime.datetime.now(tz=CST_TZ)
    day_str = now_dt.strftime("%Y-%m-%d")
    generated_at = now_dt.strftime("%Y.%m.%d %H:%M")

    if not args.force and not args.dry_run:
        with contextlib.closing(open_db()) as conn:
            row = conn.execute("SELECT mail_sent FROM digests WHERE day = ?", (day_str,)).fetchone()
        if row is not None:
            log(f"Digest for {day_str} already exists (mail_sent={row[0]}). Use --force to regenerate.")
            return 0

    raw_items, source_stats = collect_all_candidates()
    github_repos = []
    try:
        github_repos = fetch_github_trending()
        source_stats["ok"].append({"source": "GitHub Trending", "count": len(github_repos)})
    except Exception as exc:
        source_stats["failed"].append({"source": "GitHub Trending", "error": exc.__class__.__name__})

    seen_hashes = load_recent_seen_hashes() if not args.force else set()
    candidates = filter_and_dedup(raw_items, seen_hashes, now_dt.timestamp())
    cand_counts = {k: len(v) for k, v in candidates.items()}
    source_stats["candidates"] = cand_counts

    if args.dry_run:
        print(
            json.dumps(
                {
                    "day": day_str,
                    "raw_total": len(raw_items),
                    "candidates": cand_counts,
                    "github_candidates": len(github_repos),
                    "sources_ok": len(source_stats["ok"]),
                    "sources_failed": source_stats["failed"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    model_used = DEEPSEEK_MODEL
    if sum(cand_counts.values()) == 0:
        digest = {
            "headline_note": "过去 24 小时暂无新增信源条目。",
            "sections": {k: [] for k, _, _ in SECTION_META},
            "item_count": 0,
            "extras": {"github_pick": github_repos[0] if github_repos else None, "cs408_tip": None},
        }
        model_used = "empty"
    else:
        try:
            recent_408 = load_recent_408_titles()
            messages = build_llm_messages(candidates, day_str, github_repos=github_repos, recent_408=recent_408)
            llm_raw, usage = call_deepseek(messages)
            digest = sanitize_digest_payload(llm_raw, candidates, github_repos=github_repos)
            source_stats["usage"] = {
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            }
            if digest["item_count"] == 0:
                digest = build_fallback_digest(candidates, "模型返回空结果", github_repos=github_repos)
                model_used = "fallback-empty"
        except Exception as exc:
            log(f"DeepSeek summarization failed: {exc.__class__.__name__}")
            digest = build_fallback_digest(candidates, exc.__class__.__name__, github_repos=github_repos)
            model_used = f"fallback:{exc.__class__.__name__}"

    mail_sent = 0
    if not args.no_mail and QQ_MAIL_USER and QQ_MAIL_AUTH_CODE:
        try:
            radar_kws = load_radar_keywords()
            html_body = render_email_html(day_str, digest, generated_at, radar_keywords=radar_kws)
            text_fallback = f"黄昏之时每日简报（{day_str}）：{digest['headline_note']}，完整版请访问 {SITE_NEWS_URL}"
            send_qq_email(f"黄昏之时 · 每日简报（{day_str} · {digest['item_count']}条）", html_body, text_fallback)
            mail_sent = 1
        except Exception as exc:
            log(f"QQ SMTP send failed: {exc.__class__.__name__}")
            source_stats["mail_error"] = exc.__class__.__name__

    save_digest(day_str, generated_at, model_used, digest, source_stats, mail_sent)
    print(
        json.dumps(
            {
                "ok": True,
                "day": day_str,
                "items": digest["item_count"],
                "model": model_used,
                "mail_sent": bool(mail_sent),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
