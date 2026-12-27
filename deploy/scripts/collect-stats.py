#!/usr/bin/env python3
"""Periodic RK3566 stats collector (runs as root via twilight-stats.timer every 5 min).
Reads Navidrome SQLite (strictly read-only), Nginx music_access.log (incremental byte offset,
supporting both `twilight_cf` with Cloudflare IP/Geo headers and legacy combined format),
Linux hardware telemetry, backup snapshots, and enriches missing public IP geo into a bounded
cache at /var/lib/twilight/geo_cache.json.
Atomically writes sanitized JSON snapshots readable by the non-root `twilight` user.
Never reads or outputs passwords or tokens.
"""
import contextlib
import datetime
import ipaddress
import json
import os
import pathlib
try:
    import pwd
except ImportError:
    pwd = None
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.parse
import urllib.request

try:
    from zoneinfo import ZoneInfo

    CST_TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    CST_TZ = datetime.timezone(datetime.timedelta(hours=8))

ND_DB = os.environ.get("NAVIDROME_DB", "/var/lib/navidrome/navidrome.db")
COMMENTS_DB = os.environ.get("TWILIGHT_DB", "/var/lib/twilight/comments.db")
MUSIC_LOG = os.environ.get("MUSIC_ACCESS_LOG", "/var/log/nginx/music_access.log")
BACKUP_ROOT = os.environ.get("TWILIGHT_BACKUP_DIR", "/var/backups/twilight")
OUT_PATH = os.environ.get("TWILIGHT_RUNTIME_STATS", "/var/lib/twilight/runtime_stats.json")
CURSOR_PATH = os.environ.get("TWILIGHT_STATS_CURSOR", "/var/lib/twilight/stats_cursor.json")
GEO_CACHE_PATH = os.environ.get("TWILIGHT_GEO_CACHE", "/var/lib/twilight/geo_cache.json")
TARGET_USER = os.environ.get("TWILIGHT_STATS_OWNER", "twilight")
ENABLE_GEO_LOOKUP = os.environ.get("TWILIGHT_GEO_LOOKUP", "1") != "0"

CF_LINE_RE = re.compile(
    r'^(?P<cf_ip>[^|\s]*)\|(?P<remote>[^|\s]*)\|(?P<country>[^|]*)\|(?P<region>[^|]*)\|(?P<city>[^|\[]*)\s+'
    r'\[(?P<dt>\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2}\s+[+-]\d{4})\]\s+'
    r'"(?P<method>[A-Z]+)\s+(?P<uri>\S+)\s+HTTP/[0-9.]+"\s+(?P<status>\d{3})\s+\d+\s+"(?P<ua>[^"]*)"'
)

NGINX_LINE_RE = re.compile(
    r'^(?P<remote>\S+)\s+\S+\s+\S+\s+\[(?P<dt>\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2}\s+[+-]\d{4})\]\s+'
    r'"(?P<method>[A-Z]+)\s+(?P<uri>\S+)\s+HTTP/[0-9.]+"\s+(?P<status>\d{3})\s+\d+\s+"[^"]*"\s+"(?P<ua>[^"]*)"'
)

COUNTRY_NAMES = {
    "CN": "中国",
    "HK": "中国香港",
    "TW": "中国台湾",
    "MO": "中国澳门",
    "JP": "日本",
    "KR": "韩国",
    "SG": "新加坡",
    "US": "美国",
    "GB": "英国",
    "DE": "德国",
    "FR": "法国",
    "CA": "加拿大",
    "AU": "澳大利亚",
    "NL": "荷兰",
    "RU": "俄罗斯",
}


def fmt_ts(val) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, (int, float)):
        ts = float(val)
        if ts > 1e12:
            ts /= 1000.0
        if ts <= 0:
            return ""
        return datetime.datetime.fromtimestamp(ts, tz=CST_TZ).strftime("%Y.%m.%d %H:%M")
    s = str(val).strip()
    if not s:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CST_TZ)
        return dt.astimezone(CST_TZ).strftime("%Y.%m.%d %H:%M")
    except Exception:
        return s[:16].replace("-", ".").replace("T", " ")


