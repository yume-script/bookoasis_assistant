# -*- coding: utf-8 -*-
"""브런치 EPUB 받기 (brunch) - python3 -m unittest discover -s tests

브런치에는 붙지 않는다 (예시 HTML로 목차·본문 읽기, EPUB 만들기, 받기 흐름을 확인).
"""
import importlib.util
import os
import time
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from xml.dom import minidom

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="brunch-test-")
os.environ.setdefault("GDW_ENV_FILE", os.path.join(TMP, ".env"))
os.environ.setdefault("DATA_DIR", os.path.join(TMP, "data"))

HAVE_REQUESTS = importlib.util.find_spec("requests") is not None

BOOK_PAGE = """<html><head>
<meta property="og:title" content="[연재 브런치북] 예시 &amp; 책">
<meta property="og:description" content="예시 소개입니다.">
<meta property="og:image" content="http://t1.kakaocdn.net/brunch/service/user/abc/image/cover">
</head><body><strong class="bb-book-title">예시 &amp; 책</strong><strong class="bb-tit-bloger">예시 작가</strong>
<span data-testid="article-total-count">3<!-- -->화</span>
<div class="post_article"><a class="cont_post" href="/@@abc/10" aria-disabled="false" data-testid="brunchbook-article-10">
<em class="num_txt" aria-label="1화">01<!-- --> </em><strong class="tit_post">첫 글</strong></a></div>
<div class="post_article"><a class="cont_post" href="/@@abc/12" aria-disabled="false" data-testid="brunchbook-article-12">
<em class="num_txt" aria-label="2화">02<!-- --> </em><strong class="tit_post">둘째 <b>글</b></strong></a></div>
<div class="post_article"><a class="cont_post" href="/@@abc/0" aria-disabled="true">
<em class="num_txt" aria-label="3화">03</em><strong class="tit_post">곧 발행</strong></a></div>
</body></html>"""

ARTICLE_PAGE = """<html><body>
<script type="application/json" id="ARTICLE_DATA">{"title": "첫 글", "subTitle": "부제", "authorName": "예시 작가", "publishTime": 1793750400000,
 "articleImageUrl": "http://t1.kakaocdn.net/x.jpg", "isMembershipContent": %s}</script>
<a class="link_magazinetit #brunchbook_title" href="/brunchbook/example1">예시 책</a>
<div id="ArticleView" class="text_align_left">
<p class="item_type_text">첫 줄 &amp; &lt;괄호&gt;<br>둘째 줄</p>
<script>alert(1)</script><input type="hidden" value="x"><p>input 뒤도 남아야 함</p>
<div class="item_type_img"><img src="http://t1.kakaocdn.net/a.jpg" alt="그림"></div>
<img src="https://evil.example.com/b.png"><p><strike>지운 글</strike> <a href="/@abc/3">링크</a> <a href="javascript:x()">나쁜 링크</a></p>
</div><div class="info_keyword">키워드</div></body></html>"""


class ParseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from brunch import fetch
        cls.f = fetch

    def test_parse_input(self):
        f = self.f
        self.assertEqual(f.parse_input("https://brunch.co.kr/brunchbook/abc_1"), ("book", "abc_1"))
        self.assertEqual(f.parse_input("brunch.co.kr/@@4r3L/12?x=1"), ("article", ("4r3L", 12)))
        self.assertEqual(f.parse_input("http://m.brunch.co.kr/@napurta/7"), ("article", ("@napurta", 7)))
        for bad in ("", "https://example.com/brunchbook/a", "https://brunch.co.kr/@@a/b", "https://brunch.co.kr/"):
            with self.assertRaises(ValueError):
                f.parse_input(bad)
        self.assertEqual(f.article_url("@napurta", 7), f.WEB_URL + "/@napurta/7")
        with self.assertRaises(ValueError):
            f.article_url("../x", 1)
        with self.assertRaises(ValueError):
            f.book_url("a/b")

    def test_parse_book(self):
        b = self.f.parse_book(BOOK_PAGE, "example1")
        self.assertEqual(b["title"], "예시 & 책")
        self.assertEqual(b["author"], "예시 작가")
        self.assertEqual(b["status"], "ONGOING")
        self.assertTrue(b["cover"].startswith("https://"))
        self.assertEqual([(e["num"], e["title"], e["article_no"]) for e in b["episodes"]], [("01", "첫 글", 10), ("02", "둘째 글", 12)])
        self.assertEqual(b["planned"], 1)
        self.assertEqual(b["total"], 3)
        done = self.f.parse_book(BOOK_PAGE.replace("[연재 브런치북]", "[브런치북]"), "example1")
        self.assertEqual(done["status"], "COMPLETE")

    def test_article_and_sanitize(self):
        a = self.f.parse_article(ARTICLE_PAGE % "false", "https://brunch.co.kr/@@abc/10")
        self.assertEqual(a["book_address"], "example1")
        self.assertFalse(a["restricted"])
        self.assertTrue(self.f.parse_article(ARTICLE_PAGE % "true", "u")["restricted"])
        asked = []

        def on_img(src):
            asked.append(src)
            return "images/img0001.jpg" if self.f.image_allowed(src) else None
        body = self.f.sanitize(a["html"], on_img)
        self.assertNotIn("alert", body)
        self.assertIn("input 뒤도 남아야 함", body)          # 닫는 태그 없는 <input> 뒤가 사라지지 않음
        self.assertIn("<br/>", body)
        self.assertIn("&amp; &lt;괄호&gt;", body)
        self.assertIn('<img src="images/img0001.jpg" alt="그림"/>', body)
        self.assertNotIn("evil.example.com", body)            # 허용하지 않은 곳의 그림은 뺀다
        self.assertIn("<s>지운 글</s>", body)
        self.assertIn('href="https://brunch.co.kr/@abc/3"', body)
        self.assertNotIn("javascript", body)
        self.assertEqual(asked, ["https://t1.kakaocdn.net/a.jpg", "https://evil.example.com/b.png"])
        minidom.parseString("<div>%s</div>" % body)           # XHTML로 읽힘

    def test_image_allowed(self):
        ok = self.f.image_allowed
        self.assertTrue(ok("https://img1.kakaocdn.net/thumb/x.jpg"))
        self.assertTrue(ok("https://t1.daumcdn.net/brunch/x"))
        self.assertFalse(ok("http://t1.kakaocdn.net/x"))
        self.assertFalse(ok("https://kakaocdn.net.evil.com/x"))
        self.assertFalse(ok("https://127.0.0.1/x"))


