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


if __name__ == "__main__":
    unittest.main()
