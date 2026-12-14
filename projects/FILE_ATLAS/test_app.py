"""Exercise the same operations as the page, with disposable files only."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import app


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.data = self.base / 'config'
        self.root = self.base / "样本"
        self.root.mkdir()
        self.a = self.root / "a.txt"
        self.b = self.root / "b.txt"
        for p in (self.a, self.b):
            p.write_text("预算 alpha", encoding="utf8")
        self.lib = app.Library(self.data)
        self.go("add", path=str(self.root))
        self.ids = [i["id"] for i in self.go("list")["rows"]]

    def go(self, op, **data):
        result = self.lib.call(dict(op=op, **data))
        self.assertTrue(self.lib.lock.acquire(timeout=8))
        self.lib.lock.release()
        if self.lib.error:
            raise ValueError(self.lib.error)
        return result

    def test_safe_actions_and_restore(self):
        with self.assertRaises(ValueError):
            self.go("process", ids=self.ids, method="trash", confirm=False)
        self.assertTrue(self.a.exists() and self.b.exists())
        for method in ("backup", "organize", "zip"):
            self.go("process", method=method, destination=str(self.root), ids=self.ids, confirm=True)
            self.assertEqual(len(self.go("list")["rows"]), 2)
        self.go("process", method="dedupe", ids=self.ids, confirm=True)
        self.lib = app.Library(self.data)
        entry, = self.go("trashlist")
        self.assertEqual(sum(p.exists() for p in (self.a, self.b)), 1)
        self.go("restore", receipt=entry["receipt"])
        self.assertEqual(self.a.read_bytes(), self.b.read_bytes())
        self.assertEqual(self.go("trashlist"), [])

    def test_stale(self):
        self.a.write_text("changed")
        with self.assertRaises(ValueError):
            self.go("process", ids=self.ids, method="trash", confirm=True)
        self.assertTrue(self.a.exists() and self.b.exists())

    def test_inactive_and_search(self):
        self.assertEqual(len(self.go("list", q="财务 alpha")["rows"]), 2)
        self.go("favorite", id=self.ids[0])
        self.lib = app.Library(self.data)
        self.assertEqual(self.go("list")["stars"], self.ids[:1])
        with self.assertRaises(ValueError):
            self.go("add", path=str(self.root))
        r, = self.go("list")["roots"]
        self.go("remove", id=r["id"])
        with self.assertRaises(ValueError):
            self.go("process", ids=self.ids, method="trash", confirm=True)
        with self.assertRaises(ValueError):
            self.go("open", id=self.ids[0])

    def test_progress_and_changed_rows(self):
        data = self.go("updates")
        self.assertEqual(self.go("updates", since=data["cursor"])["rows"], [])
        self.assertEqual(set(self.go("matches", q="财务 ALPHA")), set(self.ids))
        self.a.write_text("edited")
        self.go("scan")
        p = self.go("status")["progress"]
        self.assertEqual((p["files"], p["done"], p["total"]), (2, 1, 1))
        delta = self.go("updates", since=data["cursor"])
        self.assertEqual([r["name"] for r in delta["rows"]], ["a.txt"])

    def test_watch(self):
        import threading
        (self.root / "fresh").mkdir()
        (self.root / "fresh" / "code.py").write_text("print(9876)")
        with patch.object(app, "INTERVAL", 0):
            t = threading.Thread(target=self.lib.watch, daemon=True)
            t.start()
            try:
                end = time.monotonic()+7
                while time.monotonic()<end and not self.lib.index.search("9876"):
                    time.sleep(.1)
                self.assertEqual(len(self.lib.index.search("9876")), 1)
                self.assertEqual(len(self.go("events", offset=2)), 2)
            finally:
                self.lib.stop.set()
                t.join(3)