def clean_val(val: str, max_len: int = 48) -> str:
    s = (val or "").strip()
    if s in ("", "-", "XX", "T1", "unknown", "Unknown"):
        return ""
    return s[:max_len]


def summarize_ua(ua: str) -> str:
    low = (ua or "").lower()
    if not low:
        return "未知设备"
    if any(k in low for k in ("bot", "spider", "crawler", "curl/", "wget/", "python-urllib")):
        return "爬虫 / 脚本"
    os_name = "其他"
    if "iphone" in low or "ipad" in low or "ios" in low:
        os_name = "iOS"
    elif "android" in low:
        os_name = "Android"
    elif "windows" in low:
        os_name = "Windows"
    elif "mac os x" in low or "macintosh" in low:
        os_name = "macOS"
    elif "linux" in low:
        os_name = "Linux"

    browser = "浏览器"
    if "micromessenger" in low:
        browser = "微信"
    elif "edg/" in low or "edga/" in low or "edgios/" in low:
        browser = "Edge"
    elif "firefox/" in low:
        browser = "Firefox"
    elif "chrome/" in low or "crios/" in low:
        browser = "Chrome"
    elif "safari/" in low:
        browser = "Safari"
    return f"{os_name} · {browser}"


def is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
        return not (
            addr.is_private
            or addr.is_loopback
            or addr.is_reserved
            or addr.is_multicast
            or addr.is_link_local
            or addr.is_unspecified
        )
    except ValueError:
        return False


def format_geo(country: str, region: str, city: str, cached=None):
    c = cached if isinstance(cached, dict) else {}
    code = (country or "").strip().upper()
    c_zh = str(c.get("country") or "").strip() or COUNTRY_NAMES.get(code, code)
    reg = clean_val(region) or str(c.get("region") or "").strip()
    cty = clean_val(city) or str(c.get("city") or "").strip()
    isp = str(c.get("isp") or "").strip()
    parts = []
    for p in (c_zh, reg, cty):
        if p and p not in parts:
            parts.append(p)
    return (" · ".join(parts) if parts else "未知地区"), isp


def collect_navidrome():
    if not os.path.exists(ND_DB):
        return {}
    uri = pathlib.Path(ND_DB).resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        songs = int(conn.execute("SELECT COUNT(*) FROM media_file").fetchone()[0])
        albums = int(conn.execute("SELECT COUNT(*) FROM album").fetchone()[0])
        artists = int(conn.execute("SELECT COUNT(*) FROM artist").fetchone()[0])
        total_plays = int(
            conn.execute(
                "SELECT COALESCE(SUM(play_count), 0) FROM annotation WHERE item_type = 'media_file'"
            ).fetchone()[0]
        )

        top_rows = conn.execute(
            """
            SELECT m.title, m.artist, m.album, SUM(a.play_count) AS plays
            FROM annotation a
            JOIN media_file m ON m.id = a.item_id
            WHERE a.item_type = 'media_file' AND a.play_count > 0
            GROUP BY m.id
            ORDER BY plays DESC, MAX(a.play_date) DESC
            LIMIT 10
            """
        ).fetchall()

        recent_rows = conn.execute(
            """
            SELECT m.title, m.artist, m.album, a.play_count, a.play_date
            FROM annotation a
            JOIN media_file m ON m.id = a.item_id
            WHERE a.item_type = 'media_file' AND a.play_count > 0
            ORDER BY a.play_date DESC
            LIMIT 10
            """
        ).fetchall()

        user_rows = conn.execute(
            """
            SELECT user_name, name, is_admin, last_login_at, last_access_at
            FROM user
            ORDER BY is_admin DESC, user_name ASC
            """
        ).fetchall()

    return {
        "songs": songs,
        "albums": albums,
        "artists": artists,
        "total_plays": total_plays,
        "top_tracks": [
            {
                "title": r[0] or "",
                "artist": r[1] or "",
                "album": r[2] or "",
                "play_count": int(r[3] or 0),
            }
            for r in top_rows
        ],
        "recent_plays": [
            {
                "title": r[0] or "",
                "artist": r[1] or "",
                "album": r[2] or "",
                "play_count": int(r[3] or 0),
                "play_date": fmt_ts(r[4]),
            }
            for r in recent_rows
        ],
        "users": [
            {
                "user_name": r[0] or "",
                "name": r[1] or "",
                "is_admin": bool(r[2]),
                "last_login": fmt_ts(r[3]),
                "last_access": fmt_ts(r[4]),
            }
            for r in user_rows
        ],
    }


