#!/usr/bin/env python3
"""Lightweight zero-dependency API for Twilight (afterdusk.date):
- /api/health       : Health probe (GET / HEAD)
- /api/comments     : SQLite-backed anonymous comments with WAL, locks, page allowlist,
                      blocked-words cooldown, honeypot, Origin check, and global rate limit
- /api/now-playing  : Thread-safe cached proxy to local Navidrome Subsonic getNowPlaying
- /api/hit          : Privacy-safe daily PV/UV counter (POST, daily salted visitor hash)
- /api/stats        : Public aggregated overview (GET / HEAD, 15s cache, zero PII)
- /api/stats/detail : Owner-only detailed dashboard (GET / HEAD, Bearer token + brute-force lock)
"""
import collections
import contextlib
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from zoneinfo import ZoneInfo

    CST_TZ = ZoneInfo("Asia/Shanghai")
except Exception:
    CST_TZ = datetime.timezone(datetime.timedelta(hours=8))

HOST = os.environ.get("TWILIGHT_HOST", "127.0.0.1")
PORT = int(os.environ.get("TWILIGHT_PORT", "8787"))
DB_PATH = os.environ.get("TWILIGHT_DB", "/var/lib/twilight/comments.db")
RUNTIME_STATS_PATH = os.environ.get(
    "TWILIGHT_RUNTIME_STATS", "/var/lib/twilight/runtime_stats.json"
)
ADMIN_TOKEN = os.environ.get("TWILIGHT_ADMIN_TOKEN", "").strip()
COOLDOWN_SEC = max(0, int(os.environ.get("TWILIGHT_COOLDOWN", "5")))
GLOBAL_LIMIT = max(1, int(os.environ.get("TWILIGHT_GLOBAL_LIMIT", "20")))
GLOBAL_WINDOW_SEC = max(1, int(os.environ.get("TWILIGHT_GLOBAL_WINDOW", "60")))
HIT_LIMIT = max(1, int(os.environ.get("TWILIGHT_HIT_LIMIT", "30")))
HIT_WINDOW_SEC = 60
AUTH_FAIL_LIMIT = 5
AUTH_FAIL_WINDOW_SEC = 300
MAX_IP_ENTRIES = 10000

BLOCKED_WORDS = [
    w.strip().lower()
    for w in os.environ.get(
        "TWILIGHT_BLOCKED",
        "广告,代刷,兼职,刷单,赌博,色情,vx,wechat,qq群,加微",
    ).split(",")
    if w.strip()
]

ALLOWED_ORIGINS = {
    o.strip().rstrip("/").lower()
    for o in os.environ.get(
        "TWILIGHT_ALLOWED_ORIGINS",
        "https://afterdusk.date,https://www.afterdusk.date",
    ).split(",")
    if o.strip()
}

EXTRA_ALLOWED_PAGES = {
    p.strip().rstrip("/") or "/"
    for p in os.environ.get("TWILIGHT_ALLOWED_PAGES", "").split(",")
    if p.strip()
}

STATIC_ALLOWED_PAGES = {"/", "/archive"} | EXTRA_ALLOWED_PAGES
NOTE_PAGE_RE = re.compile(
    r"^/notes/[A-Za-z0-9\u4e00-\u9fff\u3040-\u30ff][A-Za-z0-9\u4e00-\u9fff\u3040-\u30ff._-]{0,99}$"
)

# Optional Navidrome Subsonic API credentials (set in /etc/twilight/env)
ND_URL = os.environ.get("NAVIDROME_URL", "http://127.0.0.1:4533").rstrip("/")
ND_USER = os.environ.get("NAVIDROME_USER", "")
ND_PASS = os.environ.get("NAVIDROME_PASS", "")
ND_PUBLIC_URL = os.environ.get("NAVIDROME_PUBLIC_URL", "https://music.afterdusk.date")

# Secret salt for one-way ip_hash (ephemeral fallback if unset so raw IPv4 cannot be rainbow-tabled)
_IP_SALT = (os.environ.get("TWILIGHT_IP_SALT") or secrets.token_hex(16)).encode("utf-8")

_rate_lock = threading.Lock()
_ip_last_post = collections.OrderedDict()
_global_posts = collections.deque()

_hit_lock = threading.Lock()
_ip_hits = collections.OrderedDict()

_auth_lock = threading.Lock()
_auth_fails = collections.OrderedDict()

_cache_lock = threading.Lock()
_now_cache = {"ts": 0.0, "data": None}
_stats_cache = {"ts": 0.0, "data": None}
_last_np_err_ts = 0.0