class EpubTest(unittest.TestCase):
    def test_build(self):
        from brunch import epub
        path = os.path.join(TMP, "book.epub")
        chapters = [{"num": "01", "title": "첫 글 & 시작", "subtitle": "부제", "body": '<p>본문</p><img src="images/img0001.png" alt=""/>',
                     "url": "https://brunch.co.kr/@@abc/10", "restricted": False},
                    {"num": "02", "title": "둘째", "subtitle": "", "body": "<p>유료 앞부분</p>", "url": "https://brunch.co.kr/@@abc/12", "restricted": True}]
        epub.build(path, {"title": "예시 & 책", "author": "작가", "description": "소개", "url": "https://brunch.co.kr/brunchbook/x"},
                   chapters, {"img0001.png": (b"\x89PNG....", "image/png")}, cover=(b"jpg", "image/jpeg"), identifier="brunch:book:x")
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            self.assertEqual(names[0], "mimetype")
            self.assertEqual(z.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
            for n in names:
                if n.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                    minidom.parseString(z.read(n))
            opf = z.read("OEBPS/content.opf").decode()
            nav = z.read("OEBPS/nav.xhtml").decode()
            self.assertIn("text/images/cover.jpg", opf)
            self.assertIn('properties="cover-image"', opf)
            self.assertIn("<dc:title>예시 &amp; 책</dc:title>", opf)
            self.assertIn("01. 첫 글 &amp; 시작", nav)
            self.assertIn("멤버십 글", z.read("OEBPS/text/ch002.xhtml").decode())
            self.assertIn("OEBPS/text/images/img0001.png", names)
        self.assertFalse(os.path.exists(path + ".tmp"))
        with self.assertRaises(ValueError):
            epub.build(path, {"title": "x"}, [], {})


@unittest.skipUnless(HAVE_REQUESTS, "requests 없음")
class ServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from brunch import fetch, service
        cls.f, cls.s = fetch, service

    def test_settings_and_names(self):
        s = self.s
        with self.assertRaises(ValueError):
            s.clean_settings({"save_dir": "relative/dir"})
        self.assertEqual(s.clean_settings({"save_dir": "/a/b/../c", "by_author": False}), {"save_dir": "/a/c", "by_author": False, "auto_check": True, "check_minutes": 360, "kavita_yaml": True, "auto_days": []})
        self.assertEqual(s.safe_name('a/b:c*?"d.'), "a b c d")
        self.assertEqual(s.safe_name("..."), "브런치")
        p = s.target_path({"save_dir": "/books", "by_author": True}, "작가/이름", "책 제목")
        self.assertEqual(p, "/books/작가 이름/책 제목/책 제목.epub")          # 책마다 폴더 하나 (kavita.yaml)
        self.assertEqual(s.target_path({"save_dir": "/books", "by_author": False}, "작가", "책"), "/books/책/책.epub")

    def test_run_book(self):
        """받기 흐름 (브런치 대신 예시 페이지를 돌려주는 가짜 Client)"""
        f, s = self.f, self.s

        class FakeClient:
            def book(self, address):
                return f.parse_book(BOOK_PAGE, address)

            def article(self, uid, no):
                if no == 12:
                    raise f.BrunchError("삭제된 글")
                return f.parse_article(ARTICLE_PAGE % "false", f.article_url(uid, no))

            def get_image(self, url):
                return (b"img", "image/jpeg") if f.image_allowed(url) else None

        save = os.path.join(TMP, "books")
        s._write_json(s._settings_path(), {"save_dir": save, "by_author": True})
        s._STATE["client"] = FakeClient()
        try:
            job = {"id": "t1", "key": "book:example1", "kind": "book", "target": "example1", "title": "", "state": "running",
                   "done": 0, "total": 0, "error": "", "note": ""}
            s._run(job)
            out = os.path.join(save, "예시 작가", "예시 & 책", "예시 & 책.epub")
            self.assertTrue(os.path.isfile(out))
            # 책 폴더의 kavita.yaml (웹툰 다운로더와 같은 형식)
            yml = open(os.path.join(save, "예시 작가", "예시 & 책", "kavita.yaml"), encoding="utf-8").read()
            for want in ('code: "BRBexample1"', 'Name: "예시 & 책"', 'Person Writers: "예시 작가"', 'Person Publisher: "브런치"',
                         'Summary: "예시 소개입니다."', 'Publication Status: "0"', 'Web Links: "https://brunch.co.kr/brunchbook/example1"',
                         '"예시 & 책.epub":', "page: 1"):
                self.assertIn(want, yml)
            self.assertNotIn('cover: "FIRST"', yml)      # 표지가 들어감
            self.assertTrue(s.load_history()[0]["yaml"])
            mtime = os.path.getmtime(os.path.join(save, "예시 작가", "예시 & 책", "kavita.yaml"))
            h = s.load_history()[0]
            self.assertEqual((h["chapters"], h["images"], h["key"]), (1, 1, "book:example1"))
            self.assertEqual(len(h["skipped"]), 1)          # 삭제된 글은 빠지고 나머지로 만든다
            # 회차 발행일은 받은 날이 아니라 브런치에 발행된 날 (글의 publishTime)
            from datetime import datetime as _dt
            day = _dt.fromtimestamp(1793750400).strftime("%Y-%m-%d")
            self.assertEqual((h["first_published"], h["last_published"]), (day, day))
            self.assertEqual(set(h["episode_dates"].values()), {day})
            with zipfile.ZipFile(out) as z:
                opf = z.read("OEBPS/content.opf").decode("utf-8") if "OEBPS/content.opf" in z.namelist() else \
                    next(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".opf"))
                ch = next(z.read(n).decode("utf-8") for n in z.namelist() if n.endswith("ch001.xhtml"))
            self.assertIn("<dc:date>%s</dc:date>" % day, opf)
            self.assertIn("%s 발행" % day.replace("-", "."), ch)
            self.assertEqual(s._public_history()[0]["first_published"], day)
            # 연재 목록 카드: 받아 둔 EPUB이 어디까지인지 (회차 수 · 마지막 회차 발행일)
            it = s.epub_state([{"book_title": h["title"], "user_id": "nobody", "article_no": 999999}])[0]
            self.assertEqual((it["epub"], it["epub_chapters"], it["epub_last_pub"]), ("old", h["chapters"], day))
            self.assertEqual(s.epub_state([{"book_title": "받지 않은 책", "user_id": "x", "article_no": 1}])[0]["epub"], "")
            self.assertIn(f'Year: "{day[:4]}"', yml)
            self.assertEqual(job["done"], 2)
            # 같은 책을 다시 받으면 받은 목록에 한 줄만 남는다
            s._run(dict(job, id="t2"))
            self.assertEqual(len([x for x in s.load_history() if x["key"] == "book:example1"]), 1)
            self.assertEqual(os.path.getmtime(os.path.join(save, "예시 작가", "예시 & 책", "kavita.yaml")), mtime)   # 같으면 다시 안 씀
            got = s.api_get("/api/brunch/file", {"id": s.load_history()[0]["id"]})
            self.assertEqual(got[1], "application/epub+zip")
            with self.assertRaises(s.ApiError):
                s.api_get("/api/brunch/file", {"id": "nope"})
            with self.assertRaises(s.ApiError):
                s.api_post("/api/brunch/settings", {"save_dir": "rel"})
        finally:
            s._STATE["client"] = None


