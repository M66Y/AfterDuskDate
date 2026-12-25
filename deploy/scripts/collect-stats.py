#!/usr/bin/env python3
"""Periodic RK3566 stats collector (runs as root via twilight-stats.timer every 5 min).
Reads Navidrome SQLite (strictly read-only), Nginx music_access.log (incremental byte offset),
and Linux hardware telemetry, then atomically writes a sanitized JSON snapshot readable by
the non-root `twilight` user at /var/lib/twilight/runtime_stats.json.
Never reads or outputs passwords, tokens, or raw visitor IPs.
"""
import contextlib
import datetime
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

try:
    from zoneinfo import ZoneInfo

    CST_TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    CST_TZ = datetime.timezone(datetime.timedelta(hours=8))

ND_DB = os.environ.get("NAVIDROME_DB", "/var/lib/navidrome/navidrome.db")
MUSIC_LOG = os.environ.get("MUSIC_ACCESS_LOG", "/var/log/nginx/music_access.log")
OUT_PATH = os.environ.get("TWILIGHT_RUNTIME_STATS", "/var/lib/twilight/runtime_stats.json")
CURSOR_PATH = os.environ.get("TWILIGHT_STATS_CURSOR", "/var/lib/twilight/stats_cursor.json")
TARGET_USER = os.environ.get("TWILIGHT_STATS_OWNER", "twilight")

NGINX_LINE_RE = re.compile(
    r'\[(?P<dt>\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2}\s+[+-]\d{4})\]\s+'
    r'"(?P<method>[A-Z]+)\s+(?P<uri>\S+)\s+HTTP/[0-9.]+"\s+(?P<status>\d{3})'
)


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


def _load_cursor():
    try:
        with open(CURSOR_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"inode": 0, "offset": 0, "daily": {}}


def collect_music_nginx():
    cursor = _load_cursor()
    daily = cursor.get("daily")
    if not isinstance(daily, dict):
        daily = {}

    if os.path.exists(MUSIC_LOG):
        st = os.stat(MUSIC_LOG)
        inode = int(st.st_ino)
        offset = int(cursor.get("offset", 0))
        if inode != int(cursor.get("inode", 0)) or st.st_size < offset:
            offset = 0

        with open(MUSIC_LOG, "r", encoding="utf-8", errors="ignore") as fh:
            fh.seek(offset)
            for line in fh:
                m = NGINX_LINE_RE.search(line)
                if not m:
                    continue
                try:
                    dt = datetime.datetime.strptime(m.group("dt"), "%d/%b/%Y:%H:%M:%S %z")
                    day = dt.astimezone(CST_TZ).strftime("%Y-%m-%d")
                except Exception:
                    continue
                uri = m.group("uri")
                status = int(m.group("status"))
                bucket = daily.setdefault(
                    day, {"page": 0, "login": 0, "stream": 0, "err4xx": 0, "err5xx": 0}
                )
                if uri == "/" or uri.startswith("/app/"):
                    bucket["page"] += 1
                elif uri.startswith("/auth/login"):
                    bucket["login"] += 1
                elif uri.startswith("/rest/stream"):
                    bucket["stream"] += 1
                if 400 <= status < 500:
                    bucket["err4xx"] += 1
                elif status >= 500:
                    bucket["err5xx"] += 1
            new_offset = fh.tell()

        cursor["inode"] = inode
        cursor["offset"] = new_offset

    # Keep only last 30 days in cursor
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
    }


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
    payload = {
        "collected_at": now.strftime("%Y.%m.%d %H:%M"),
        "navidrome": collect_navidrome(),
        "nginx": nginx_data,
        "system": collect_system(),
    }
    atomic_write_json(CURSOR_PATH, cursor, 0o600, "root")
    atomic_write_json(OUT_PATH, payload, 0o640, TARGET_USER)


if __name__ == "__main__":
    main()
