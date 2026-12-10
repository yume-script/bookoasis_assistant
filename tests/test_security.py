# -*- coding: utf-8 -*-
"""비밀 가리기(봇 토큰·웹훅), 로그인 제한(믿는 프록시·비밀번호 확인·표 크기), 사용자 파일 동시 수정, 요청 시간 제한,
작품 목록 안전 저장(.bak), 깨우기 토큰은 머리글로만, 도커 설정"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="gdw-sec-")
os.environ.setdefault("GDW_ENV_FILE", os.path.join(TMP, ".env"))
os.environ.setdefault("DATA_DIR", os.path.join(TMP, "data"))


def _own_data_dir(case):
    """다른 테스트의 사용자와 섞이지 않게 이 테스트만의 DATA_DIR"""
    d = tempfile.mkdtemp(prefix="gdw-sec-data-")
    old = os.environ.get("DATA_DIR")
    os.environ["DATA_DIR"] = d
    case.addCleanup(lambda: os.environ.__setitem__("DATA_DIR", old) if old is not None else os.environ.pop("DATA_DIR", None))
    return d


class RedactTest(unittest.TestCase):
    def test_tokens_hidden(self):
        from wtm.redact import redact
        self.assertEqual(redact("url: /bot123456:AAH-x_y/sendMessage (x)"), "url: /bot***/sendMessage (x)")
        self.assertEqual(redact("https://discord.com/api/webhooks/123/abc-DEF_g"), "https://discord.com/api/webhooks/123/***")
        self.assertEqual(redact("https://hooks.slack.com/services/T0/B0/XYZ"), "https://hooks.slack.com/services/***")
        self.assertEqual(redact("bad SECRET-VALUE here", "SECRET-VALUE"), "bad *** here")
        self.assertEqual(redact("abc", "ab"), "abc")   # 너무 짧은 값은 가리지 않음

    def test_connection_error_text_has_no_token(self):
        """requests가 연결 오류 문장에 넣는 주소(봇 토큰 포함)가 텔레그램 올리기 오류·알림 결과에 남지 않는다"""
        from wtm import discord_notify
        token = "123456:SECRET_TOKEN_abc"
        cfg = {"NOTIFY_TELEGRAM_BOT_TOKEN": token, "NOTIFY_TELEGRAM_CHAT_ID": "1"}
        old = discord_notify.requests.post

        def boom(url, *a, **k):
            raise discord_notify.requests.ConnectionError(f"Max retries exceeded with url: /{url.split('//', 1)[1].split('/', 1)[1]}")
        discord_notify.requests.post = boom
        try:
            ok, msg = discord_notify._send_telegram(cfg, "t", "d")
            ok2, msg2 = discord_notify._send_webhook("https://discord.com/api/webhooks/1/WEBHOOKSECRET", {})
        finally:
            discord_notify.requests.post = old
        self.assertNotIn("SECRET_TOKEN", msg)
        self.assertNotIn("WEBHOOKSECRET", msg2)
        src = open(os.path.join(ROOT, "wtm", "telegram_upload.py"), encoding="utf-8").read()
        self.assertIn('"연결 오류: %s" % redact(e, s["token"])', src)


class AuthTest(unittest.TestCase):
    def setUp(self):
        _own_data_dir(self)

    def test_concurrent_create_keeps_everyone(self):
        from gdw import auth
        names = [f"user{i}" for i in range(8)]
        ts = [threading.Thread(target=auth.create_user, args=(n, "secret-pass")) for n in names]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertTrue(set(names) <= {u["username"] for u in auth.load_users()})
        with self.assertRaises(auth.AuthError):
            auth.create_user("another", "secret-pass", first=True)
        # 권한 바꾸기·지우기도 그대로
        self.assertEqual(auth.set_role("user1", "viewer", adult=True, acting="user0")["role"], "viewer")
        auth.delete_user("user2", acting="user0")
        self.assertNotIn("user2", {u["username"] for u in auth.load_users()})
        with self.assertRaises(auth.AuthError):
            auth.set_password("nobody", "secret-pass")

    def test_fail_table_is_bounded(self):
        from gdw import auth
        old = auth.FAIL_KEYS_MAX
        auth.FAIL_KEYS_MAX = 50
        try:
            for i in range(200):
                auth.record_failure(f"10.0.{i // 250}.{i % 250}")
            self.assertLessEqual(len(auth._fails), 51)
            for _ in range(30):
                auth.record_failure("1.2.3.4")
            self.assertEqual(len(auth._fails["1.2.3.4"]), auth.FAIL_LIMIT)
            self.assertTrue(auth.throttled("1.2.3.4"))
        finally:
            auth.FAIL_KEYS_MAX = old
            auth._fails.clear()

    def test_client_ip(self):
        from gdw import web
        nets = web._ip_list("127.0.0.1, 10.0.0.0/8")
        self.assertEqual(web.client_ip("203.0.113.9", "1.1.1.1", nets), "203.0.113.9")   # 믿지 않는 곳의 XFF는 무시
        self.assertEqual(web.client_ip("127.0.0.1", "1.1.1.1, 198.51.100.7, 10.1.2.3", nets), "198.51.100.7")
        self.assertEqual(web.client_ip("127.0.0.1", "", nets), "127.0.0.1")
        self.assertEqual(web.client_ip("127.0.0.1", "garbage", nets), "127.0.0.1")
        self.assertEqual(web.client_ip("::ffff:127.0.0.1", "198.51.100.8", nets), "198.51.100.8")
        self.assertEqual(web.Handler.timeout, 30)


class WebTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gdw import web
        cls.server = web.make_server(None, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def req(self, method, path, body=None, cookie="", headers=None):
        c = HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        if cookie:
            h["Cookie"] = cookie
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, data, h)
        r = c.getresponse()
        raw = r.read()
        try:
            out = json.loads(raw) if raw else None
        except ValueError:
            out = raw
        return r.status, out, r

    def test_password_throttle_and_proxy_ip(self):
        from gdw import auth
        _own_data_dir(self)
        auth.create_user("pwuser", "secret-pass")
        st, d, r = self.req("POST", "/api/auth/login", {"username": "pwuser", "password": "secret-pass"})
        self.assertEqual(st, 200, d)
        cookie = r.getheader("Set-Cookie").split(";")[0]
        old_sleep = time.sleep
        time.sleep = lambda s: None
        try:
            for _ in range(auth.FAIL_LIMIT):
                self.assertEqual(self.req("POST", "/api/auth/password", {"current": "wrong", "new": "another-pass"}, cookie=cookie)[0], 400)
            self.assertEqual(self.req("POST", "/api/auth/password", {"current": "secret-pass", "new": "another-pass"}, cookie=cookie)[0], 429)
            # 127.0.0.1(기본 믿는 프록시) 뒤의 손님마다 따로 제한
            for _ in range(auth.FAIL_LIMIT):
                self.req("POST", "/api/auth/login", {"username": "pwuser", "password": "x"}, headers={"X-Forwarded-For": "198.51.100.1"})
            self.assertEqual(self.req("POST", "/api/auth/login", {"username": "pwuser", "password": "secret-pass"},
                                      headers={"X-Forwarded-For": "198.51.100.1"})[0], 429)
            self.assertEqual(self.req("POST", "/api/auth/login", {"username": "pwuser", "password": "secret-pass"},
                                      headers={"X-Forwarded-For": "198.51.100.2"})[0], 200)
        finally:
            time.sleep = old_sleep
            auth._fails.clear()

    def test_wake_token_header_only(self):
        os.environ["GDW_WAKE_TOKEN"] = "wake-secret-123"
        try:
            st, d, _ = self.req("GET", "/api/gdw/wake?token=wake-secret-123")
            self.assertEqual(st, 401)
            self.assertIn("머리글", d["error"])
            st, _, _ = self.req("GET", "/api/gdw/wake", headers={"Authorization": "Bearer nope"})
            self.assertEqual(st, 401)
            st, _, _ = self.req("GET", "/api/gdw/wake", headers={"Authorization": "Bearer wake-secret-123"})
            self.assertNotEqual(st, 401)   # (드라이브 감시가 꺼져 있으면 404)
        finally:
            del os.environ["GDW_WAKE_TOKEN"]


class StateStoreTest(unittest.TestCase):
    def test_write_keeps_backup_and_reads_it(self):
        from wtm import state_store as ss
        path = os.path.join(tempfile.mkdtemp(prefix="wtm-ss-"), "titles.json")
        ss.write_json(path, {"a": 1})
        ss.write_json(path, {"a": 2})
        self.assertEqual(ss.read_json(path, {}), {"a": 2})
        with open(path + ".bak", encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"a": 1})
        with open(path, "w", encoding="utf-8") as f:   # 반쯤 쓰인 파일
            f.write('{"a": ')
        self.assertEqual(ss.read_json(path, {}), {"a": 1})
        os.remove(path)   # 다른 프로세스가 바꿔 끼우는 순간 (본 파일이 잠깐 없음)
        self.assertEqual(ss.read_json(path, {}), {"a": 1})
        self.assertEqual(ss.read_json(path + ".none", {"x": 0}), {"x": 0})
        self.assertFalse([n for n in os.listdir(os.path.dirname(path)) if n.startswith(".tmp_")])


class SafeNameTest(unittest.TestCase):
    def test_dots(self):
        from wtm import downloader
        self.assertEqual(downloader.safe_name(".."), "__")
        self.assertEqual(downloader.safe_name("."), "_")
        self.assertEqual(downloader.safe_name("그 후..."), "그 후...")   # 끝에 점이 붙은 제목은 그대로 (예전 폴더 이름 유지)
        self.assertEqual(downloader.safe_name("a/b"), "a_b")


class DockerTest(unittest.TestCase):
    def _read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def test_rclone_pinned_and_non_root(self):
        d = self._read("Dockerfile")
        self.assertNotRegex(d, r"\|\s*(ba)?sh\b")
        self.assertRegex(d, r"ARG RCLONE_IMAGE=rclone/rclone:\d+\.\d+\.\d+@sha256:[0-9a-f]{64}\n")
        self.assertIn('ENTRYPOINT ["/app/deploy/docker-entrypoint.sh"]', d)
        self.assertIn("PUID=1000 PGID=1000", d)
        e = self._read("deploy/docker-entrypoint.sh")
        self.assertIn("--no-new-privs", e)
        subprocess.run(["sh", "-n", os.path.join(ROOT, "deploy", "docker-entrypoint.sh")], check=True)
        ignore = [ln.strip() for ln in self._read(".dockerignore").splitlines()]
        for name in (".env", "data/", ".git/"):
            self.assertIn(name, ignore)
        self.assertFalse(re.search(r"^\s*user:", self._read("docker-compose.example.yml"), re.M))


if __name__ == "__main__":
    unittest.main()