def _load_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, type(default)):
            return data
    except Exception:
        pass
    return default


def collect_music_nginx():
    cursor = _load_json(CURSOR_PATH, {"inode": 0, "offset": 0, "daily": {}, "recent_visits": []})
    daily = cursor.get("daily")
    if not isinstance(daily, dict):
        daily = {}
    recent_visits = cursor.get("recent_visits")
    if not isinstance(recent_visits, list):
        recent_visits = []

    if os.path.exists(MUSIC_LOG):
        st = os.stat(MUSIC_LOG)
        inode = int(st.st_ino)
        offset = int(cursor.get("offset", 0))
        if inode != int(cursor.get("inode", 0)) or st.st_size < offset:
            offset = 0

        with open(MUSIC_LOG, "r", encoding="utf-8", errors="ignore") as fh:
            fh.seek(offset)
            for line in fh:
                cf_ip = ""
                remote = ""
                country = ""
                region = ""
                city = ""
                ua = ""
                m = CF_LINE_RE.match(line)
                if m:
                    cf_ip = clean_val(m.group("cf_ip"), 64)
                    remote = clean_val(m.group("remote"), 64)
                    country = clean_val(m.group("country"), 8).upper()
                    region = clean_val(m.group("region"), 48)
                    city = clean_val(m.group("city"), 48)
                    dt_str = m.group("dt")
                    uri = m.group("uri")
                    status = int(m.group("status"))
                    ua = m.group("ua")
                else:
                    m2 = NGINX_LINE_RE.match(line)
                    if not m2:
                        continue
                    remote = clean_val(m2.group("remote"), 64)
                    dt_str = m2.group("dt")
                    uri = m2.group("uri")
                    status = int(m2.group("status"))
                    ua = m2.group("ua")

                try:
                    dt = datetime.datetime.strptime(dt_str, "%d/%b/%Y:%H:%M:%S %z").astimezone(CST_TZ)
                    day = dt.strftime("%Y-%m-%d")
                    label = dt.strftime("%Y.%m.%d %H:%M")
                except Exception:
                    continue

                bucket = daily.setdefault(
                    day, {"page": 0, "login": 0, "stream": 0, "err4xx": 0, "err5xx": 0}
                )
                kind = ""
                if uri == "/" or uri.startswith("/app/"):
                    bucket["page"] += 1
                    kind = "页面访问"
                elif uri.startswith("/auth/login"):
                    bucket["login"] += 1
                    kind = "登录请求"
                elif uri.startswith("/rest/stream"):
                    bucket["stream"] += 1
                    kind = "音频播放"

                if 400 <= status < 500:
                    bucket["err4xx"] += 1
                elif status >= 500:
                    bucket["err5xx"] += 1

                if kind:
                    ip = cf_ip or remote
                    recent_visits.insert(
                        0,
                        {
                            "label": label,
                            "ip": ip,
                            "country": country,
                            "region": region,
                            "city": city,
                            "kind": kind,
                            "status": status,
                            "device": summarize_ua(ua),
                        },
                    )
            new_offset = fh.tell()

        cursor["inode"] = inode
        cursor["offset"] = new_offset

    recent_visits = recent_visits[:60]
    cursor["recent_visits"] = recent_visits

    today = datetime.datetime.now(tz=CST_TZ).date()
    keep_days = {
        (today - datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(30)
    }
    daily = {d: v for d, v in daily.items() if d in keep_days}
    cursor["daily"] = daily

    days_7 = [
        (today - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(6, -1, -1)
    ]
    series_7d = []
    hits_7d = 0
    streams_7d = 0
    err4_7d = 0
    err5_7d = 0
    for d in days_7:
        b = daily.get(d) or {}
        p = int(b.get("page", 0))
        lg = int(b.get("login", 0))
        s = int(b.get("stream", 0))
        e4 = int(b.get("err4xx", 0))
        e5 = int(b.get("err5xx", 0))
        hits_7d += p
        streams_7d += s
        err4_7d += e4
        err5_7d += e5
        series_7d.append(
            {
                "day": d,
                "label": d[5:].replace("-", "."),
                "page": p,
                "login": lg,
                "stream": s,
            }
        )

    return cursor, {
        "music_hits_7d": hits_7d,
        "stream_hits_7d": streams_7d,
        "music_4xx_7d": err4_7d,
        "music_5xx_7d": err5_7d,
        "music_series_7d": series_7d,
        "recent_visits": recent_visits[:50],
    }


def _collect_main_visit_ips():
    if not os.path.exists(COMMENTS_DB):
        return []
    uri = pathlib.Path(COMMENTS_DB).resolve().as_uri() + "?mode=ro"
    ips = []
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=3.0)) as conn:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "visit_logs" in tables:
                rows = conn.execute(
                    "SELECT DISTINCT ip FROM visit_logs ORDER BY id DESC LIMIT 100"
                ).fetchall()
                ips.extend(r[0] for r in rows if r[0])
            cols = {
                r[1] for r in conn.execute("PRAGMA table_info(comments)").fetchall()
            }
            if "ip" in cols:
                rows = conn.execute(
                    "SELECT DISTINCT ip FROM comments WHERE ip IS NOT NULL ORDER BY id DESC LIMIT 50"
                ).fetchall()
                ips.extend(r[0] for r in rows if r[0])
    except Exception:
        pass
    return ips


