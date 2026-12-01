"""워커 박동(heartbeat.json): 처리 스레드가 상태를 바꾸는 중이어도 박동 스레드가 죽지 않는다."""
import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="hb-test-")
os.environ.setdefault("GDW_ENV_FILE", os.path.join(TMP, ".env"))
os.environ.setdefault("DATA_DIR", os.path.join(TMP, "data"))

import worker  # noqa: E402


class HeartbeatTest(unittest.TestCase):
    def _cls(self):
        return next(c for c in vars(worker).values() if isinstance(c, type) and "heartbeat" in vars(c))

    def test_retry_when_state_changes_during_dump(self):
        fake = types.SimpleNamespace(state={"activity": "대기 중"}, data_dir=TMP)
        real = json.dumps
        calls = {"n": 0}

        def flaky(*a, **k):   # 처음 두 번은 "dictionary changed size during iteration"
            calls["n"] += 1
            if calls["n"] <= 2:
                raise RuntimeError("dictionary changed size during iteration")
            return real(*a, **k)
        worker.json.dumps = flaky
        try:
            self._cls().heartbeat(fake)
        finally:
            worker.json.dumps = real
        with open(os.path.join(TMP, "heartbeat.json"), encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["activity"], "대기 중")
        self.assertIn("ts", data)
        self.assertEqual(calls["n"], 3)

    def test_gives_up_quietly(self):
        fake = types.SimpleNamespace(state={"x": 1}, data_dir=TMP)
        real = json.dumps
        worker.json.dumps = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("changed"))
        try:
            self._cls().heartbeat(fake)   # 예외 없이 이번만 건너뜀
        finally:
            worker.json.dumps = real


if __name__ == "__main__":
    unittest.main()