def _log_err(msg: str) -> None:
    sys.stderr.write(f"[twilight-api] {msg}\n")
    sys.stderr.flush()


def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    parent = os.path.dirname(DB_PATH)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with contextlib.closing(open_db()) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                page TEXT NOT NULL,
                name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                label TEXT NOT NULL,
                ip_hash TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_comments_page ON comments(page, id DESC)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS page_daily (
                day TEXT NOT NULL,
                page TEXT NOT NULL,
                pv INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, page)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS visitor_daily (
                day TEXT NOT NULL,
                ip_hash TEXT NOT NULL,
                PRIMARY KEY (day, ip_hash)
            )
            """
        )


def has_blocked(text: str) -> bool:
    low = text.lower()
    return any(word in low for word in BLOCKED_WORDS)


def normalize_page(raw: str):
    if not isinstance(raw, str):
        return None
    decoded = urllib.parse.unquote(raw).strip()
    if not decoded:
        return "/"
    if (
        len(decoded) > 120
        or "\\" in decoded
        or ".." in decoded
        or "?" in decoded
        or "#" in decoded
        or "//" in decoded
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded)
    ):
        return None
    if not decoded.startswith("/"):
        decoded = "/" + decoded
    return decoded.rstrip("/") or "/"


def is_allowed_page(page: str) -> bool:
    if not page:
        return False
    return page in STATIC_ALLOWED_PAGES or bool(NOTE_PAGE_RE.fullmatch(page))


def format_cst_label(ts: int) -> str:
    dt = datetime.datetime.fromtimestamp(ts, tz=CST_TZ)
    return dt.strftime("%Y.%m.%d %H:%M")


def format_cst_day(ts: float) -> str:
    dt = datetime.datetime.fromtimestamp(ts, tz=CST_TZ)
    return dt.strftime("%Y-%m-%d")


def format_utc_iso(ts: int) -> str:
    dt = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_ip(ip: str) -> str:
    return hmac.new(_IP_SALT, ip.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def hash_daily_visitor(day: str, ip: str) -> str:
    msg = f"uv:{day}:{ip}".encode("utf-8")
    return hmac.new(_IP_SALT, msg, hashlib.sha256).hexdigest()[:16]


def _prune_rate_state(now: float) -> None:
    ttl = max(COOLDOWN_SEC, 60)
    if len(_ip_last_post) > 512:
        cutoff = now - ttl
        while _ip_last_post:
            oldest_ip, oldest_ts = next(iter(_ip_last_post.items()))
            if oldest_ts >= cutoff:
                break
            _ip_last_post.popitem(last=False)
    while len(_ip_last_post) > MAX_IP_ENTRIES:
        _ip_last_post.popitem(last=False)
    win_cutoff = now - GLOBAL_WINDOW_SEC
    while _global_posts and _global_posts[0] < win_cutoff:
        _global_posts.popleft()


def check_and_record_rate(ip: str, now: float, count_global: bool = True):
    """Atomically check cooldown/global limit and record the timestamp.
    Returns (allowed: bool, wait_seconds: int).
    """
    with _rate_lock:
        _prune_rate_state(now)
        last = _ip_last_post.get(ip, 0.0)
        if COOLDOWN_SEC > 0 and last and (now - last) < COOLDOWN_SEC:
            wait = int(COOLDOWN_SEC - (now - last)) + 1
            return False, wait
        if count_global and len(_global_posts) >= GLOBAL_LIMIT:
            oldest = _global_posts[0]
            wait = max(1, int(GLOBAL_WINDOW_SEC - (now - oldest)) + 1)
            return False, wait
        _ip_last_post[ip] = now
        _ip_last_post.move_to_end(ip)
        while len(_ip_last_post) > MAX_IP_ENTRIES:
            _ip_last_post.popitem(last=False)
        if count_global:
            _global_posts.append(now)
        return True, 0


def check_and_record_hit(ip: str, now: float) -> bool:
    cutoff = now - HIT_WINDOW_SEC
    with _hit_lock:
        if len(_ip_hits) > 512:
            while _ip_hits:
                _, dq = next(iter(_ip_hits.items()))
                if dq and dq[-1] >= cutoff:
                    break
                _ip_hits.popitem(last=False)
        dq = _ip_hits.get(ip)
        if dq is None:
            dq = collections.deque()
            _ip_hits[ip] = dq
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= HIT_LIMIT:
            return False
        dq.append(now)
        _ip_hits.move_to_end(ip)
        while len(_ip_hits) > MAX_IP_ENTRIES:
            _ip_hits.popitem(last=False)
        return True


def check_auth_lock(ip: str, now: float):
    """Returns (locked: bool, wait_seconds: int)."""
    cutoff = now - AUTH_FAIL_WINDOW_SEC
    with _auth_lock:
        dq = _auth_fails.get(ip)
        if not dq:
            return False, 0
        while dq and dq[0] < cutoff:
            dq.popleft()
        if not dq:
            _auth_fails.pop(ip, None)
            return False, 0
        if len(dq) >= AUTH_FAIL_LIMIT:
            wait = max(1, int(AUTH_FAIL_WINDOW_SEC - (now - dq[0])) + 1)
            return True, wait
        return False, 0


def record_auth_fail(ip: str, now: float) -> None:
    cutoff = now - AUTH_FAIL_WINDOW_SEC
    with _auth_lock:
        dq = _auth_fails.get(ip)
        if dq is None:
            dq = collections.deque()
            _auth_fails[ip] = dq
        while dq and dq[0] < cutoff:
            dq.popleft()
        dq.append(now)
        _auth_fails.move_to_end(ip)
        while len(_auth_fails) > 2048:
            _auth_fails.popitem(last=False)


def clear_auth_fail(ip: str) -> None:
    with _auth_lock:
        _auth_fails.pop(ip, None)


def is_origin_allowed(origin: str) -> bool:
    if not origin:
        return True
    norm = origin.strip().rstrip("/").lower()
    return norm in ALLOWED_ORIGINS


def load_runtime_stats():
    try:
        with open(RUNTIME_STATS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _last_n_days(n: int, now: float):
    today = datetime.datetime.fromtimestamp(now, tz=CST_TZ).date()
    return [
        (today - datetime.timedelta(days=offset)).strftime("%Y-%m-%d")
        for offset in range(n - 1, -1, -1)
    ]


def build_public_stats(now: float):
    with _cache_lock:
        if _stats_cache["data"] is not None and (now - _stats_cache["ts"]) < 15.0:
            return _stats_cache["data"]

    days = _last_n_days(7, now)
    today = days[-1]
    start_day = days[0]

    with contextlib.closing(open_db()) as conn:
        total_pv = int(conn.execute("SELECT COALESCE(SUM(pv), 0) FROM page_daily").fetchone()[0])
        total_uv = int(conn.execute("SELECT COUNT(*) FROM visitor_daily").fetchone()[0])
        today_pv = int(
            conn.execute(
                "SELECT COALESCE(SUM(pv), 0) FROM page_daily WHERE day = ?", (today,)
            ).fetchone()[0]
        )
        today_uv = int(
            conn.execute(
                "SELECT COUNT(*) FROM visitor_daily WHERE day = ?", (today,)
            ).fetchone()[0]
        )
        total_comments = int(conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0])
        pv_rows = dict(
            conn.execute(
                "SELECT day, SUM(pv) FROM page_daily WHERE day >= ? GROUP BY day",
                (start_day,),
            ).fetchall()
        )
        uv_rows = dict(
            conn.execute(
                "SELECT day, COUNT(*) FROM visitor_daily WHERE day >= ? GROUP BY day",
                (start_day,),
            ).fetchall()
        )

    series_7d = [
        {
            "day": d,
            "label": d[5:].replace("-", "."),
            "pv": int(pv_rows.get(d, 0) or 0),
            "uv": int(uv_rows.get(d, 0) or 0),
        }
        for d in days
    ]

    rt = load_runtime_stats() or {}
    nd_pub = rt.get("navidrome") if isinstance(rt.get("navidrome"), dict) else {}
    ng_pub = rt.get("nginx") if isinstance(rt.get("nginx"), dict) else {}
    sys_pub = rt.get("system") if isinstance(rt.get("system"), dict) else {}

    top_tracks = []
    for item in (nd_pub.get("top_tracks") or [])[:5]:
        if isinstance(item, dict):
            top_tracks.append(
                {
                    "title": str(item.get("title", "")),
                    "artist": str(item.get("artist", "")),
                    "play_count": int(item.get("play_count", 0) or 0),
                }
            )

    services_map = sys_pub.get("services") if isinstance(sys_pub.get("services"), dict) else {}
    core_keys = ("nginx", "twilight-api", "navidrome", "cloudflared")
    core_ok = sum(1 for k in core_keys if services_map.get(k) == "active")

    data = {
        "ok": True,
        "updated_at": rt.get("collected_at") or format_cst_label(int(now)),
        "admin_configured": bool(ADMIN_TOKEN),
        "main": {
            "total_pv": total_pv,
            "total_uv": total_uv,
            "today_pv": today_pv,
            "today_uv": today_uv,
            "total_comments": total_comments,
            "series_7d": series_7d,
        },
        "music": {
            "available": bool(nd_pub),
            "songs": int(nd_pub.get("songs", 0) or 0),
            "albums": int(nd_pub.get("albums", 0) or 0),
            "artists": int(nd_pub.get("artists", 0) or 0),
            "total_plays": int(nd_pub.get("total_plays", 0) or 0),
            "top_tracks": top_tracks,
            "music_hits_7d": int(ng_pub.get("music_hits_7d", 0) or 0),
            "stream_hits_7d": int(ng_pub.get("stream_hits_7d", 0) or 0),
        },
        "system": {
            "available": bool(sys_pub),
            "uptime_str": str(sys_pub.get("uptime_str", "")),
            "core_services_ok": core_ok,
            "core_services_total": len(core_keys),
        },
    }

    with _cache_lock:
        _stats_cache["ts"] = now
        _stats_cache["data"] = data
    return data


def build_detail_stats(now: float):
    days = _last_n_days(7, now)
    start_day = days[0]

    with contextlib.closing(open_db()) as conn:
        top_pages_rows = conn.execute(
            """
            SELECT page,
                   SUM(pv) AS total_pv,
                   SUM(CASE WHEN day >= ? THEN pv ELSE 0 END) AS pv_7d
            FROM page_daily
            GROUP BY page
            ORDER BY total_pv DESC
            LIMIT 15
            """,
            (start_day,),
        ).fetchall()
        recent_comments_rows = conn.execute(
            """
            SELECT id, page, name, label, message
            FROM comments
            ORDER BY id DESC
            LIMIT 10
            """
        ).fetchall()

    top_pages = [
        {"page": r[0], "total_pv": int(r[1]), "pv_7d": int(r[2])}
        for r in top_pages_rows
    ]
    recent_comments = [
        {"id": r[0], "page": r[1], "name": r[2], "label": r[3], "message": r[4]}
        for r in recent_comments_rows
    ]

    rt = load_runtime_stats() or {}
    nd = rt.get("navidrome") if isinstance(rt.get("navidrome"), dict) else {}
    ng = rt.get("nginx") if isinstance(rt.get("nginx"), dict) else {}
    sy = rt.get("system") if isinstance(rt.get("system"), dict) else {}

    return {
        "ok": True,
        "collected_at": rt.get("collected_at") or "",
        "top_pages": top_pages,
        "recent_comments": recent_comments,
        "music_detail": {
            "users": nd.get("users") or [],
            "recent_plays": nd.get("recent_plays") or [],
            "top_tracks": nd.get("top_tracks") or [],
            "nginx_music_7d": ng.get("music_series_7d") or [],
            "nginx_music_4xx_7d": int(ng.get("music_4xx_7d", 0) or 0),
            "nginx_music_5xx_7d": int(ng.get("music_5xx_7d", 0) or 0),
        },
        "system_detail": sy,
    }


def fetch_now_playing():
    global _last_np_err_ts
    now = time.time()
    with _cache_lock:
        if _now_cache["data"] is not None and (now - _now_cache["ts"]) < 6.0:
            return _now_cache["data"]

    if not ND_USER or not ND_PASS:
        data = {
            "configured": False,
            "playing": False,
            "url": ND_PUBLIC_URL,
        }
        with _cache_lock:
            _now_cache["ts"] = now
            _now_cache["data"] = data
        return data

    salt = secrets.token_hex(8)
    token = hashlib.md5((ND_PASS + salt).encode("utf-8")).hexdigest()
    params = urllib.parse.urlencode(
        {
            "u": ND_USER,
            "t": token,
            "s": salt,
            "v": "1.16.1",
            "c": "afterdusk",
            "f": "json",
        }
    )
    url = f"{ND_URL}/rest/getNowPlaying.view?{params}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "afterdusk-api/1.2"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        sub_resp = payload.get("subsonic-response", {})
        if not isinstance(sub_resp, dict) or sub_resp.get("status") == "failed":
            raise ValueError("subsonic_failed")
        entries = sub_resp.get("nowPlaying", {}).get("entry", [])
        if isinstance(entries, dict):
            entries = [entries]
        if isinstance(entries, list) and entries and isinstance(entries[0], dict):
            e = entries[0]
            data = {
                "configured": True,
                "playing": True,
                "title": str(e.get("title", "")).strip(),
                "artist": str(e.get("artist", "")).strip(),
                "album": str(e.get("album", "")).strip(),
                "duration": int(e.get("duration", 0) or 0),
                "url": ND_PUBLIC_URL,
            }
        else:
            data = {"configured": True, "playing": False, "url": ND_PUBLIC_URL}
    except Exception as exc:
        should_log = False
        with _cache_lock:
            if now - _last_np_err_ts >= 60.0:
                _last_np_err_ts = now
                should_log = True
        if should_log:
            _log_err(f"now-playing upstream error: {exc.__class__.__name__}")
        data = {"configured": True, "playing": False, "url": ND_PUBLIC_URL}

    with _cache_lock:
        _now_cache["ts"] = now
        _now_cache["data"] = data
    return data


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def send_json(self, code: int, obj, head_only: bool = False):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def client_ip(self) -> str:
        raw = (
            self.headers.get("CF-Connecting-IP")
            or self.headers.get("X-Real-IP")
            or self.client_address[0]
        )
        return raw.strip() or self.client_address[0]

    def _extract_bearer(self) -> str:
        auth = (self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    def _drain_small_body(self, max_bytes: int = 8192) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        if 0 < length <= max_bytes:
            try:
                self.rfile.read(length)
            except Exception:
                return

    def _handle_read(self, head_only: bool):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            return self.send_json(200, {"ok": True}, head_only=head_only)
        if parsed.path == "/api/now-playing":
            return self.send_json(200, fetch_now_playing(), head_only=head_only)
        if parsed.path == "/api/stats":
            return self.send_json(200, build_public_stats(time.time()), head_only=head_only)
        if parsed.path == "/api/stats/detail":
            if not ADMIN_TOKEN:
                return self.send_json(
                    503, {"ok": False, "error": "admin_not_configured"}, head_only=head_only
                )
            ip = self.client_ip()
            now = time.time()
            locked, wait = check_auth_lock(ip, now)
            if locked:
                return self.send_json(
                    429, {"ok": False, "error": "auth_locked", "wait": wait}, head_only=head_only
                )
            provided = self._extract_bearer()
            if not provided or not hmac.compare_digest(provided, ADMIN_TOKEN):
                record_auth_fail(ip, now)
                return self.send_json(
                    401, {"ok": False, "error": "unauthorized"}, head_only=head_only
                )
            clear_auth_fail(ip)
            return self.send_json(200, build_detail_stats(now), head_only=head_only)
        if parsed.path == "/api/comments":
            qs = urllib.parse.parse_qs(parsed.query)
            raw_page = (qs.get("page") or ["/"])[0]
            page = normalize_page(raw_page)
            if not is_allowed_page(page):
                return self.send_json(
                    400, {"ok": False, "error": "invalid_page"}, head_only=head_only
                )
            with contextlib.closing(open_db()) as conn:
                rows = conn.execute(
                    "SELECT id, name, message, created_at, label FROM comments WHERE page = ? ORDER BY id DESC LIMIT 100",
                    (page,),
                ).fetchall()
            items = [
                {
                    "id": r[0],
                    "name": r[1],
                    "message": r[2],
                    "iso": format_utc_iso(r[3]),
                    "label": r[4],
                }
                for r in rows
            ]
            return self.send_json(200, {"ok": True, "items": items}, head_only=head_only)
        return self.send_json(404, {"ok": False, "error": "not_found"}, head_only=head_only)

    def do_GET(self):
        try:
            self._handle_read(head_only=False)
        except Exception as exc:
            _log_err(f"GET error: {exc.__class__.__name__}")
            self.send_json(500, {"ok": False, "error": "internal_error"})

    def do_HEAD(self):
        try:
            self._handle_read(head_only=True)
        except Exception as exc:
            _log_err(f"HEAD error: {exc.__class__.__name__}")
            self.send_json(500, {"ok": False, "error": "internal_error"}, head_only=True)

    def _handle_hit(self):
        origin = self.headers.get("Origin", "")
        if not is_origin_allowed(origin):
            self._drain_small_body()
            return self.send_json(403, {"ok": False, "error": "forbidden_origin"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_json(400, {"ok": False, "error": "invalid_length"})
        if length <= 0 or length > 512:
            self._drain_small_body()
            return self.send_json(400, {"ok": False, "error": "invalid_body"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return self.send_json(400, {"ok": False, "error": "invalid_json"})
        if not isinstance(data, dict) or not isinstance(data.get("page", "/"), str):
            return self.send_json(400, {"ok": False, "error": "invalid_fields"})
        page = normalize_page(data.get("page", "/"))
        if not is_allowed_page(page):
            return self.send_json(400, {"ok": False, "error": "invalid_page"})

        ip = self.client_ip()
        now = time.time()
        if not check_and_record_hit(ip, now):
            return self.send_json(429, {"ok": False, "error": "rate_limited"})

        day = format_cst_day(now)
        vhash = hash_daily_visitor(day, ip)
        with contextlib.closing(open_db()) as conn, conn:
            conn.execute(
                """
                INSERT INTO page_daily (day, page, pv) VALUES (?, ?, 1)
                ON CONFLICT(day, page) DO UPDATE SET pv = pv + 1
                """,
                (day, page),
            )
            conn.execute(
                "INSERT OR IGNORE INTO visitor_daily (day, ip_hash) VALUES (?, ?)",
                (day, vhash),
            )
        with _cache_lock:
            _stats_cache["data"] = None
        return self.send_json(200, {"ok": True})

    def do_POST(self):
        try:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/hit":
                return self._handle_hit()
            if parsed.path != "/api/comments":
                return self.send_json(404, {"ok": False, "error": "not_found"})

            origin = self.headers.get("Origin", "")
            if not is_origin_allowed(origin):
                self._drain_small_body()
                return self.send_json(403, {"ok": False, "error": "forbidden_origin"})

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.send_json(400, {"ok": False, "error": "invalid_length"})
            if length <= 0 or length > 4096:
                self._drain_small_body()
                return self.send_json(400, {"ok": False, "error": "invalid_body"})

            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self.send_json(400, {"ok": False, "error": "invalid_json"})

            if not isinstance(data, dict):
                return self.send_json(400, {"ok": False, "error": "invalid_json"})

            raw_name = data.get("name")
            raw_message = data.get("message")
            raw_page = data.get("page", "/")
            raw_honeypot = data.get("website", "")

            if (
                not isinstance(raw_name, str)
                or not isinstance(raw_message, str)
                or not isinstance(raw_page, str)
                or not isinstance(raw_honeypot, str)
            ):
                return self.send_json(400, {"ok": False, "error": "invalid_fields"})

            page = normalize_page(raw_page)
            if not is_allowed_page(page):
                return self.send_json(400, {"ok": False, "error": "invalid_page"})

            name = raw_name.strip()
            message = raw_message.strip()
            if not name or not message:
                return self.send_json(400, {"ok": False, "error": "empty_fields"})
            if len(name) > 24 or len(message) > 240:
                return self.send_json(400, {"ok": False, "error": "too_long"})

            ip = self.client_ip()
            now = time.time()

            if raw_honeypot.strip():
                allowed, wait = check_and_record_rate(ip, now, count_global=False)
                if not allowed:
                    return self.send_json(
                        429, {"ok": False, "error": "cooldown", "wait": wait}
                    )
                return self.send_json(400, {"ok": False, "error": "blocked"})

            if has_blocked(name) or has_blocked(message):
                allowed, wait = check_and_record_rate(ip, now, count_global=False)
                if not allowed:
                    return self.send_json(
                        429, {"ok": False, "error": "cooldown", "wait": wait}
                    )
                return self.send_json(400, {"ok": False, "error": "blocked"})

            allowed, wait = check_and_record_rate(ip, now, count_global=True)
            if not allowed:
                return self.send_json(
                    429, {"ok": False, "error": "cooldown", "wait": wait}
                )

            ts = int(now)
            label = format_cst_label(ts)
            ip_hash = hash_ip(ip)

            with contextlib.closing(open_db()) as conn, conn:
                cur = conn.execute(
                    "INSERT INTO comments (page, name, message, created_at, label, ip_hash) VALUES (?, ?, ?, ?, ?, ?)",
                    (page, name, message, ts, label, ip_hash),
                )
                cid = cur.lastrowid

            with _cache_lock:
                _stats_cache["data"] = None

            return self.send_json(
                201,
                {
                    "ok": True,
                    "item": {
                        "id": cid,
                        "name": name,
                        "message": message,
                        "iso": format_utc_iso(ts),
                        "label": label,
                    },
                },
            )
        except Exception as exc:
            _log_err(f"POST error: {exc.__class__.__name__}")
            self.send_json(500, {"ok": False, "error": "internal_error"})


if __name__ == "__main__":
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.serve_forever()