def enrich_geo_cache(candidate_ips):
    cache = _load_json(GEO_CACHE_PATH, {})
    now_ts = int(time.time())
    ttl = 30 * 86400

    # Prune expired entries
    cache = {
        k: v
        for k, v in cache.items()
        if isinstance(v, dict) and (now_ts - int(v.get("ts", 0))) < ttl
    }

    if ENABLE_GEO_LOOKUP:
        lookups = 0
        seen = set()
        for ip in candidate_ips:
            if lookups >= 15:
                break
            if not ip or ip in seen or ip in cache or not is_public_ip(ip):
                continue
            seen.add(ip)
            url = (
                f"http://ip-api.com/json/{urllib.parse.quote(ip)}"
                "?lang=zh-CN&fields=status,country,regionName,city,isp"
            )
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "afterdusk-collector/1.0"})
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                if isinstance(payload, dict) and payload.get("status") == "success":
                    cache[ip] = {
                        "country": str(payload.get("country") or "").strip(),
                        "region": str(payload.get("regionName") or "").strip(),
                        "city": str(payload.get("city") or "").strip(),
                        "isp": str(payload.get("isp") or "").strip(),
                        "ts": now_ts,
                    }
                lookups += 1
            except Exception:
                # Stop early if network is unavailable so timer never stalls
                break

    # Keep bounded to 2000 newest entries
    if len(cache) > 2000:
        ordered = sorted(cache.items(), key=lambda kv: int(kv[1].get("ts", 0)), reverse=True)
        cache = dict(ordered[:2000])

    return cache


def collect_backups():
    items = []
    if not os.path.isdir(BACKUP_ROOT):
        return items
    try:
        names = sorted(
            [
                d
                for d in os.listdir(BACKUP_ROOT)
                if os.path.isdir(os.path.join(BACKUP_ROOT, d))
            ],
            reverse=True,
        )
        for name in names[:6]:
            full = os.path.join(BACKUP_ROOT, name)
            total_bytes = 0
            file_count = 0
            for root, _, files in os.walk(full):
                for fn in files:
                    file_count += 1
                    try:
                        total_bytes += os.path.getsize(os.path.join(root, fn))
                    except OSError:
                        pass
            items.append(
                {
                    "name": name,
                    "files": file_count,
                    "size_mb": round(total_bytes / (1024 * 1024), 2),
                }
            )
    except Exception:
        pass
    return items


