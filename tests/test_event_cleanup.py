"""감시 기록 정리: 시간 초과(timeout)는 2일만, 나머지는 보관 기간대로."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="evclean-test-")
os.environ.setdefault("GDW_ENV_FILE", os.path.join(TMP, ".env"))
os.environ.setdefault("DATA_DIR", os.path.join(TMP, "data"))

import worker  # noqa: E402


class CleanupTest(unittest.TestCase):
    def test_timeout_kept_two_days(self):
        store = worker.Store(os.path.join(TMP, "state.db"))
        ago = lambda d: (datetime.now() - timedelta(days=d)).isoformat(timespec="seconds")
        rows = [("timeout", 1), ("timeout", 3), ("done", 3), ("done", 40), ("skipped", 40),
                ("failed", 40), ("failed", 70), ("pending", 100)]
        with store.db:
            for status, d in rows:
                store.db.execute("INSERT INTO event(root, path, created, status) VALUES('r', ?, ?, ?)",
                                 (f"{status}-{d}", ago(d), status))
        store.cleanup(30)
        left = sorted(r[0] for r in store.db.execute("SELECT path FROM event"))
        self.assertEqual(left, ["done-3", "failed-40", "pending-100", "timeout-1"])

    def test_outside_skips_kept_one_day(self):
        store = worker.Store(os.path.join(TMP, "outside.db"))
        ago = lambda h: (datetime.now() - timedelta(hours=h)).isoformat(timespec="seconds")
        rows = [("out-new", 2, "보관함 밖 경로 (VFS 새로고침·스캔 안 함)"), ("out-old", 30, "보관함 밖 경로"),
                ("dup-old", 30, "이미 BookOasis에 등록된 파일")]
        with store.db:
            for path, h, msg in rows:
                store.db.execute("INSERT INTO event(root, path, created, status, message) VALUES('r', ?, ?, 'skipped', ?)",
                                 (path, ago(h), msg))
        store.cleanup(5)
        left = sorted(r[0] for r in store.db.execute("SELECT path FROM event"))
        self.assertEqual(left, ["dup-old", "out-new"])

    def test_purge_orphans(self):
        store = worker.Store(os.path.join(TMP, "orphan.db"))
        old = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        new = datetime.now().isoformat(timespec="seconds")
        cursors = [("A", old), ("A › 하위", old), ("Gone", old), ("Gone › AV", old), ("Recent", new)]
        with store.db:
            for root, updated in cursors:
                store.db.execute("INSERT INTO cursor(root, token, status, error, updated) VALUES(?, '', 'ready', '', ?)",
                                 (root, updated))
                store.db.execute("INSERT INTO item(root, file_id, path, is_dir, sig) VALUES(?, 'f', '/p', 0, '')", (root,))
                store.db.execute("INSERT INTO pollfolder(root, folder_id, path, depth) VALUES(?, 'd', '/p', 0)", (root,))
            store.db.execute("INSERT INTO links(parent, shortcut_id, target_id, path) VALUES('Gone', 's', 't', '/AV')")
            store.db.execute("INSERT INTO links(parent, shortcut_id, target_id, path) VALUES('A', 's', 't', '/x')")
            store.db.execute("INSERT INTO link_checked(parent, target_id, drive) VALUES('Gone', 't', '')")
        self.assertEqual(store.purge_orphans([]), [])   # 설정이 비면 아무것도 지우지 않음
        self.assertEqual(sorted(store.purge_orphans(["A"])), ["Gone", "Gone › AV"])
        left = sorted(r[0] for r in store.db.execute("SELECT root FROM item"))
        self.assertEqual(left, ["A", "A › 하위", "Recent"])   # 최근 갱신된 건 유예 기간 동안 남김
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM pollfolder").fetchone()[0], 3)
        self.assertEqual([r[0] for r in store.db.execute("SELECT parent FROM links")], ["A"])
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM link_checked").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
