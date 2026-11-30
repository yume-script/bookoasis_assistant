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


if __name__ == "__main__":
    unittest.main()