@unittest.skipUnless(HAVE_REQUESTS, "requests 없음")
class SearchTest(unittest.TestCase):
    def test_search_all_days(self):
        """제목으로 찾기: 모든 요일·완결 목록을 넘겨 모은 뒤 책 제목·회차 제목·작가로 (같은 책은 하나로, 요일 표시)"""
        from brunch import service as s

        def it(book, title, author, no, t):
            return {"book_title": book, "title": title, "author": author, "url": f"https://brunch.co.kr/@@a/{no}",
                    "user_id": "a", "article_no": no, "publish_time": t}
        pages = {("MONDAY", None): {"items": [it("말들에서 되올리는 것들", "1화", "갑", 1, 10)], "more": True,
                                    "next_url": "n2"},
                 ("MONDAY", "n2"): {"items": [it("기억의 편집", "역사는 진보", "을", 2, 5)], "more": False, "next_url": ""},
                 ("THURSDAY", None): {"items": [it("말들에서 되올리는 것들", "2화", "갑", 3, 20)], "more": False, "next_url": ""},
                 ("COMPLETE", None): {"items": [it("신학의 기초", "본회퍼", "KEN", 4, 1)], "more": False, "next_url": ""}}

        class FakeClient:
            def list(self, day, sort="", next_url=None):
                return pages.get((day, next_url), {"items": [], "more": False, "next_url": ""})
        orig = s._client
        s._client = lambda: FakeClient()
        s._SEARCH.update(items=[], at=0.0, building=False, pages=0, error="")
        try:
            first = s.search("말들")
            for _ in range(100):
                if not s._SEARCH["building"]:
                    break
                time.sleep(0.01)
            res = s.search("말 들")       # 띄어쓰기 상관없이
            self.assertEqual(res["total"], 3)
            self.assertEqual(len(res["items"]), 1)
            hit = res["items"][0]
            self.assertEqual((hit["title"], hit["days"]), ("2화", ["월", "목"]))   # 가장 최근 회차, 연재 요일 둘
            self.assertEqual([x["book_title"] for x in s.search("ken")["items"]], ["신학의 기초"])   # 작가로도
            self.assertEqual(s.search("진보")["items"][0]["book_title"], "기억의 편집")               # 회차 제목으로도
            self.assertEqual(s.search("")["items"], [])
            self.assertIn("building", first)
        finally:
            s._client = orig


class BulkDayTest(unittest.TestCase):
    def test_bulk_by_weekday(self):
        """[수요일 연재 모두 EPUB으로]: 그 요일 목록만 넘기며, 받지 않은 책·새 회차가 빠진 책만 대기열에"""
        from brunch import service as s

        def it(book, no):
            return {"book_title": book, "title": "%d화" % no, "author": "갑", "url": "https://brunch.co.kr/@@a/%d" % no,
                    "user_id": "a", "article_no": no, "publish_time": 1}
        asked, queued = [], []

        class FakeClient:
            def list(self, day, sort="", next_url=None):
                asked.append(day)
                return {"items": [it("책A", 1), it("책B", 2), it("책A", 3)], "more": False, "next_url": ""}
        orig = (s._client, s.enqueue, s.epub_state)
        s._client = lambda: FakeClient()
        s.enqueue = lambda kind, target, title, **kw: queued.append((kind, target, title))
        s.epub_state = lambda items: [dict(x, epub="done" if x["book_title"] == "책B" else "old") for x in items]
        try:
            with self.assertRaises(s.ApiError):
                s.bulk_complete("FUNDAY")
            s._BULK.clear()
            st = s.bulk_complete("WEDNESDAY")
            for _ in range(200):
                if not s._BULK.get("running"):
                    break
                time.sleep(0.01)
            self.assertEqual(asked, ["WEDNESDAY"])
            self.assertEqual(queued, [("bookof", ("a", 1), "책A")])        # 책B는 최신까지 받음, 책A는 한 번만
            self.assertEqual((s._BULK["label"], s._BULK["seen"], s._BULK["skipped"]), ("수요일", 2, 1))
            self.assertTrue(st)
            self.assertIn("WEDNESDAY", s.load_settings()["auto_days"])   # 그 요일 새 책도 자동으로
        finally:
            s._client, s.enqueue, s.epub_state = orig
            s.set_auto_day("WEDNESDAY", False)

    def test_auto_day_picks_up_new_books(self):
        """요일 연재 자동 받기: 켠 요일의 오늘 목록에서 아직 받지 않은 책(새로 시작한 연재)과 받은 책의 새 회차(old)를 대기열에.
        같은 글은 몇 시간 안에 또 넣지 않는다. 어제 요일은 자정이 지난 뒤 한 번만"""
        from brunch import service as s
        from datetime import datetime as real_dt

        def it(book, no):
            return {"book_title": book, "title": "%d화" % no, "author": "갑", "url": "https://brunch.co.kr/@@a/%d" % no,
                    "user_id": "a", "article_no": no, "publish_time": 1}
        asked, queued = [], []

        class FakeClient:
            def list(self, day, sort="", next_url=None):
                asked.append(day)
                k = 10 * len(day)   # 요일마다 다른 글
                return {"items": [it("새 연재", k + 1), it("받은 책", k + 2), it("받는 중", k + 3)], "more": False, "next_url": ""}

        class FakeDT(real_dt):   # 2026-12-03 목요일 오후
            @classmethod
            def now(cls, tz=None):
                return real_dt(2026, 12, 3, 15, 0)
        state = {"새 연재": "", "받은 책": "old", "받는 중": "queued"}
        orig = (s.enqueue, s.epub_state, s.datetime)
        s.enqueue = lambda kind, target, title, **kw: queued.append((kind, target, title, kw.get("auto")))
        s.epub_state = lambda items: [dict(x, epub=state[x["book_title"]]) for x in items]
        s.datetime = FakeDT
        saved = s._read_json(s._settings_path(), {})
        s._AUTO_SEEN.clear()
        try:
            self.assertEqual(s._check_days(FakeClient()), (0, {}))      # 켠 요일이 없으면 아무것도
            s._write_json(s._settings_path(), dict(saved, auto_days=["THURSDAY", "WEDNESDAY", "MONDAY"]))
            n, days = s._check_days(FakeClient())
            self.assertEqual(asked, ["THURSDAY", "WEDNESDAY"])          # 오늘 + 자정 뒤 어제 한 번 (월요일은 아님)
            self.assertEqual(n, 4)
            self.assertEqual(queued[:2], [("bookof", ("a", 81), "새 연재", True), ("bookof", ("a", 82), "받은 책", True)])
            s._write_json(s._check_path(), {"days": days})
            del asked[:]
            s._check_days(FakeClient())
            self.assertEqual(asked, ["THURSDAY"])                       # 어제는 이미 훑음
            self.assertEqual(len(queued), 4)                            # 방금 넣은 글은 또 넣지 않음
            s._AUTO_SEEN.update({k: 0 for k in s._AUTO_SEEN})           # 몇 시간이 지나면 다시
            self.assertEqual(s._check_days(FakeClient())[0], 2)
        finally:
            s._AUTO_SEEN.clear()
            s.enqueue, s.epub_state, s.datetime = orig
            s._write_json(s._settings_path(), saved)
            s._write_json(s._check_path(), {})

    def test_settings_keep_auto_days(self):
        from brunch import service as s
        saved = s._read_json(s._settings_path(), {})
        try:
            s._write_json(s._settings_path(), s.clean_settings({"auto_days": ["thursday", "FUNDAY", "MONDAY"]}))
            self.assertEqual(s.load_settings()["auto_days"], ["MONDAY", "THURSDAY"])
            s._write_json(s._settings_path(), s.clean_settings({"by_author": True}))   # 칸을 안 보내면 그대로
            self.assertEqual(s.load_settings()["auto_days"], ["MONDAY", "THURSDAY"])
        finally:
            s._write_json(s._settings_path(), saved)


