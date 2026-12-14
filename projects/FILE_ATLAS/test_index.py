import hashlib
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import atlas_index
from atlas_index import Index


def fake_analyze(path):
    text = path.read_text(encoding="utf-8")
    return {"kind": "document", "tags": ["样本"], "ai": "", "summary": path.name, "text": text}


class IndexTests(unittest.TestCase):
    def test_upgrade_existing_tags_without_rescan(self):
        self.write("老档案.md", "采购 STM32")
        self.index.scan()
        old, = self.index.files()
        self.index.mark(old["id"], "processed", "mark")
        with self.index._connect() as db:
            db.execute("UPDATE files SET tags='[\"文档\"]'")
            db.execute("PRAGMA user_version = 0")
        with patch.object(atlas_index, "analyze", side_effect=AssertionError):
            upgraded = Index(self.database)
            file, = upgraded.search("嵌入式 采购")
            self.assertEqual(file["status"], "processed")
            self.assertEqual(file["first_seen"], old["first_seen"])
            self.assertEqual(len(upgraded.events()), 2)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "watch"
        self.root.mkdir()
        self.database = self.base / "catalog" / "index.db"
        self.index = Index(self.database)
        self.root_id = self.index.add_root(self.root)

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_incremental_scan_and_revisions_survive_restart(self):
        path = self.write("brief.txt", "旧稿")
        with patch.object(atlas_index, "analyze", wraps=fake_analyze) as analyzer:
            self.assertEqual(self.index.scan()["new"], 1)
            first = self.index.files()[0]
            self.index.mark(first["id"], "processed", "reviewed")
            self.assertEqual(self.index.scan()["unchanged"], 1)
            self.assertEqual(analyzer.call_count, 1)
            self.assertEqual(self.index.get(first["id"])["status"], "processed")
            self.assertEqual(self.index.get(first["id"])["tags"], ["样本"])

            self.write("brief.txt", "新稿")
            self.write("sub/fresh.txt", "关键词")
            result = self.index.scan()
            self.assertEqual((result["changed"], result["new"]), (1, 2))
            self.assertEqual(analyzer.call_count, 3)
            path.unlink()
            self.assertEqual(self.index.scan()["missing"], 1)

        reopened = Index(self.database)
        history = [event["action"] for event in reopened.events() if event["file_id"] == first["id"]]
        self.assertEqual(history, ["missing", "changed", "reviewed", "new"])
        self.assertEqual(reopened.get(first["id"])["status"], "missing")
        self.assertEqual(reopened.get(first["id"])["first_seen"], first["first_seen"])
        self.assertEqual(reopened.search("旧稿"), [])
        self.assertEqual(reopened.search("新稿"), [])
        self.assertEqual([row["name"] for row in reopened.search("关键词 样本")], ["fresh.txt"])
        self.assertIn("folder", [row["kind"] for row in reopened.files()])

    def test_duplicates_exclude_missing_files_and_restore_same_record(self):
        first = self.write("first.txt", "same")
        second = self.write("second.txt", "same")
        self.write("third.txt", "sAme")
        with patch.object(atlas_index, "analyze", fake_analyze):
            self.index.scan()
            original = {row["name"]: row for row in self.index.files()}
            self.assertTrue(original[first.name]["duplicate"])
            self.assertTrue(original[second.name]["duplicate"])
            self.assertFalse(original["third.txt"]["duplicate"])
            self.assertEqual(original[first.name]["sha256"], hashlib.sha256(b"same").hexdigest())
            second.unlink()
            self.index.scan()
            self.assertFalse(self.index.get(original[first.name]["id"])["duplicate"])
            self.write(second.name, "same")
            self.assertEqual(self.index.scan()["restored"], 1)
        restored = self.index.get(original[second.name]["id"])
        self.assertTrue(restored["duplicate"])
        self.assertEqual(restored["status"], "new")

    def test_scan_failure_preserves_inventory_until_listing_succeeds(self):
        path = self.write("limited/sensitive.txt", "folder content")
        self.write("public.txt", "hello")
        real_scandir = os.scandir

        def restricted(folder):
            if Path(folder) == path.parent:
                raise PermissionError("blocked for the test")
            return real_scandir(folder)

        with patch.object(atlas_index, "analyze", fake_analyze):
            self.index.scan()
            item = self.index.search("folder content")[0]
            self.index.mark(item["id"], "processed", "reviewed")
            path.unlink()
            with patch.object(atlas_index.os, "scandir", side_effect=restricted):
                result = self.index.scan()
                self.assertEqual(result["missing"], 0)
                self.assertTrue(result["errors"])
                self.assertEqual(self.index.get(item["id"])["status"], "processed")
            self.assertEqual(self.index.scan()["missing"], 1)
        self.root.rename(self.base / "unmounted")
        result = self.index.scan()
        self.assertEqual(result["missing"], 0)
        self.assertTrue(result["errors"])

    def test_excluded_directories_and_disabled_root(self):
        self.write(".atlas-trash/old.txt", "deleted")
        self.write(".file-atlas/settings.txt", "local state")
        self.write("archive/.atlas-output", "marker")
        self.write("archive/deep/archive.txt", "export")
        self.write("deep/keep.txt", "keep")
        with patch.object(atlas_index, "analyze", fake_analyze):
            self.index.scan()
            self.assertEqual({row["name"] for row in self.index.files()}, {"deep", "keep.txt"})
            self.index.remove_root(self.root_id)
            self.write("unwatched.txt", "unwatched")
            self.assertEqual(self.index.scan()["scanned"], 0)
            self.assertEqual(self.index.add_root(self.root), self.root_id)
            self.assertEqual(self.index.scan()["new"], 1)

    def test_skips_file_and_directory_symlinks(self):
        outside = self.base / "outside"
        outside.mkdir()
        target = outside / "target.txt"
        target.write_text("outside content", encoding="utf-8")
        try:
            (self.root / "file-link").symlink_to(target)
            (self.root / "folder-link").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symlinks unavailable: {error}")
        with patch.object(atlas_index, "analyze", wraps=fake_analyze) as analyzer:
            self.assertEqual(self.index.scan()["scanned"], 0)
            analyzer.assert_not_called()
        with self.assertRaises(ValueError):
            self.index.add_root(self.root / "folder-link")

    def test_resume_partial_scan_and_delta(self):
        for n in range(8):
            self.write(f"{n}.txt", "材料")
        stop = threading.Event()
        records = []
        def report(p):
            records.append(p)
            if p["done"] >= 3:
                stop.set()
        self.assertTrue(self.index.scan(report, stop)["stopped"])
        delta = self.index.updates(0)
        completed = sum(bool(x["sha256"]) for x in delta["rows"])
        self.assertEqual(completed, 3)
        self.assertEqual(records[-1]["total"], 8)
        self.assertEqual(records[-1]["phase"], "已停止")
        self.assertTrue(records[-1]["path"].endswith(".txt"))
        reopened = Index(self.database)
        with patch.object(atlas_index, "analyze", wraps=fake_analyze) as analyzer:
            reopened.scan()
            self.assertEqual(analyzer.call_count, 5)
        self.assertEqual(len(reopened.events()), 8)
        self.assertEqual(len(reopened.updates(delta["cursor"])["rows"]), 5)
        self.assertTrue(all(r["sha256"] for r in reopened.files()))

    def test_cancel_listing_preserves_unvisited_paths(self):
        self.write("one/a.txt", "abc")
        self.write("two/b.txt", "def")
        self.index.scan()
        stop = threading.Event()
        self.index.scan(lambda p: stop.set() if p["path"].endswith(("one", "two")) else None, stop)
        self.assertEqual(len(self.index.files()), 4)
        self.assertFalse(any(x["status"] == "missing" for x in self.index.files()))

    def test_image_reuse_preserves_filename_evidence(self):
        self.write("ChatGPT_Image_a.png", "same")
        self.write("other.png", "same")
        with patch("atlas_analyze._recognize", return_value=("样本", ["含文字"])) as recognize:
            self.index.scan()
            self.assertEqual(recognize.call_count, 1)
            self.assertEqual(len(self.index.search("样本")), 2)
            self.assertEqual(sum(bool(r["ai"]) for r in self.index.files()), 1)

    def test_inventory_reads_while_analysis_is_in_progress(self):
        path = self.write("pending.txt", "ready")
        started, proceed = threading.Event(), threading.Event()

        def slow_analyze(current):
            started.set()
            if not proceed.wait(5):
                raise RuntimeError("test did not release analysis")
            return fake_analyze(current)

        with patch.object(atlas_index, "analyze", slow_analyze), ThreadPoolExecutor(2) as executor:
            scan = executor.submit(self.index.scan)
            try:
                self.assertTrue(started.wait(5))
                pending, = executor.submit(self.index.files).result(2)
                self.assertEqual(pending["path"], str(path))
                self.assertEqual(pending["size"], 5)
                self.assertEqual(pending["sha256"], "")
            finally:
                proceed.set()
            self.assertEqual(scan.result(5)["new"], 1)
        self.assertEqual(self.index.files()[0]["path"], str(path))


if __name__ == "__main__":
    unittest.main()
