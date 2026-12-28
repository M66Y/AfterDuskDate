#!/usr/bin/env python3
"""Unit and HTTP integration tests for deploy/api/twilight_api.py."""
import concurrent.futures
import http.client
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

import importlib.util


def load_api_module():
    path = os.path.join(os.path.dirname(__file__), "twilight_api.py")
    spec = importlib.util.spec_from_file_location("twilight_api", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TwilightApiTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.api = load_api_module()
        self.api.DB_PATH = os.path.join(self.tmpdir.name, "comments.db")
        self.api.COOLDOWN_SEC = 5
        self.api.GLOBAL_LIMIT = 5
        self.api.GLOBAL_WINDOW_SEC = 60
        self.api.ND_USER = ""
        self.api.ND_PASS = ""
        self.api.init_db()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.api.Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmpdir.cleanup()

    def req(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = body if isinstance(body, (bytes, str)) else json.dumps(body)
            if isinstance(payload, str):
                payload = payload.encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("Content-Length", str(len(payload)))
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        data = json.loads(raw.decode("utf-8")) if raw else None
        status = resp.status
        resp_headers = dict(resp.getheaders())
        conn.close()
        return status, resp_headers, data

    def test_sqlite_wal_enabled(self):
        conn = sqlite3.connect(self.api.DB_PATH)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        conn.close()
        self.assertEqual(mode.lower(), "wal")

    def test_health_get_and_head(self):
        code, hdrs, data = self.req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(data, {"ok": True})
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")

        code_h, hdrs_h, data_h = self.req("HEAD", "/api/health")
        self.assertEqual(code_h, 200)
        self.assertIsNone(data_h)
        self.assertGreater(int(hdrs_h.get("Content-Length", "0")), 0)

    def test_comments_head_and_now_playing_head(self):
        code_c, _, data_c = self.req("HEAD", "/api/comments?page=/")
        self.assertEqual(code_c, 200)
        self.assertIsNone(data_c)

        code_n, _, data_n = self.req("HEAD", "/api/now-playing")
        self.assertEqual(code_n, 200)
        self.assertIsNone(data_n)

    def test_post_and_get_valid_comment_and_unicode_note_page(self):
        code, _, data = self.req(
            "POST",
            "/api/comments",
            {"page": "/notes/%E6%B5%8B%E8%AF%95-01", "name": "旅人", "message": "你好，黄昏之时！"},
            {"CF-Connecting-IP": "198.51.100.1", "Origin": "https://afterdusk.date"},
        )
        self.assertEqual(code, 201)
        self.assertTrue(data["ok"])
        self.assertRegex(data["item"]["label"], r"^\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}$")

        code_g, _, data_g = self.req("GET", "/api/comments?page=/notes/%E6%B5%8B%E8%AF%95-01")
        self.assertEqual(code_g, 200)
        self.assertEqual(len(data_g["items"]), 1)
        self.assertEqual(data_g["items"][0]["name"], "旅人")

    def test_non_dict_and_bad_type_json_rejected(self):
        for raw in ("[]", "null", "123", '"hello"', "{bad"):
            code, _, data = self.req("POST", "/api/comments", raw, {"CF-Connecting-IP": "198.51.100.2"})
            self.assertEqual(code, 400, f"failed for raw={raw}")
            self.assertEqual(data["error"], "invalid_json")

        for body in (
            {"page": "/", "name": ["a"], "message": "hi"},
            {"page": "/", "name": "a", "message": 123},
            {"page": 1, "name": "a", "message": "hi"},
            {"page": "/", "name": "a", "message": "hi", "website": ["x"]},
        ):
            code, _, data = self.req("POST", "/api/comments", body, {"CF-Connecting-IP": "198.51.100.3"})
            self.assertEqual(code, 400)
            self.assertEqual(data["error"], "invalid_fields")

    def test_page_allowlist(self):
        for bad_page in ("/admin", "/fake/path", "/notes/../etc/passwd", "/notes/%2e%2e/x", "/?x=1", "/a//b"):
            code, _, data = self.req("GET", f"/api/comments?page={bad_page}")
            self.assertEqual(code, 400, f"GET allowed {bad_page}")
            self.assertEqual(data["error"], "invalid_page")

            code_p, _, data_p = self.req(
                "POST",
                "/api/comments",
                {"page": bad_page, "name": "a", "message": "b"},
                {"CF-Connecting-IP": "198.51.100.4"},
            )
            self.assertEqual(code_p, 400, f"POST allowed {bad_page}")
            self.assertEqual(data_p["error"], "invalid_page")

    def test_origin_check(self):
        code, _, data = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "a", "message": "b"},
            {"Origin": "https://evil.example", "CF-Connecting-IP": "198.51.100.5"},
        )
        self.assertEqual(code, 403)
        self.assertEqual(data["error"], "forbidden_origin")

    def test_blocked_word_and_honeypot_trigger_cooldown(self):
        code1, _, data1 = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "游客", "message": "加微领福利"},
            {"CF-Connecting-IP": "198.51.100.6"},
        )
        self.assertEqual(code1, 400)
        self.assertEqual(data1["error"], "blocked")

        code2, _, data2 = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "游客", "message": "正常留言"},
            {"CF-Connecting-IP": "198.51.100.6"},
        )
        self.assertEqual(code2, 429)
        self.assertEqual(data2["error"], "cooldown")

        # Honeypot
        code3, _, data3 = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "机器人", "message": "你好", "website": "https://spam.example"},
            {"CF-Connecting-IP": "198.51.100.7"},
        )
        self.assertEqual(code3, 400)
        self.assertEqual(data3["error"], "blocked")

        code4, _, data4 = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "机器人", "message": "你好"},
            {"CF-Connecting-IP": "198.51.100.7"},
        )
        self.assertEqual(code4, 429)

    def test_global_rate_limit_and_concurrent_safety(self):
        # 8 distinct IPs racing concurrently; GLOBAL_LIMIT = 5
        def send(i):
            return self.req(
                "POST",
                "/api/comments",
                {"page": "/", "name": f"u{i}", "message": f"msg{i}"},
                {"CF-Connecting-IP": f"203.0.113.{i}"},
            )[0]

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            codes = list(ex.map(send, range(1, 9)))

        self.assertEqual(codes.count(201), 5)
        self.assertEqual(codes.count(429), 3)

    def test_salted_ip_hash(self):
        h1 = self.api.hash_ip("203.0.113.10")
        raw_sha = __import__("hashlib").sha256(b"203.0.113.10").hexdigest()[:16]
        self.assertNotEqual(h1, raw_sha)
        self.assertEqual(len(h1), 16)

    def test_now_playing_unconfigured_cached(self):
        code, _, data = self.req("GET", "/api/now-playing")
        self.assertEqual(code, 200)
        self.assertFalse(data["configured"])
        self.assertFalse(data["playing"])

    def test_not_found(self):
        code, _, data = self.req("GET", "/api/nope")
        self.assertEqual(code, 404)
        self.assertEqual(data["error"], "not_found")

        code_h, _, data_h = self.req("HEAD", "/api/nope")
        self.assertEqual(code_h, 404)
        self.assertIsNone(data_h)

        code_b, _, data_b = self.req("HEAD", "/api/comments?page=/admin")
        self.assertEqual(code_b, 400)
        self.assertIsNone(data_b)

    def test_body_size_whitespace_too_long_and_ip_trim(self):
        code, _, data = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "   ", "message": "   "},
            {"CF-Connecting-IP": "198.51.100.20"},
        )
        self.assertEqual(code, 400)
        self.assertEqual(data["error"], "empty_fields")

        code, _, data = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "a" * 25, "message": "ok"},
            {"CF-Connecting-IP": "198.51.100.20"},
        )
        self.assertEqual(code, 400)
        self.assertEqual(data["error"], "too_long")

        code, _, data = self.req(
            "POST",
            "/api/comments",
            "x" * 4097,
            {"CF-Connecting-IP": "198.51.100.20"},
        )
        self.assertEqual(code, 400)
        self.assertEqual(data["error"], "invalid_body")

        code1, _, _ = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "u", "message": "first"},
            {"CF-Connecting-IP": "198.51.100.21"},
        )
        code2, _, data2 = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "u", "message": "second"},
            {"CF-Connecting-IP": " 198.51.100.21 "},
        )
        self.assertEqual(code1, 201)
        self.assertEqual(code2, 429)
        self.assertEqual(data2["error"], "cooldown")

    def test_ip_salt_env_persists_across_reload(self):
        old = os.environ.get("TWILIGHT_IP_SALT")
        try:
            os.environ["TWILIGHT_IP_SALT"] = "deadbeef" * 8
            m1 = load_api_module()
            m2 = load_api_module()
            self.assertEqual(m1.hash_ip("203.0.113.55"), m2.hash_ip("203.0.113.55"))
        finally:
            if old is None:
                os.environ.pop("TWILIGHT_IP_SALT", None)
            else:
                os.environ["TWILIGHT_IP_SALT"] = old

    def test_ordered_dict_eviction_over_max_entries(self):
        self.api.MAX_IP_ENTRIES = 10
        self.api.GLOBAL_LIMIT = 100
        base = 100000.0
        for i in range(15):
            allowed, _ = self.api.check_and_record_rate(f"192.0.2.{i}", base + i)
            self.assertTrue(allowed)
        self.assertLessEqual(len(self.api._ip_last_post), 10)
        self.assertNotIn("192.0.2.0", self.api._ip_last_post)
        self.assertIn("192.0.2.14", self.api._ip_last_post)

    def test_now_playing_upstream_playing_dict_failed_and_redaction(self):
        import io
        from contextlib import redirect_stderr
        from http.server import BaseHTTPRequestHandler

        state = {"mode": "list", "seen_query": ""}

        class MockNavidrome(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                state["seen_query"] = self.path
                if state["mode"] == "error":
                    self.send_response(500)
                    self.end_headers()
                    return
                if state["mode"] == "failed":
                    body = {"subsonic-response": {"status": "failed", "error": {"code": 40}}}
                elif state["mode"] == "dict":
                    body = {
                        "subsonic-response": {
                            "status": "ok",
                            "nowPlaying": {
                                "entry": {"title": "天灰", "artist": "S.H.E", "album": "不想长大", "duration": 243}
                            },
                        }
                    }
                else:
                    body = {
                        "subsonic-response": {
                            "status": "ok",
                            "nowPlaying": {
                                "entry": [{"title": "夢灯籠", "artist": "RADWIMPS", "album": "君の名は。", "duration": 129}]
                            },
                        }
                    }
                raw = json.dumps(body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        mock = ThreadingHTTPServer(("127.0.0.1", 0), MockNavidrome)
        mt = threading.Thread(target=mock.serve_forever, daemon=True)
        mt.start()
        secret_pass = "SuperSecretUnitTestPass99"
        try:
            self.api.ND_URL = f"http://127.0.0.1:{mock.server_address[1]}"
            self.api.ND_USER = "tester"
            self.api.ND_PASS = secret_pass

            # 1) list entry
            state["mode"] = "list"
            self.api._now_cache["data"] = None
            data = self.api.fetch_now_playing()
            self.assertTrue(data["playing"])
            self.assertEqual(data["title"], "夢灯籠")
            self.assertNotIn(secret_pass, state["seen_query"])

            # 2) single dict entry
            state["mode"] = "dict"
            self.api._now_cache["data"] = None
            data = self.api.fetch_now_playing()
            self.assertTrue(data["playing"])
            self.assertEqual(data["title"], "天灰")

            # 3) subsonic status=failed
            state["mode"] = "failed"
            self.api._now_cache["data"] = None
            self.api._last_np_err_ts = 0.0
            buf = io.StringIO()
            with redirect_stderr(buf):
                data = self.api.fetch_now_playing()
            self.assertFalse(data["playing"])
            self.assertNotIn(secret_pass, buf.getvalue())
            self.assertNotIn("getNowPlaying", buf.getvalue())

            # 4) HTTP 500 error redaction
            state["mode"] = "error"
            self.api._now_cache["data"] = None
            self.api._last_np_err_ts = 0.0
            buf2 = io.StringIO()
            with redirect_stderr(buf2):
                data = self.api.fetch_now_playing()
            self.assertFalse(data["playing"])
            self.assertIn("HTTPError", buf2.getvalue())
            self.assertNotIn(secret_pass, buf2.getvalue())
            self.assertNotIn("t=", buf2.getvalue())
        finally:
            mock.shutdown()
            mock.server_close()
            mt.join(timeout=2)

    def test_hit_tracking_uv_dedup_validation_and_rate_limit(self):
        # Valid hits from IP1 twice + IP2 once
        for page, ip in (
            ("/", "198.51.100.31"),
            ("/archive/", "198.51.100.31"),
            ("/notes/%E6%B5%8B%E8%AF%95-01", "198.51.100.32"),
        ):
            code, _, data = self.req(
                "POST",
                "/api/hit",
                {"page": page},
                {"CF-Connecting-IP": ip, "Origin": "https://afterdusk.date"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(data["ok"])

        # Invalid pages rejected (/stats is not in public hit allowlist)
        for bad in ("/stats", "/admin", "/notes/../x"):
            code, _, data = self.req(
                "POST",
                "/api/hit",
                {"page": bad},
                {"CF-Connecting-IP": "198.51.100.33"},
            )
            self.assertEqual(code, 400)
            self.assertEqual(data["error"], "invalid_page")

        # Forbidden origin
        code_o, _, data_o = self.req(
            "POST",
            "/api/hit",
            {"page": "/"},
            {"CF-Connecting-IP": "198.51.100.33", "Origin": "https://evil.example"},
        )
        self.assertEqual(code_o, 403)
        self.assertEqual(data_o["error"], "forbidden_origin")

        # Check public stats reflects PV=3, UV=2
        code_s, _, stats = self.req("GET", "/api/stats")
        self.assertEqual(code_s, 200)
        self.assertTrue(stats["ok"])
        self.assertEqual(stats["main"]["total_pv"], 3)
        self.assertEqual(stats["main"]["total_uv"], 2)
        self.assertEqual(stats["main"]["today_pv"], 3)
        self.assertEqual(stats["main"]["today_uv"], 2)
        self.assertEqual(len(stats["main"]["series_7d"]), 7)

        # HEAD /api/stats
        code_h, _, data_h = self.req("HEAD", "/api/stats")
        self.assertEqual(code_h, 200)
        self.assertIsNone(data_h)

        # Hit rate limit
        self.api.HIT_LIMIT = 2
        self.api._ip_hits.clear()
        for expected in (200, 200, 429):
            c, _, _ = self.req(
                "POST",
                "/api/hit",
                {"page": "/"},
                {"CF-Connecting-IP": "198.51.100.34"},
            )
            self.assertEqual(c, expected)

    def test_public_stats_sanitizes_runtime_stats_and_detail_auth(self):
        rt_path = os.path.join(self.tmpdir.name, "runtime_stats.json")
        self.api.RUNTIME_STATS_PATH = rt_path
        sample_rt = {
            "collected_at": "2026.12.25 18:00",
            "navidrome": {
                "songs": 21,
                "albums": 18,
                "artists": 12,
                "total_plays": 42,
                "top_tracks": [
                    {"title": f"Song {i}", "artist": "Artist", "album": "Alb", "play_count": 10 - i}
                    for i in range(7)
                ],
                "recent_plays": [
                    {"title": "Song 0", "artist": "Artist", "album": "Alb", "play_count": 10, "play_date": "2026.12.25 17:55"}
                ],
                "users": [
                    {"user_name": "lin", "name": "Lin", "is_admin": True, "last_login": "2026.12.25 17:00", "last_access": "2026.12.25 17:55"}
                ],
            },
            "nginx": {
                "music_hits_7d": 15,
                "stream_hits_7d": 28,
                "music_4xx_7d": 1,
                "music_5xx_7d": 0,
                "music_series_7d": [
                    {"day": "2026-12-25", "label": "12.25", "page": 15, "login": 2, "stream": 28}
                ],
            },
            "system": {
                "uptime_sec": 7200,
                "uptime_str": "2 小时 0 分",
                "load_avg": "0.10 / 0.12 / 0.08",
                "mem_used_mb": 420,
                "mem_total_mb": 2048,
                "mem_pct": 20.5,
                "disk_used_gb": 6.4,
                "disk_total_gb": 29.0,
                "disk_pct": 22.1,
                "cpu_temp_c": 46.2,
                "services": {
                    "nginx": "active",
                    "twilight-api": "active",
                    "navidrome": "active",
                    "cloudflared": "active",
                    "twilight-backup.timer": "active",
                    "twilight-stats.timer": "active",
                },
            },
        }
        with open(rt_path, "w", encoding="utf-8") as fh:
            json.dump(sample_rt, fh)
        self.api._stats_cache["data"] = None

        # Public stats must NOT expose users or recent_plays, and truncates top_tracks to 5
        code, _, pub = self.req("GET", "/api/stats")
        self.assertEqual(code, 200)
        self.assertTrue(pub["music"]["available"])
        self.assertEqual(len(pub["music"]["top_tracks"]), 5)
        self.assertNotIn("users", pub["music"])
        self.assertNotIn("recent_plays", pub["music"])
        self.assertEqual(pub["system"]["core_services_ok"], 4)
        self.assertEqual(pub["system"]["core_services_total"], 4)

        # Detail endpoint returns 503 when ADMIN_TOKEN not configured
        self.api.ADMIN_TOKEN = ""
        code_503, _, data_503 = self.req("GET", "/api/stats/detail")
        self.assertEqual(code_503, 503)
        self.assertEqual(data_503["error"], "admin_not_configured")

        # Configure ADMIN_TOKEN and test brute-force lock + valid Bearer unlock
        self.api.ADMIN_TOKEN = "unit-test-secret-token-xyz"
        self.api._auth_fails.clear()
        for _ in range(5):
            c401, _, d401 = self.req(
                "GET",
                "/api/stats/detail",
                headers={"CF-Connecting-IP": "198.51.100.40", "Authorization": "Bearer wrong"},
            )
            self.assertEqual(c401, 401)
            self.assertEqual(d401["error"], "unauthorized")

        c429, _, d429 = self.req(
            "GET",
            "/api/stats/detail",
            headers={"CF-Connecting-IP": "198.51.100.40", "Authorization": "Bearer unit-test-secret-token-xyz"},
        )
        self.assertEqual(c429, 429)
        self.assertEqual(d429["error"], "auth_locked")

        # Add a hit and a comment, then fetch detail from an unlocked IP with valid Bearer token
        self.req("POST", "/api/hit", {"page": "/"}, {"CF-Connecting-IP": "198.51.100.41"})
        self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "访客甲", "message": "观测台测试留言"},
            {"CF-Connecting-IP": "198.51.100.41"},
        )
        c200, _, detail = self.req(
            "GET",
            "/api/stats/detail",
            headers={"CF-Connecting-IP": "198.51.100.42", "Authorization": "Bearer unit-test-secret-token-xyz"},
        )
        self.assertEqual(c200, 200)
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["top_pages"][0]["page"], "/")
        self.assertEqual(detail["recent_comments"][0]["name"], "访客甲")
        self.assertNotIn("ip_hash", detail["recent_comments"][0])
        self.assertEqual(len(detail["music_detail"]["users"]), 1)
        self.assertEqual(len(detail["music_detail"]["top_tracks"]), 7)
        self.assertEqual(detail["system_detail"]["cpu_temp_c"], 46.2)

    def test_collect_stats_script_navidrome_and_incremental_nginx_log(self):
        script_path = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "scripts", "collect-stats.py")
        )
        spec = importlib.util.spec_from_file_location("collect_stats", script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        nd_db = os.path.join(self.tmpdir.name, "navidrome.db")
        conn = sqlite3.connect(nd_db)
        conn.executescript(
            """
            CREATE TABLE media_file (id TEXT PRIMARY KEY, title TEXT, artist TEXT, album TEXT);
            CREATE TABLE album (id TEXT PRIMARY KEY);
            CREATE TABLE artist (id TEXT PRIMARY KEY);
            CREATE TABLE annotation (item_id TEXT, item_type TEXT, play_count INTEGER, play_date TEXT);
            CREATE TABLE user (user_name TEXT, name TEXT, password TEXT, is_admin INTEGER, last_login_at TEXT, last_access_at TEXT);
            INSERT INTO media_file VALUES ('m1', 'かたわれ時', 'RADWIMPS', '君の名は。');
            INSERT INTO album VALUES ('a1');
            INSERT INTO artist VALUES ('ar1');
            INSERT INTO annotation VALUES ('m1', 'media_file', 7, '2026-12-25T10:00:00Z');
            INSERT INTO user VALUES ('lin', 'Johnny Lin', 'NEVER_LEAK_THIS_HASH', 1, '2026-12-25T09:00:00Z', '2026-12-25T10:05:00Z');
            """
        )
        conn.commit()
        conn.close()

        log_path = os.path.join(self.tmpdir.name, "music_access.log")
        cursor_path = os.path.join(self.tmpdir.name, "cursor.json")
        out_path = os.path.join(self.tmpdir.name, "runtime_stats.json")
        now_cst = mod.datetime.datetime.now(tz=mod.CST_TZ)
        log_dt = now_cst.strftime("%d/%b/%Y:%H:%M:%S +0800")

        with open(log_path, "w", encoding="utf-8") as fh:
            fh.write(f'127.0.0.1 - - [{log_dt}] "GET /app/ HTTP/1.1" 200 1234 "-" "UA"\n')
            fh.write(f'127.0.0.1 - - [{log_dt}] "POST /auth/login HTTP/1.1" 200 100 "-" "UA"\n')
            fh.write(f'127.0.0.1 - - [{log_dt}] "GET /rest/stream?id=m1 HTTP/1.1" 206 9999 "-" "UA"\n')

        mod.ND_DB = nd_db
        mod.MUSIC_LOG = log_path
        mod.CURSOR_PATH = cursor_path
        mod.OUT_PATH = out_path

        nd_res = mod.collect_navidrome()
        self.assertEqual(nd_res["songs"], 1)
        self.assertEqual(nd_res["total_plays"], 7)
        self.assertEqual(nd_res["users"][0]["user_name"], "lin")
        self.assertNotIn("NEVER_LEAK_THIS_HASH", json.dumps(nd_res))

        # Run 1: reads 3 lines
        c1, ng1 = mod.collect_music_nginx()
        mod.atomic_write_json(cursor_path, c1, 0o600, "root")
        self.assertEqual(ng1["music_hits_7d"], 1)
        self.assertEqual(ng1["stream_hits_7d"], 1)

        # Run 2: append 1 stream + 1 404 line -> increments cleanly without recounting
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f'127.0.0.1 - - [{log_dt}] "GET /rest/stream?id=m1 HTTP/1.1" 200 9999 "-" "UA"\n')
            fh.write(f'127.0.0.1 - - [{log_dt}] "GET /nope HTTP/1.1" 404 123 "-" "UA"\n')
        c2, ng2 = mod.collect_music_nginx()
        self.assertEqual(ng2["music_hits_7d"], 1)
        self.assertEqual(ng2["stream_hits_7d"], 2)
        self.assertEqual(ng2["music_4xx_7d"], 1)

        # Run 3: test new twilight_cf format with CF IP & Geo headers + backups scan
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(
                f'203.0.113.88|127.0.0.1|CN|Sichuan|Chengdu [{log_dt}] "GET /app/ HTTP/1.1" 200 500 "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari/604.1"\n'
            )
        mod.atomic_write_json(cursor_path, c2, 0o600, "root")
        c3, ng3 = mod.collect_music_nginx()
        self.assertEqual(ng3["music_hits_7d"], 2)
        self.assertEqual(ng3["recent_visits"][0]["ip"], "203.0.113.88")
        self.assertEqual(ng3["recent_visits"][0]["country"], "CN")
        self.assertEqual(ng3["recent_visits"][0]["city"], "Chengdu")
        self.assertEqual(ng3["recent_visits"][0]["device"], "iOS · Safari")

    def test_owner_overview_ip_geo_and_comment_delete(self):
        self.api.ADMIN_TOKEN = "owner-unit-secret-999"
        self.api.GEO_CACHE_PATH = os.path.join(self.tmpdir.name, "geo_cache.json")
        with open(self.api.GEO_CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "198.51.100.77": {
                        "country": "中国",
                        "region": "四川省",
                        "city": "成都市",
                        "isp": "China Telecom",
                        "ts": 9999999999,
                    }
                },
                fh,
            )

        # Record a visit with CF headers and a comment
        code_hit, _, _ = self.req(
            "POST",
            "/api/hit",
            {"page": "/archive"},
            {
                "CF-Connecting-IP": "198.51.100.77",
                "CF-IPCountry": "CN",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0) Edg/130.0",
            },
        )
        self.assertEqual(code_hit, 200)

        code_c, _, data_c = self.req(
            "POST",
            "/api/comments",
            {"page": "/", "name": "访客测试", "message": "带地区测试"},
            {"CF-Connecting-IP": "198.51.100.77", "CF-IPCountry": "CN"},
        )
        self.assertEqual(code_c, 201)
        cid = data_c["item"]["id"]

        # Public comments and public stats must NEVER expose IP or geo
        _, _, pub_comments = self.req("GET", "/api/comments?page=/")
        self.assertNotIn("ip", pub_comments["items"][0])
        self.assertNotIn("geo", pub_comments["items"][0])
        _, _, pub_stats = self.req("GET", "/api/stats")
        self.assertNotIn("198.51.100.77", json.dumps(pub_stats))

        # Owner overview requires Bearer token
        c401, _, _ = self.req("GET", "/api/owner/overview")
        self.assertEqual(c401, 401)

        c200, _, ov = self.req(
            "GET",
            "/api/owner/overview",
            headers={"Authorization": "Bearer owner-unit-secret-999"},
        )
        self.assertEqual(c200, 200)
        self.assertTrue(ov["ok"])
        self.assertEqual(len(ov["main"]["series_30d"]), 30)
        self.assertEqual(ov["recent_visits"][0]["ip"], "198.51.100.77")
        self.assertIn("四川省", ov["recent_visits"][0]["geo"])
        self.assertIn("成都市", ov["recent_visits"][0]["geo"])
        self.assertEqual(ov["recent_visits"][0]["isp"], "China Telecom")
        self.assertEqual(ov["recent_visits"][0]["device"], "Windows · Edge")
        self.assertEqual(ov["comments"][0]["id"], cid)
        self.assertEqual(ov["comments"][0]["ip"], "198.51.100.77")
        self.assertGreaterEqual(len(ov["geo_summary"]), 1)

        # DELETE comment: forbidden origin -> 403, missing token -> 401, valid -> 200, repeat -> 404
        d403, _, _ = self.req(
            "DELETE",
            f"/api/owner/comments/{cid}",
            headers={"Origin": "https://evil.example", "Authorization": "Bearer owner-unit-secret-999"},
        )
        self.assertEqual(d403, 403)

        d401, _, _ = self.req("DELETE", f"/api/owner/comments/{cid}")
        self.assertEqual(d401, 401)

        d200, _, d_data = self.req(
            "DELETE",
            f"/api/owner/comments/{cid}",
            headers={"Origin": "https://afterdusk.date", "Authorization": "Bearer owner-unit-secret-999"},
        )
        self.assertEqual(d200, 200)
        self.assertEqual(d_data["deleted_id"], cid)

        d404, _, _ = self.req(
            "DELETE",
            f"/api/owner/comments/{cid}",
            headers={"Origin": "https://afterdusk.date", "Authorization": "Bearer owner-unit-secret-999"},
        )
        self.assertEqual(d404, 404)

    def test_fetch_news_parsing_dedup_sanitization_and_api_news(self):
        script_path = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "scripts", "fetch-news.py")
        )
        spec = importlib.util.spec_from_file_location("fetch_news", script_path)
        fn = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fn)

        news_db = os.path.join(self.tmpdir.name, "news.db")
        fn.NEWS_DB = news_db
        fn.init_db()

        # 1. RSS & Atom parsing
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
        <item><title>DeepSeek 发布新一代开源推理模型</title><link>https://example.com/ai-1</link>
        <description><![CDATA[<p>核心基准测试提升 18%，MIT 协议开源。</p>]]></description></item>
        <item><title>震惊！看完哭了的标题党文章</title><link>https://example.com/clickbait</link>
        <description>垃圾内容</description></item>
        </channel></rss>"""
        parsed_rss = fn.parse_rss_xml(rss_xml, "ai", "测试源")
        self.assertEqual(len(parsed_rss), 2)

        # 2. Endfield RSC HTML parsing
        ef_html = r'<script>self.__next_f.push([1,"{\"bulletins\":[{\"cid\":\"5979\",\"title\":\"「测试版本」更新维护公告\",\"displayTime\":1798000000,\"brief\":\"维护补偿说明\"}]}"])</script>'
        parsed_ef = fn.parse_endfield_html(ef_html)
        self.assertEqual(len(parsed_ef), 1)
        self.assertEqual(parsed_ef[0]["url"], "https://endfield.hypergryph.com/news/5979")

        # 3. Filter & dedup drops clickbait and near-duplicate titles
        now_ts = 1798100000.0
        parsed_rss[0]["ts"] = now_ts
        raw_items = parsed_rss + parsed_ef + [
            {"sector": "ai", "source": "测试源2", "title": "DeepSeek 发布新一代开源推理模型!", "snippet": "重复", "url": "https://example.com/ai-dup", "ts": now_ts - 60},
            {"sector": "games", "source": "绝区零", "title": "同人壁纸二创征集活动", "snippet": "二创", "url": "https://example.com/zzz-fan", "ts": now_ts},
        ]
        filtered = fn.filter_and_dedup(raw_items, set(), now_ts)
        self.assertEqual(len(filtered["ai"]), 1)
        self.assertEqual(len(filtered["games"]), 1)

        # 4. Sanitizer drops fabricated LLM URLs
        llm_mock = {
            "headline_note": "今日重点关注开源模型与终末地更新。",
            "sections": {
                "ai": [
                    {"title": "DeepSeek 新模型", "one_liner": "DeepSeek 开源新推理模型。", "details": "基准提升 18%，采用 MIT 开源协议。", "source": "测试源", "url": "https://example.com/ai-1"},
                    {"title": "编造新闻", "one_liner": "假新闻", "details": "编造链接", "source": "假源", "url": "https://evil.fake/hallucinated"},
                ],
                "games": [
                    {"title": "终末地更新", "one_liner": "终末地发布版本维护公告。", "details": "含停服维护时间与补偿说明。", "source": "明日方舟：终末地", "url": "https://endfield.hypergryph.com/news/5979"},
                ],
                "tech": [],
                "world": [],
            },
        }
        clean = fn.sanitize_digest_payload(llm_mock, filtered)
        self.assertEqual(clean["item_count"], 2)
        self.assertEqual(len(clean["sections"]["ai"]), 1)

        # 5. HTML email render & DB save
        email_html = fn.render_email_html("2026-12-27", clean, "2026.12.27 12:30")
        self.assertIn("https://afterdusk.date/news/", email_html)
        self.assertIn("DeepSeek 开源新推理模型", email_html)
        fn.save_digest("2026-12-27", "2026.12.27 12:30", "deepseek-chat", clean, {"ok": []}, 1)

        # 6. Verify /api/news auth, date validation, and data response
        self.api.ADMIN_TOKEN = "news-unit-token-777"
        self.api.NEWS_DB_PATH = news_db

        c401, _, _ = self.req("GET", "/api/news")
        self.assertEqual(c401, 401)

        c400, _, d400 = self.req(
            "GET",
            "/api/news?date=bad-date",
            headers={"Authorization": "Bearer news-unit-token-777"},
        )
        self.assertEqual(c400, 400)
        self.assertEqual(d400["error"], "invalid_date")

        c200, _, news_data = self.req(
            "GET",
            "/api/news",
            headers={"Authorization": "Bearer news-unit-token-777"},
        )
        self.assertEqual(c200, 200)
        self.assertTrue(news_data["ok"])
        self.assertEqual(news_data["dates"][0]["day"], "2026-12-27")
        self.assertEqual(news_data["digest"]["item_count"], 2)
        self.assertTrue(news_data["digest"]["mail_sent"])

        # POST /api/news/refresh origin & auth checks
        r403, _, _ = self.req(
            "POST",
            "/api/news/refresh",
            {"send_mail": False},
            {"Origin": "https://evil.example", "Authorization": "Bearer news-unit-token-777"},
        )
        self.assertEqual(r403, 403)
        r401, _, _ = self.req("POST", "/api/news/refresh", {"send_mail": False})
        self.assertEqual(r401, 401)

        # 7. Verify Cloudflare Worker relay fallback when direct fetch fails
        from http.server import BaseHTTPRequestHandler

        relay_seen = {"token": "", "url": ""}

        class MockRelay(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                relay_seen["token"] = self.headers.get("X-Relay-Token", "")
                relay_seen["url"] = self.path
                body = b"<rss><channel><item><title>BBC OK</title></item></channel></rss>"
                self.send_response(200)
                self.send_header("Content-Type", "application/xml")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        relay_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockRelay)
        rt = threading.Thread(target=relay_srv.serve_forever, daemon=True)
        rt.start()
        try:
            fn.NEWS_RELAY_URL = f"http://127.0.0.1:{relay_srv.server_address[1]}"
            fn.NEWS_RELAY_TOKEN = "relay-secret-123"
            # Port 1 on loopback fails fast -> triggers relay fallback
            txt = fn.http_get_text("http://127.0.0.1:1/unreachable", timeout=0.5)
            self.assertIn("BBC OK", txt)
            self.assertEqual(relay_seen["token"], "relay-secret-123")
            self.assertIn("http%3A%2F%2F127.0.0.1%3A1%2Funreachable", relay_seen["url"])
        finally:
            relay_srv.shutdown()
            relay_srv.server_close()
            rt.join(timeout=2)

        # 8. Verify github_pick anti-hallucination, cs408_tip, email radar highlight, bookmarks & keywords API
        gh_candidates = [
            {"name": "org/cool-tool", "stars": 2345, "language": "Rust", "description": "Fast CLI", "url": "https://github.com/org/cool-tool"}
        ]
        llm_ext = {
            "headline_note": "今日重点",
            "sections": llm_mock["sections"],
            "github_pick": {"name": "org/cool-tool", "stars": 999999, "language": "Rust", "summary": "高性能命令行工具。", "url": "https://github.com/org/cool-tool"},
            "cs408_tip": {"subject": "计算机网络", "title": "TCP 拥塞控制", "summary": "慢开始与拥塞避免协同控制 cwnd。", "key_point": "超时重传时 ssthresh=cwnd/2 且 cwnd=1。"},
        }
        clean_ext = fn.sanitize_digest_payload(llm_ext, filtered, github_repos=gh_candidates)
        self.assertEqual(clean_ext["extras"]["github_pick"]["stars"], 2345)
        self.assertEqual(clean_ext["extras"]["cs408_tip"]["subject"], "计算机网络")
        mail_ext = fn.render_email_html("2026-12-27", clean_ext, "2026.12.27 12:30", radar_keywords=["终末地", "开源"])
        self.assertIn("★ 雷达：", mail_ext)
        self.assertIn("org/cool-tool", mail_ext)
        self.assertIn("TCP 拥塞控制", mail_ext)
        fn.save_digest("2026-12-27", "2026.12.27 12:30", "deepseek-chat", clean_ext, {"ok": []}, 1)

        hdr_ok = {"Authorization": "Bearer news-unit-token-777", "Origin": "https://afterdusk.date"}
        b_add, _, b_data = self.req(
            "POST",
            "/api/news/bookmarks",
            {
                "url": "https://github.com/org/cool-tool",
                "title": "org/cool-tool",
                "one_liner": "超快 Rust 工具",
                "details": "周末研究源码",
                "source": "GitHub",
                "sector": "tech",
                "day": "2026-12-27",
            },
            hdr_ok,
        )
        self.assertEqual(b_add, 200)
        b_hash = b_data["url_hash"]

        kw_code, _, kw_data = self.req(
            "POST",
            "/api/news/keywords",
            {"keywords": ["终末地", "兑换码", "Linux", "终末地"]},
            hdr_ok,
        )
        self.assertEqual(kw_code, 200)
        self.assertEqual(kw_data["radar_keywords"], ["终末地", "兑换码", "Linux"])

        _, _, full_news = self.req("GET", "/api/news", headers={"Authorization": "Bearer news-unit-token-777"})
        self.assertEqual(len(full_news["bookmarks"]), 1)
        self.assertEqual(full_news["radar_keywords"], ["终末地", "兑换码", "Linux"])
        self.assertEqual(full_news["digest"]["extras"]["github_pick"]["name"], "org/cool-tool")
        self.assertEqual(full_news["digest"]["extras"]["cs408_tip"]["title"], "TCP 拥塞控制")

        b_del, _, _ = self.req("DELETE", f"/api/news/bookmarks/{b_hash}", headers=hdr_ok)
        self.assertEqual(b_del, 200)
        b_del2, _, _ = self.req("DELETE", f"/api/news/bookmarks/{b_hash}", headers=hdr_ok)
        self.assertEqual(b_del2, 404)


if __name__ == "__main__":
    unittest.main()