class AutoCheckTest(unittest.TestCase):
    """새 글 자동 받기: 받은 브런치북에 새 회차가 오르면 다시 받기 대기열에"""

    @classmethod
    def setUpClass(cls):
        from brunch import fetch, service
        cls.f, cls.s = fetch, service

    def setUp(self):
        s = self.s
        with s._LOCK:
            s._JOBS.clear()
        s._write_json(s._history_path(), [])
        s._write_json(s._settings_path(), {"save_dir": os.path.join(TMP, "books2")})
        self.page = BOOK_PAGE
        f, test = self.f, self

        class FakeClient:
            def book(self, address):
                return f.parse_book(test.page, address)

            def article(self, uid, no):
                return f.parse_article(ARTICLE_PAGE % "false", f.article_url(uid, no))

            def get_image(self, url):
                return None
        s._STATE["client"] = FakeClient()
        s._STATE["thread"] = threading.Thread()   # 대기열 스레드를 띄우지 않게 (직접 _run) - 돌고 있는 것처럼 보이게
        s._STATE["thread"].is_alive = lambda: True

    def tearDown(self):
        self.s._STATE["client"] = None
        self.s._STATE["thread"] = None

    def _download(self):
        job = {"id": "a1", "key": "book:example1", "kind": "book", "target": "example1", "title": "", "state": "running",
               "done": 0, "total": 0, "error": "", "note": "", "auto": False}
        self.s._run(job)
        return self.s.load_history()[0]

    def test_history_epub_state(self):
        """받은 목록의 EPUB 상태: 최신 / 새 회차 미반영(발행 수 > 담은 수) / 만드는 중 / 파일 없음"""
        s = self.s
        h = self._download()
        st = lambda: next(x for x in s._public_history() if x["id"] == s.load_history()[0]["id"])  # noqa: E731
        self.assertEqual((st()["epub_state"], st()["published"], st()["new_count"]), ("latest", 2, 0))
        self.page = BOOK_PAGE.replace('href="/@@abc/0" aria-disabled="true"', 'href="/@@abc/15" aria-disabled="false"')
        s._JOBS.clear()
        s.check_now()                                   # 새 회차 발견 -> 다시 받기 대기열
        self.assertEqual(st()["epub_state"], "queued")
        s._JOBS.clear()
        self.assertEqual((st()["epub_state"], st()["new_count"], st()["published"]), ("behind", 1, 3))
        os.remove(h["file"])
        self.assertEqual(st()["epub_state"], "missing")

    def test_epub_state_and_bulk_complete(self):
        """연재 목록의 회차가 받아 둔 EPUB에 들어 있는지 표시하고, [완결작 모두 EPUB으로]는 아직 안 받은 책만 대기열에"""
        s = self.s
        h = self._download()
        self.assertEqual(h["episode_keys"], ["abc/10", "abc/12"])
        items = [{"book_title": "예시 & 책", "user_id": "abc", "article_no": 12},
                 {"book_title": "예시 & 책", "user_id": "abc", "article_no": 15},
                 {"book_title": "다른 책", "user_id": "xyz", "article_no": 3}]
        self.assertEqual([x["epub"] for x in s.epub_state(items)], ["done", "old", ""])
        # 예전 기록(episode_keys 없음)도 책 제목 + 글 번호로
        hist = s.load_history()
        hist[0].pop("episode_keys")
        s._write_json(s._history_path(), hist)
        self.assertEqual(s.epub_state([{"book_title": "예시 & 책", "user_id": "abc", "article_no": 10}])[0]["epub"], "done")
        # 완결작 모두 받기: 받은 책(done)은 건너뛰고 나머지를 bookof로 (받을 때 브런치북을 찾는다)
        pages = [{"items": [dict(items[0], url="u1"), dict(items[2], url="u3")], "more": True, "next_url": "n2"},
                 {"items": [dict(items[2], url="u3"), {"book_title": "셋째 책", "user_id": "qq", "article_no": 7, "url": "u4"}],
                  "more": False, "next_url": ""}]
        s._STATE["client"].list = lambda day, sort="", nxt=None: pages[0 if nxt is None else 1]
        s._JOBS.clear()
        s.bulk_complete()
        for _ in range(100):
            if not s._BULK.get("running"):
                break
            time.sleep(0.02)
        self.assertEqual((s._BULK["pages"], s._BULK["seen"], s._BULK["queued"], s._BULK["skipped"]), (2, 3, 2, 1))
        self.assertEqual(sorted(j["key"] for j in s._JOBS), ["bookof:qq/7", "bookof:xyz/3"])
        # bookof 작업: 글이 든 브런치북을 찾아 책으로 받는다
        job = next(j for j in s._JOBS if j["key"] == "bookof:xyz/3")
        s._run(job)
        self.assertEqual((job["kind"], job["key"]), ("book", "book:example1"))
        s._JOBS.clear()

    def test_settings(self):
        s = self.s
        self.assertEqual(s.load_settings()["check_minutes"], 360)
        self.assertTrue(s.load_settings()["auto_check"])
        self.assertEqual(s.clean_settings({"check_hours": "12", "auto_check": False})["check_minutes"], 720)   # 예전 설정(시간)
        self.assertEqual(s.clean_settings({"check_minutes": "10"})["check_minutes"], 10)
        self.assertEqual(s.clean_settings({"check_minutes": 30})["check_minutes"], 30)
        with self.assertRaises(ValueError):
            s.clean_settings({"check_minutes": 15})
        with self.assertRaises(ValueError):
            s.clean_settings({"check_hours": 5})

    def test_new_episode_queues_redownload(self):
        s = self.s
        h = self._download()
        self.assertEqual(h["episode_ids"], [10, 12])
        self.assertTrue(h["auto"] and s.watched(h))
        self.assertEqual(s.check_now(), 0)              # 그대로면 아무것도 안 함
        self.assertEqual(len(s._JOBS), 0)
        self.page = BOOK_PAGE.replace('href="/@@abc/0" aria-disabled="true"', 'href="/@@abc/15" aria-disabled="false"')
        self.assertEqual(s.check_now(), 1)              # 발행 예정이던 3화가 올라옴
        self.assertEqual([(j["key"], j["auto"]) for j in s._JOBS], [("book:example1", True)])
        self.assertEqual(s.check_now(), 1)
        self.assertEqual(len(s._JOBS), 1)               # 이미 대기 중이면 또 넣지 않음
        self.assertTrue(s.load_history()[0]["checked_at"])

    def test_redownload_hands_off_as_edit(self):
        """이미 받은(올린) 책을 새 회차까지 담아 다시 받으면 '수정'으로 넘긴다 - '추가'면 이미 등록된 파일로 건너뛰었다"""
        s = self.s
        calls = []
        orig = s._handoff
        s._handoff = lambda path, action="create": calls.append(action) or True
        try:
            os.remove(self._download()["file"])         # 처음 받는 것처럼 (앞 시험이 받아 둔 파일 치움)
            del calls[:]
            self._download()
            self._download()
        finally:
            s._handoff = orig
        self.assertEqual(calls, ["create", "edit"])

    def test_auto_off_and_complete(self):
        s = self.s
        h = self._download()
        s.api_post("/api/brunch/auto", {"id": h["id"], "auto": False})
        self.assertFalse(s.load_history()[0]["auto"])
        h = self._download()                            # 다시 받아도 끈 선택은 그대로
        self.assertFalse(h["auto"])
        self.page = BOOK_PAGE.replace('href="/@@abc/0" aria-disabled="true"', 'href="/@@abc/15" aria-disabled="false"')
        self.assertEqual(s.check_now(), 0)              # 자동 받기를 끈 책은 확인하지 않음
        s.api_post("/api/brunch/auto", {"id": h["id"], "auto": True})
        self.page = BOOK_PAGE.replace("[연재 브런치북]", "[브런치북]")
        self.assertEqual(s.check_now(), 0)
        self.assertEqual(s.load_history()[0]["status"], "COMPLETE")   # 완결 + 다 받음 -> 더 확인하지 않음
        self.assertFalse(s.watched(s.load_history()[0]))
        with self.assertRaises(s.ApiError):
            s.api_post("/api/brunch/auto", {"id": "nope", "auto": True})

    def _entry(self, key, **kw):
        return dict({"id": key, "key": "book:" + key, "kind": "book", "title": key, "author": "갑", "chapters": 2, "skipped": [],
                     "status": "ONGOING", "file": "/none/%s/%s.epub" % (key, key), "layout": self.s.LAYOUT, "auto": True,
                     "episode_ids": [10, 12]}, **kw)

    def _client_spy(self, book=None):
        """요일 목록은 비어 있고, 책을 연 순서를 기억하는 가짜 브런치"""
        f, test, opened = self.f, self, []

        class C:
            def list(self, day, sort="", next_url=None):
                opened.append("목록")
                return {"items": [], "more": False, "next_url": ""}

            def book(self, address):
                opened.append(address)
                if book:
                    book(address)
                return f.parse_book(test.page, address)

            def article(self, uid, no):
                return f.parse_article(ARTICLE_PAGE % "false", f.article_url(uid, no))
        self.s._STATE["client"] = C()
        return opened

    def test_check_order_and_limit(self):
        """요일 목록을 먼저, 책은 오래 안 본 것부터 정한 권수만. 책 하나가 잘못돼도 나머지는 확인한다"""
        s = self.s
        s._write_json(s._settings_path(), {"auto_days": list(s.DAY_CODES), "check_minutes": 10})
        s._write_json(s._check_path(), {"days": {d: time.time() for d in s.DAY_CODES}})
        s._write_json(s._history_path(), [self._entry("new", checked_at="2026-12-23 10:00"), self._entry("bad", checked_at="2026-12-20 10:00"),
                                          self._entry("mid", checked_at="2026-12-21 10:00"), self._entry("never")])

        def book(address):
            if address == "bad":
                raise ValueError("잘못된 주소")
        opened = self._client_spy(book)
        self.assertEqual(s.check_now(limit=3), 0)
        self.assertEqual(opened, ["목록", "never", "bad", "mid"])
        got = {h["id"]: h for h in s.load_history()}
        self.assertEqual(got["bad"]["check_error"], "잘못된 주소")
        self.assertEqual(got["new"]["checked_at"], "2026-12-23 10:00")
        self.assertGreater(got["mid"]["checked_at"], "2026-12-21 10:00")
        # 하루에 모든 책을 한 번 이상
        self.assertEqual(s._sweep_limit(), s.SWEEP_MIN)
        s._write_json(s._history_path(), [self._entry("b%d" % i) for i in range(1000)])
        s._write_json(s._settings_path(), {"check_minutes": 720})
        self.assertEqual(s._sweep_limit(), 500)
        s._write_json(s._check_path(), {})

    def test_check_stops_when_brunch_is_down(self):
        s, f = self.s, self.f
        s._write_json(s._history_path(), [self._entry("b%d" % i) for i in range(20)])

        def book(address):
            raise f.BrunchError("HTTP 503", transient=True)
        opened = self._client_spy(book)
        s.check_now()
        self.assertEqual(len(opened), s.SWEEP_MAX_FAILS)
        self.assertFalse(s._STATE["checking"])

    def test_check_runs_before_waiting_jobs(self):
        """받을 책이 밀려 있어도 확인할 때가 되면 확인을 먼저 한다 (예전에는 대기열이 빌 때까지 미뤘다)"""
        s = self.s
        stop, did = threading.Event(), []
        orig = (s.check_now, s._run, s._check_due, s.recover_dropped)
        s.check_now = lambda **kw: did.append("확인")
        s._check_due = lambda started: "확인" not in did
        s._run = lambda job: (did.append("받기"), stop.set())
        s.recover_dropped = lambda ev=None: 0
        try:
            s.enqueue("book", "example1", "책")
            s._loop(stop)
        finally:
            s.check_now, s._run, s._check_due, s.recover_dropped = orig
        self.assertEqual(did, ["확인", "받기"])

    def test_auto_bookof_skips_when_nothing_new(self):
        """요일 목록에서 넣은 책이 이미 최신이거나 [자동 받기]를 끈 책이면 다시 만들지 않는다"""
        s = self.s
        h = self._download()

        def job(auto=True):
            return {"id": "z", "key": "bookof:abc/10", "kind": "bookof", "target": ("abc", 10), "title": "", "state": "running",
                    "done": 0, "total": 0, "error": "", "note": "", "auto": auto}
        j = job()
        s._run(j)
        self.assertIn("새 회차가 없어", j["note"])
        self.assertEqual(s.load_history()[0]["id"], h["id"])
        s._update_entry(h["id"], auto=False)
        self.page = BOOK_PAGE.replace('href="/@@abc/0" aria-disabled="true"', 'href="/@@abc/15" aria-disabled="false"')
        j = job()
        s._run(j)
        self.assertIn("꺼져", j["note"])
        s._update_entry(h["id"], auto=True)
        s._run(job())
        self.assertEqual(s.load_history()[0]["episode_ids"], [10, 12, 15])

    def test_history_has_no_cap(self):
        s = self.s
        s._write_json(s._history_path(), [self._entry("b%d" % i) for i in range(s.OLD_MAX_HISTORY)])
        self._download()
        self.assertEqual(len(s.load_history()), s.OLD_MAX_HISTORY + 1)

    def test_same_title_books_do_not_overwrite(self):
        """제목이 같은 다른 책이 이미 그 파일을 쓰면 작가를 붙인 폴더에 받는다"""
        s = self.s
        s._write_json(s._settings_path(), {"save_dir": os.path.join(TMP, "books3"), "by_author": False})
        first = self._download()["file"]
        s._update_entry(s.load_history()[0]["id"], key="book:other")
        second = self._download()["file"]
        self.assertNotEqual(first, second)
        self.assertIn("(예시 작가)", second)
        self.assertTrue(os.path.isfile(first) and os.path.isfile(second))

    def test_recover_dropped(self):
        """예전 상한에 밀려 빠진 책을 EPUB에서 되살리고, 새 글 확인이 회차 번호를 채운다"""
        s = self.s
        for by_author in (True, False):
            s._write_json(s._settings_path(), {"save_dir": os.path.join(TMP, "rec%d" % by_author), "by_author": by_author})
            s._write_json(s._history_path(), [])
            old = self._download()
            broken = os.path.join(os.path.dirname(os.path.dirname(old["file"])), "깨진 책")
            os.makedirs(broken)
            with open(os.path.join(broken, "깨진 책.epub"), "w") as fp:
                fp.write("x")
            many = [self._entry("b%d" % i, status="COMPLETE") for i in range(s.OLD_MAX_HISTORY)]
            s._write_json(s._history_path(), many)
            s._rm_quiet(s._recovered_path())
            stop = threading.Event()
            stop.set()
            self.assertEqual(s.recover_dropped(stop), 0)            # 꺼지는 중이면 다음에
            self.assertEqual(s.recover_dropped(), 1)
            self.assertFalse(os.path.exists(s._recovered_path()))   # 읽지 못한 책이 있으면 다음에 다시
            shutil.rmtree(broken)
            self.assertEqual(s.recover_dropped(), 0)
            self.assertTrue(os.path.exists(s._recovered_path()))
            h = s.load_history()[-1]
            for k in ("key", "kind", "title", "author", "url", "chapters", "images", "file", "size", "yaml", "auto", "layout"):
                self.assertEqual(h[k], old[k], k)
            self.assertEqual(set(old) - set(h), set())
            self.assertTrue(s.watched(h))
            self.assertEqual(s.check_now(), 0)
            h = s.load_history()[-1]
            self.assertEqual((h["episode_ids"], h["episode_keys"]), ([10, 12], ["abc/10", "abc/12"]))
            self.assertEqual(s.epub_state([{"book_title": h["title"], "user_id": "abc", "article_no": 12}])[0]["epub"], "done")
        s._rm_quiet(s._recovered_path())

    def test_state_without_history(self):
        s = self.s
        self._download()
        self.assertEqual(s.api_get("/api/brunch", {"history": "0"})["history"], [])
        self.assertEqual(len(s.api_get("/api/brunch", {})["history"]), 1)

    def test_old_history_without_ids(self):
        """예전 기록(회차 번호 없음)은 회차 수로 비교"""
        s = self.s
        h = {"chapters": 2, "skipped": []}
        book = self.f.parse_book(BOOK_PAGE, "example1")
        self.assertFalse(s._has_new(h, book))
        self.assertTrue(s._has_new({"chapters": 1, "skipped": []}, book))
        self.assertTrue(s._has_new({"episode_ids": [10]}, book))


