# -*- coding: utf-8 -*-
"""카카오가 암호화해 보낸 회차: 저장하지 않고, 대여권을 쓰지 않고, 멈추고, 한 번만 알린다"""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from wtm import kakao_api as k, kakao_pipeline as kp, scheduler  # noqa: E402

IMG = {"type": "ImageViewerData", "imageDownloadData": {
    "isEncrypted": True, "files": [{"no": 1, "secureUrl": "https://x/1", "decryptKey": "k"}]}}
TXT = {"encrypted": True, "contents_list": [{"secure_url": "s", "key": "k"}]}
PLAIN = {"imageDownloadData": {"isEncrypted": False, "files": [{"no": 1, "secureUrl": "https://x/1"}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="wtm-enc-")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.patch(k, "ENCRYPTED_PATH", os.path.join(self.d, "enc.json"))

    def patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        self.addCleanup(p.stop)
        return p.start()


class ApiTest(Base):
    def test_flag_shapes(self):
        for vd in (IMG, TXT, {"encrypted": "true"}, {"imageDownloadData": {"isEncrypted": "True"}}):
            self.assertTrue(k.is_encrypted(vd))
        for vd in (PLAIN, {}, None, {"encrypted": "false"}, {"encrypted": None}):
            self.assertFalse(k.is_encrypted(vd))

    def test_fetch_rejects(self):
        self.assertFalse(k.encrypted_recently())
        self.patch(k, "_fetch_viewer", lambda *a: IMG)
        with self.assertRaises(k.KakaoEncrypted):
            k.fetch_episode_images(None, "1", "2")
        self.assertTrue(k.encrypted_recently())
        self.assertFalse(k.encrypted_recently(time.time() + k.ENCRYPTED_HOLD + 1))
        for vd in (TXT, IMG):   # 글 회차, 스캔본
            self.patch(k, "_fetch_viewer", lambda *a, vd=vd: vd)
            with self.assertRaises(k.KakaoEncrypted):
                k.fetch_novel_episode(None, "1", "2")

    def test_plain_still_works(self):
        self.patch(k, "_fetch_viewer", lambda *a: PLAIN)
        self.assertEqual(k.fetch_episode_images(None, "1", "2"), ["https://x/1"])
        self.assertFalse(k.encrypted_recently())


class SeriesTest(Base):
    """download_series 전체 흐름 (카카오 요청만 가짜)"""
    def setUp(self):
        super().setUp()
        self.title = {"title": "작품", "subscribed": True, "waitfree": True, "has_locked": True, "category": "웹툰",
                      "info_version": kp.INFO_VERSION, "info_fetched_at": time.time(),
                      "ep_numbering": kp.EP_NUMBERING, "last_downloaded_no": None}
        ss = kp.ss
        self.patch(ss, "get_kakao_title", lambda sid: dict(self.title))
        self.patch(ss, "upsert_kakao_title", lambda p: [self.title.update(v) for v in p.values()])
        self.job = {}
        self.patch(ss, "load_job_state", lambda: dict(self.job))
        self.patch(ss, "save_job_state", self.job.update)
        self.patch(ss, "received_nos", lambda *a: set())
        self.history = self.patch(ss, "append_history", mock.Mock())
        self.notify = self.patch(kp.discord_notify, "notify", mock.Mock())
        self.ticket = self.patch(k, "use_waitfree_ticket", mock.Mock(return_value=True))
        self.cfg = {"KAKAO_ENABLE": True, "KAKAO_USE_WAITFREE": True, "KAKAO_DOWNLOAD_ROOT": self.d,
                    "GENERATE_KAVITA_YAML": False, "DELAY_SECONDS": 0, "KAKAO_COOKIE": "a=b"}
        self.session = mock.Mock(request_timeout=5, kakao_has_cookie=True)

    def run_series(self, eps, **kw):
        self.patch(k, "fetch_episode_list", lambda *a, **kw: [dict(e) for e in eps])
        return kp.download_series_all(self.cfg, self.session, "1", log=lambda *a: None, **kw)

    @staticmethod
    def ep(no, free):
        return {"no": no, "order": no, "product_id": 100 + no, "subtitle": "작품 %d화" % no, "rented": False,
                "waitfree_ok": True, "free": free, "date": "2026.12.01"}

    def files(self):
        return [f for _r, _d, fs in os.walk(self.d) for f in fs if f.endswith((".zip", ".jpg", ".epub"))]

    def test_stops_without_saving_and_notifies_once(self):
        view = self.patch(k, "_fetch_viewer", mock.Mock(return_value=IMG))
        eps = [self.ep(n, True) for n in (1, 2, 3)]
        r = self.run_series(eps)
        self.assertTrue(r["encrypted"])
        self.assertEqual((r["downloaded"], view.call_count), (0, 1))   # 첫 회차에서 멈춤
        self.assertEqual(self.files(), [])
        self.history.assert_not_called()
        self.assertIsNone(self.title["last_downloaded_no"])            # 받은 것으로 치지 않음
        self.assertTrue(self.title["has_locked"])
        self.assertIn("암호화", self.title["last_result"])
        self.run_series(eps)
        self.assertEqual(self.notify.call_count, 1)

    def test_no_ticket_while_encrypted(self):
        self.patch(k, "_fetch_viewer", mock.Mock(side_effect=k.KakaoNotPurchased("x")))
        eps = [self.ep(n, False) for n in range(1, 31)]
        k.ss.write_json(k.ENCRYPTED_PATH, {"at": time.time()})
        r = self.run_series(eps)
        self.assertTrue(r["encrypted"])
        self.ticket.assert_not_called()
        k.ss.write_json(k.ENCRYPTED_PATH, {"at": time.time() - k.ENCRYPTED_HOLD - 1})   # 하루 뒤에는 다시 시도
        self.run_series(eps)
        self.assertEqual(self.ticket.call_count, 1)

    def test_force_keeps_existing_file(self):
        self.patch(k, "_fetch_viewer", mock.Mock(return_value=IMG))
        dl = self.patch(kp.downloader, "download_episode", mock.Mock())
        r = self.run_series([self.ep(1, True)], only_nos=[1], force=True)
        self.assertTrue(r["encrypted"])
        dl.assert_not_called()   # 기존 파일을 지우는 단계까지 가지 않음


class SchedulerTest(Base):
    def test_waitfree_loop_waits(self):
        due = self.patch(kp, "waitfree_due_titles", mock.Mock(return_value={}))
        self.patch(kp, "flush_leftovers", lambda *a, **kw: 0)
        k.ss.write_json(k.ENCRYPTED_PATH, {"at": time.time()})
        self.assertFalse(scheduler._waitfree_once({}))
        due.assert_not_called()


if __name__ == "__main__":
    unittest.main()