def collect_system():
    uptime_sec = 0
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as fh:
            uptime_sec = int(float(fh.read().split()[0]))
    except Exception:
        pass
    days, rem = divmod(uptime_sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    uptime_str = f"{days} 天 {hours} 小时 {mins} 分" if days else f"{hours} 小时 {mins} 分"

    load_avg = ""
    try:
        with open("/proc/loadavg", "r", encoding="utf-8") as fh:
            load_avg = " / ".join(fh.read().split()[:3])
    except Exception:
        pass

    mem_total = 0
    mem_avail = 0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1]) // 1024
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1]) // 1024
    except Exception:
        pass
    mem_used = max(0, mem_total - mem_avail)
    mem_pct = round(mem_used * 100.0 / mem_total, 1) if mem_total else 0.0

    disk = shutil.disk_usage("/")
    disk_total_gb = round(disk.total / (1024 ** 3), 1)
    disk_used_gb = round(disk.used / (1024 ** 3), 1)
    disk_pct = round(disk.used * 100.0 / disk.total, 1) if disk.total else 0.0

    cpu_temp_c = None
    for zone in (
        "/sys/class/thermal/thermal_zone0/temp",
        "/sys/class/thermal/thermal_zone1/temp",
    ):
        try:
            with open(zone, "r", encoding="utf-8") as fh:
                raw = int(fh.read().strip())
                cpu_temp_c = round(raw / 1000.0, 1) if raw > 1000 else float(raw)
                break
        except Exception:
            continue

    services = {}
    for unit in (
        "nginx",
        "twilight-api",
        "navidrome",
        "cloudflared",
        "twilight-backup.timer",
        "twilight-stats.timer",
        "twilight-news.timer",
    ):
        try:
            res = subprocess.run(
                ["systemctl", "is-active", unit],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            services[unit] = (res.stdout or "unknown").strip() or "unknown"
        except Exception:
            services[unit] = "unknown"

    return {
        "uptime_sec": uptime_sec,
        "uptime_str": uptime_str,
        "load_avg": load_avg,
        "mem_used_mb": mem_used,
        "mem_total_mb": mem_total,
        "mem_pct": mem_pct,
        "disk_used_gb": disk_used_gb,
        "disk_total_gb": disk_total_gb,
        "disk_pct": disk_pct,
        "cpu_temp_c": cpu_temp_c,
        "services": services,
        "backups": collect_backups(),
    }


def atomic_write_json(path: str, payload: dict, mode: int, owner: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
    except Exception:
        os.unlink(tmp)
        raise
    os.chmod(tmp, mode)
    if pwd is not None:
        try:
            pw = pwd.getpwnam(owner)
            os.chown(tmp, pw.pw_uid, pw.pw_gid)
        except Exception:
            pass
    os.replace(tmp, path)


def main() -> None:
    now = datetime.datetime.now(tz=CST_TZ)
    cursor, nginx_data = collect_music_nginx()
    music_ips = [v.get("ip") for v in nginx_data.get("recent_visits", []) if v.get("ip")]
    main_ips = _collect_main_visit_ips()
    geo_cache = enrich_geo_cache(main_ips + music_ips)

    # Enrich music recent_visits with geo_cache labels for instant display
    for item in nginx_data.get("recent_visits", []):
        geo_label, isp = format_geo(
            item.get("country", ""),
            item.get("region", ""),
            item.get("city", ""),
            geo_cache.get(item.get("ip", "")),
        )
        item["geo"] = geo_label
        item["isp"] = isp

    payload = {
        "collected_at": now.strftime("%Y.%m.%d %H:%M"),
        "navidrome": collect_navidrome(),
        "nginx": nginx_data,
        "system": collect_system(),
    }
    atomic_write_json(CURSOR_PATH, cursor, 0o600, "root")
    atomic_write_json(GEO_CACHE_PATH, geo_cache, 0o640, TARGET_USER)
    atomic_write_json(OUT_PATH, payload, 0o640, TARGET_USER)


if __name__ == "__main__":
    main()