class MissedEpubTest(unittest.TestCase):
    """EPUB을 놓치던 경우들: 브런치북 링크가 없는 글, 잠깐의 연결 문제, 빠진 회차, 껐다 켜기"""

    @classmethod
    def setUpClass(cls):
        from brunch import fetch, service
        cls.f, cls.s = fetch, service

    def setUp(self):
        s = self.s
        with s._LOCK:
            s._JOBS.clear()
        s._write_json(s._history_path(), [])
        s._write_json(s._queue_path(), [])
        s._write_json(s._settings_path(), {"save_dir": os.path.join(TMP, "books4")})
        s._STATE["thread"] = threading.Thread()
        s._STATE["thread"].is_alive = lambda: True   # 대기열 스레드를 띄우지 않게 (직접 _run)
        self.fail_12 = None    # 12번 글을 받을 때 낼 오류
        f, test = self.f, self

        class FakeClient:
            def book(self, address):
                return f.parse_book(BOOK_PAGE, address)

            def article(self, uid, no):
                if no == 12 and test.fail_12:
                    raise test.fail_12
                return f.parse_article(ARTICLE_PAGE % "false", f.article_url(uid, no))

            def get_image(self, url):
                return None
        s._STATE["client"] = FakeClient()

    def tearDown(self):
        with self.s._LOCK:
            self.s._JOBS.clear()
        self.s._STATE["client"] = None
        self.s._STATE["thread"] = None

    def _job(self):
        return {"id": "m1", "key": "book:example1", "kind": "book", "target": "example1", "title": "", "state": "running",
                "done": 0, "total": 0, "error": "", "note": "", "auto": False}

    def test_book_address_from_article_data(self):
        """멤버십 글처럼 본문 위 브런치북 링크가 없는 페이지도 ARTICLE_DATA의 magazineAddressUri로 브런치북을 찾는다"""
        f = self.f
        page = ('<script type="application/json" id="ARTICLE_DATA">{"title": "t", "magazineType": "BRUNCHBOOK", '
                '"magazineAddressUri": "/brunchbook/eunparang4", "isMembershipContent": true}</script><div id="ArticleView"></div>')
        self.assertEqual(f.parse_article(page, "u")["book_address"], "eunparang4")
        # 매거진 글은 브런치북이 아니다 (추천 영역의 다른 브런치북 링크를 잡지 않게)
        mag = page.replace('"BRUNCHBOOK"', '"MAGAZINE"').replace("/brunchbook/eunparang4", "/magazine/x") + \
            '<a href="/brunchbook/other">추천</a>'
        self.assertEqual(f.parse_article(mag, "u")["book_address"], "")
        # 예전 페이지(ARTICLE_DATA에 주소 없음)는 링크로
        self.assertEqual(f.parse_article(ARTICLE_PAGE % "false", "u")["book_address"], "example1")

    @unittest.skipUnless(HAVE_REQUESTS, "requests 없음")
    def test_get_text_retries_transient(self):
        """503·연결 끊김은 몇 번 더 해 보고, 404는 바로 실패"""
        f = self.f

        class R:
            def __init__(self, code, text=""):
                self.status_code, self.text, self.headers, self.encoding = code, text, {}, None
        answers = []

        class S:
            def get(self, url, **kw):
                a = answers.pop(0)
                if isinstance(a, Exception):
                    raise a
                return a
        c = f.Client(gap=0)
        c.s = S()
        orig = f.RETRY_WAIT
        f.RETRY_WAIT = 0
        try:
            answers[:] = [R(503), ConnectionError("끊김"), R(429), R(200, "ok")]
            self.assertEqual(c.get_text("https://brunch.co.kr/x"), "ok")
            answers[:] = [R(404), R(200, "ok")]
            with self.assertRaises(f.BrunchError) as cm:
                c.get_text("https://brunch.co.kr/x")
            self.assertFalse(cm.exception.transient)
            answers[:] = [R(500)] * (f.RETRIES + 1)
            with self.assertRaises(f.BrunchError) as cm:
                c.get_text("https://brunch.co.kr/x")
            self.assertTrue(cm.exception.transient)
            self.assertEqual(answers, [])
        finally:
            f.RETRY_WAIT = orig

    def test_missed_episode_is_retried(self):
        """잠깐의 문제로 빠진 회차는 '받음'으로 치지 않아 다음 새 글 확인에서 다시 받는다 (완결이어도).
        삭제된(404) 회차와 여러 번 안 되는 회차는 더 다시 받지 않는다"""
        s, f = self.s, self.f
        self.fail_12 = f.BrunchError("HTTP 503", transient=True)
        s._run(self._job())
        h = s.load_history()[0]
        self.assertEqual((h["episode_ids"], h["episode_keys"], h["failed_ids"]), ([10], ["abc/10"], {"12": 1}))
        self.assertEqual(s._public_history()[0]["epub_state"], "behind")
        self.assertEqual(s.epub_state([{"book_title": "예시 & 책", "user_id": "abc", "article_no": 12}])[0]["epub"], "old")
        s._update_entry(h["id"], status="COMPLETE")
        self.assertTrue(s.watched(s.load_history()[0]))       # 완결이어도 빠진 회차가 있으면 확인
        self.assertFalse(s._have_all("book:example1"))       # [완결작 모두]도 건너뛰지 않는다
        self.assertEqual(s.check_now(), 1)
        # 두 번 더 실패하면 그 회차는 포기 (매번 다시 받지 않게)
        for n in (2, 3):
            s._run(self._job())
            self.assertEqual(s.load_history()[0]["failed_ids"], {"12": n})
        with s._LOCK:
            s._JOBS.clear()
        self.assertEqual(s.check_now(), 0)
        self.assertEqual(s._public_history()[0]["epub_state"], "latest")
        # 삭제된 글(404)은 처음부터 포기
        self.fail_12 = f.BrunchError("없는 주소")
        s._write_json(s._history_path(), [])
        s._run(self._job())
        self.assertEqual(s.load_history()[0]["failed_ids"], {"12": s.MAX_EP_TRIES})
        # 다시 되면 빠진 기록이 사라지고 모두 담긴다
        self.fail_12 = None
        s._run(self._job())
        h = s.load_history()[0]
        self.assertEqual((h["episode_ids"], h["failed_ids"]), ([10, 12], {}))

    def test_failed_job_is_requeued(self):
        """잠깐의 문제로 실패한 책은 조금 뒤 다시 (정해 둔 횟수까지), 그 밖의 실패는 바로 오류"""
        s, f = self.s, self.f
        job = s.enqueue("book", "example1", "책")
        for n in range(len(s.JOB_RETRY_MIN)):
            job["state"] = "running"
            s._failed(job, f.BrunchError("HTTP 502", transient=True))
            self.assertEqual((job["state"], job["tries"]), ("queued", n + 1))
            self.assertGreater(job["not_before"], time.time())
        job["state"] = "running"
        s._failed(job, f.BrunchError("HTTP 502", transient=True))
        self.assertEqual(job["state"], "error")
        job2 = s.enqueue("book", "other1", "책2")
        s._failed(job2, f.BrunchError("이 글은 브런치북에 묶여 있지 않습니다."))
        self.assertEqual(job2["state"], "error")

    def test_queue_survives_restart(self):
        """대기 중이던 작업은 껐다 켜도 이어 받는다"""
        s = self.s
        s.enqueue("book", "example1", "책")
        s.enqueue("bookof", ("abc", 10), "책2")
        s.enqueue("article", ("abc", 12), "글")
        saved = s._read_json(s._queue_path(), [])
        self.assertEqual(len(saved), 3)
        with s._LOCK:
            s._JOBS.clear()                              # 꺼졌다 켜짐
        self.assertEqual(s._restore_queue(), 3)
        self.assertEqual(s._restore_queue(), 0)          # 이미 있으면 또 넣지 않음
        got = {j["key"]: j["target"] for j in s._JOBS}
        self.assertEqual(got, {"book:example1": "example1", "bookof:abc/10": ("abc", 10), "article:abc/12": ("abc", 12)})
        self.assertTrue(all(j["state"] == "queued" for j in s._JOBS))

    def test_finished_jobs_survive_restart(self):
        """받기 진행의 끝난 줄(성공·실패)도 껐다 켜면 남는다 - 다시 받지는 않는다. 실패한 줄은 성공한 줄에 밀려 사라지지 않는다"""
        s = self.s
        ok = s.enqueue("book", "example1", "받은 책")
        bad = s.enqueue("book", "other1", "실패한 책")
        ok.update(state="done", note="3화", finished=1)
        bad.update(state="error", error="브런치가 응답하지 않습니다", finished=1)
        s._save_queue()
        with s._LOCK:
            s._JOBS.clear()
        self.assertEqual(s._restore_queue(), 0)          # 다시 받을 것은 없음
        got = {j["title"]: (j["state"], j["error"] or j["note"]) for j in s._JOBS}
        self.assertEqual(got, {"받은 책": ("done", "3화"), "실패한 책": ("error", "브런치가 응답하지 않습니다")})
        s._restore_queue()
        self.assertEqual(len(s._JOBS), 2)                # 두 번 되살려도 겹치지 않음
        for i in range(s.MAX_DONE_JOBS + 5):
            s.enqueue("book", "b%d" % i, "책%d" % i)["state"] = "done"
        s._prune_jobs()
        self.assertEqual(sum(j["state"] == "done" for j in s._JOBS), s.MAX_DONE_JOBS)
        self.assertTrue(any(j["state"] == "error" for j in s._JOBS))


