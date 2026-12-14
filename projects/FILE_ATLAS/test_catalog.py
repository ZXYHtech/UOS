import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from app import Library


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.root=self.base/"root"
        self.root.mkdir()
        self.out=self.base/"out"
        self.out.mkdir()
        self.lib=Library(self.base/"config")
        self.root_id=self.lib.index.add_root(self.root)
        self.c=self.lib.catalog

    def write(self,name,data="same"):
        p=self.root/name
        p.parent.mkdir(exist_ok=True,parents=True)
        p.write_text(data,encoding="utf8")
        return p

    def scan(self):
        self.lib.index.scan()
        self.c.sync()

    def page(self,view,**kwargs):
        return self.lib.call(dict(op="page",view=view,**kwargs))

    def graph(self,**kwargs):
        return self.lib.call(dict(op="graph",**kwargs))

    def test_automatic_classification_and_deltas(self):
        p=self.write("A/采购.md","采购专用")
        self.write("B/node_modules/sub/main.js","js")
        self.scan()
        self.assertEqual(self.page("all")["counts"]["buckets"],{"业务资料":1,"依赖与缓存":1})
        self.assertEqual(self.page("new")["total"],0)
        row,=self.page("all",bucket="业务资料")["rows"]
        self.lib.index.mark(row["id"],"processed","mark")
        self.c.sync()
        self.assertEqual(self.page("processed")["total"],1)
        self.assertEqual(self.page("all",q="采购专用")["total"],1)
        self.write("root.md","hello")
        self.scan()
        self.assertEqual(self.page("processed")["total"],1)
        self.assertEqual(self.page("auto")["counts"]["auto"],3)
        self.assertEqual(p.read_text(encoding="utf8"),"采购专用")

    def test_overview_empty_direct_nested_and_group(self):
        self.write("a/b/c.txt")
        self.write("other.txt")
        (self.root/"empty").mkdir()
        self.scan()
        tree=self.page("overview")["overview"]["children"]
        self.assertEqual(sum(n["files"] for n in tree),2)
        self.assertEqual(len(tree),3)
        self.assertEqual(self.page("all",parent=str(self.root))["total"],1)
        self.assertEqual(self.page("overview",path=str(self.root/"a"))["overview"]["children"][0]["files"],1)
        group,=self.page("duplicate")["rows"]
        self.assertEqual(group["n"],2)
        self.assertEqual(self.page("all",sha=group["sha256"])["total"],2)
        (self.root/"other.txt").unlink()
        self.scan()
        self.assertEqual(self.page("duplicate")["total"],0)

    def test_paging_and_unabridged_graph(self):
        for n in range(143):
            self.write(f"project/{n}.txt",str(n))
        self.write("project/board.ioc")
        self.write("project/src/main.c","采购")
        self.scan()
        pages=[self.page("all",kind="document",page=n) for n in range(3)]
        self.assertEqual([len(p["rows"]) for p in pages],[60,60,23])
        self.assertEqual(len({r["id"] for p in pages for r in p["rows"]}),143)
        self.assertEqual(self.graph()["tags"]["TXT"],143)
        project,=self.graph(tag="采购")["projects"]
        self.assertEqual(project["count"],1)
        data=self.graph(project=project["path"])
        self.assertEqual(len(data["entries"]),144)
        self.assertEqual(data["folders"],{"src":1})
        self.assertEqual(self.graph(project=project["path"],parts=["src"])["entries"][0]["name"],"main.c")
        self.lib.call(dict(op="remove",id=self.root_id))
        self.assertEqual(self.page("overview")["counts"]["files"],0)

    def test_stale_reader_cannot_replace_new_summary(self):
        self.write("one.txt")
        self.scan()
        with self.lib.index._connect() as db:
            old_rev,old_cache=self.c.snapshot(db)
            self.write("two.txt")
            self.scan()
            self.assertEqual(self.c.summary(db,old_cache)["auto"],1)
            self.assertNotEqual(self.c.rev,old_rev)
        self.assertEqual(self.page("auto")["counts"]["auto"],2)

    def test_exports_incremental_non_destructive(self):
        self.write("x.txt")
        self.write("y.txt")
        self.scan()
        cancel=threading.Event()
        for mode in ("organize","backup","zip"):
            self.c.policy(mode,str(self.out))
            self.c.export(cancel)
            self.c.export(cancel)
        self.assertEqual(len(list(self.out.iterdir())),3)
        archive,=self.out.glob("*/files.zip")
        with ZipFile(archive) as z:
            self.assertEqual(len(z.namelist()),1)
        self.write("z.txt","unique")
        self.scan()
        self.c.export(cancel)
        self.assertEqual(len(list(self.out.iterdir())),4)
        self.assertEqual(len(list(self.root.iterdir())),3)
        for mode in ("trash","dedupe"):
            with self.assertRaises(ValueError):
                self.c.policy(mode,str(self.out))
        with self.assertRaises(ValueError):
            self.c.policy("backup",str(self.root))

    def test_focus_hides_noise_and_prefers_real_document(self):
        self.write("node_modules/sample.txt","采购")
        self.write("design/budget.txt","采购")
        self.write("design/budget2.txt","采购")
        self.write("design/temp.log","cached")
        self.scan()
        overview=self.page("overview",focused=True)["overview"]
        row,=overview["children"]
        self.assertEqual(row["files"],1)
        self.assertEqual(row["signals"]["采购"],1)
        self.assertEqual(row["path"],str(self.root/"design"))
        self.assertEqual(self.page("all",parent=row["path"],focused=True)["total"],1)
        self.assertEqual(self.page("all")["counts"]["files"],4)

    def test_dependency_comparison(self):
        self.write("one/.venv/lib/core")
        self.write("two/.venv-build/lib/core")
        self.write("two/.venv-build/extra","extra")
        self.scan()
        row,=self.page("duplicate")["rows"]
        group=self.page("all",sha=row["sha256"])
        self.assertEqual(group["comparison"]["dirs"][1]["different"],1)
        with self.assertRaisesRegex(ValueError,"依赖"):
            self.lib.call(dict(op="process",method="dedupe",confirm=True,ids=[x["id"] for x in group["rows"]]))

    def test_storage_limit(self):
        self.write("a.txt")
        self.scan()
        self.c.policy("zip",str(self.out))
        with patch("catalog.shutil.disk_usage") as usage:
            usage.return_value.free=1
            with self.assertRaises(ValueError):
                self.c.export(threading.Event())
        self.assertFalse(list(self.out.iterdir()))
