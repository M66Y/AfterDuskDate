#!/usr/bin/env python3
"""Lightweight zero-dependency API for Twilight (afterdusk.date):
- /api/health       : Health probe (GET / HEAD)
- /api/comments     : SQLite-backed anonymous comments with WAL, locks, page allowlist,
                      blocked-words cooldown, honeypot, Origin check, and global rate limit
- /api/now-playing  : Thread-safe cached proxy to local Navidrome Subsonic getNowPlaying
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
COOLDOWN_SEC = max(0, int(os.environ.get("TWILIGHT_COOLDOWN", "5")))
GLOBAL_LIMIT = max(1, int(os.environ.get("TWILIGHT_GLOBAL_LIMIT", "20")))
GLOBAL_WINDOW_SEC = max(1, int(os.environ.get("TWILIGHT_GLOBAL_WINDOW", "60")))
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

_cache_lock = threading.Lock()
_now_cache = {"ts": 0.0, "data": None}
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


def format_utc_iso(ts: int) -> str:
    dt = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_ip(ip: str) -> str:
    return hmac.new(_IP_SALT, ip.encode("utf-8"), hashlib.sha256).hexdigest()[:16]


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


def is_origin_allowed(origin: str) -> bool:
    if not origin:
        return True
    norm = origin.strip().rstrip("/").lower()
    return norm in ALLOWED_ORIGINS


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
        req = urllib.request.Request(url, headers={"User-Agent": "afterdusk-api/1.1"})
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
        # Rate-limit error logs under lock and never log URLs/tokens/credentials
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
        # Keep journal logs concise for eMMC longevity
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

    def _handle_read(self, head_only: bool):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            return self.send_json(200, {"ok": True}, head_only=head_only)
        if parsed.path == "/api/now-playing":
            return self.send_json(200, fetch_now_playing(), head_only=head_only)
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

    def do_POST(self):
        try:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/api/comments":
                return self.send_json(404, {"ok": False, "error": "not_found"})

            origin = self.headers.get("Origin", "")
            if not is_origin_allowed(origin):
                return self.send_json(403, {"ok": False, "error": "forbidden_origin"})

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.send_json(400, {"ok": False, "error": "invalid_length"})
            if length <= 0 or length > 4096:
                return self.send_json(400, {"ok": False, "error": "invalid_body"})

            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                return self.send_json(400, {"ok": False, "error": "invalid_json"})

            # Strict object/type checks (required for safe honeypot & page validation)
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

            # Honeypot and blocked words both trigger per-IP cooldown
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