@unittest.skipUnless(HAVE_REQUESTS, "requests 없음")
class KavitaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from brunch import kavita, service
        cls.k, cls.s = kavita, service

    def test_build_data(self):
        k = self.k
        d = k.build_data("article:abc/7", {"title": "글", "author": "작가", "description": "부제", "url": "u", "status": "COMPLETE"},
                         "글.epub", 120, "", 1794700000000)
        self.assertEqual(d["action"]["code"], "BRAabc_7")
        self.assertEqual(d["meta"]["Publication Status"], "2")
        self.assertEqual(d["files"]["글.epub"], {"cover": "FIRST", "page": 1, "wordcount": 120})
        self.assertEqual(len(d["meta"]["Release Date"]), 8)
        self.assertEqual(k.word_count([{"body": "<p>하나 둘</p><p>셋</p>"}, {"body": ""}]), 3)
        text = k.dump_yaml(d)
        self.assertTrue(text.startswith("action:\n    all_file_is_special: false\n"))

    def test_migrate_old_layout(self):
        """2.55.0까지 작가 폴더에 바로 받은 책은 다시 받아 책 폴더로 옮기고 예전 파일을 지운다"""
        s = self.s
        save = os.path.join(TMP, "books3")
        old = os.path.join(save, "예시 작가", "예시 & 책.epub")
        os.makedirs(os.path.dirname(old), exist_ok=True)
        open(old, "wb").close()
        s._write_json(s._settings_path(), {"save_dir": save})
        s._write_json(s._history_path(), [{"id": "o1", "key": "book:example1", "kind": "book", "title": "예시 & 책", "file": old}])
        with s._LOCK:
            s._JOBS.clear()
        s._STATE["thread"] = threading.Thread()
        s._STATE["thread"].is_alive = lambda: True   # 대기열 스레드를 띄우지 않게
        from brunch import fetch as f

        class FakeClient:
            def book(self, address):
                return f.parse_book(BOOK_PAGE, address)

            def article(self, uid, no):
                return f.parse_article(ARTICLE_PAGE % "false", f.article_url(uid, no))

            def get_image(self, url):
                return None
        s._STATE["client"] = FakeClient()
        try:
            self.assertEqual(s.migrate_layout(), 1)
            job = s._JOBS[0]
            s._run(job)
            self.assertFalse(os.path.exists(old))
            new = os.path.join(save, "예시 작가", "예시 & 책", "예시 & 책.epub")
            self.assertTrue(os.path.isfile(new) and os.path.isfile(os.path.join(os.path.dirname(new), "kavita.yaml")))
            self.assertEqual(s.load_history()[0]["layout"], s.LAYOUT)
            with s._LOCK:
                s._JOBS.clear()
            self.assertEqual(s.migrate_layout(), 0)       # 한 번만
            # 목록에서 빼며 파일도 지우면 kavita.yaml과 빈 책 폴더도 치운다
            s.api_post("/api/brunch/forget", {"id": s.load_history()[0]["id"], "remove_file": True})
            self.assertFalse(os.path.exists(os.path.dirname(new)))
        finally:
            s._STATE["client"] = None
            s._STATE["thread"] = None


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
