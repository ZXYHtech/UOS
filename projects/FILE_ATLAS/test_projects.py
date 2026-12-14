import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import Library


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.root=self.base/"samples"
        self.root.mkdir()
        self.lib=Library(self.base/"data")
        self.rid=self.lib.index.add_root(self.root)

    def write(self,rel,body="sample"):
        p=self.root/rel
        p.parent.mkdir(exist_ok=True,parents=True)
        p.write_bytes(body if isinstance(body,bytes) else body.encode())
        return p

    def refresh(self):
        self.lib.index.scan()
        self.lib.catalog.sync()
        return self.lib.call(dict(op="projects"))

    def firmware(self):
        for base,ver in [("original","sw1.11"),("new","sw1.12")]:
            p=base+"/ABC135_Source/"
            self.write(p+"control.ioc")
            self.write(p+"README.md","# 文档\n版本 "+ver+"\nABC135 是基于 STM32F103CBTx 的控制板固件。\n## 主要功能\n- OLED 屏幕显示\n- 按键控制")
            self.write(p+"Drivers/hal.c")
            self.write(p+"Core/start.c")
            self.write(p+"Release/control.bin")
            self.write(p+"AGENTS.md")
        self.write("original/ABC135_项目文档/01_项目总览.md","ABC135\n"+chr(96)+"control/"+chr(96)+" | 桌面上位机")
        self.write("original/control/README.md","控制中心")
        self.write("original/control/app.py")
        self.write("original/firmware_updater/README.md","ABC135 升级工具")
        self.write("original/firmware_updater/updater.py")
        self.write("new/ABC135_Source/docs/变更与验证.md","尚未刷写设备，须验证。")

    def test_merge_and_evidence(self):
        self.firmware()
        found=self.refresh()
        card=next(c for c in found if c["title"]=="ABC135")
        self.assertEqual(len([c for c in found if c["title"]=="ABC135"]),1)
        d=self.lib.call(dict(op="projects",project=card["id"]))
        self.assertEqual(d["type"],"单片机固件")
        self.assertEqual(len(d["versions"]),2)
        self.assertEqual(set(l["role"] for l in d["links"]),{"配套资料","上位机","升级与烧录"})
        self.assertEqual(d["counts"]["项目源码"],2)
        self.assertEqual(d["counts"]["AI 协作"],2)
        self.assertNotIn("AI 源码线索",d["counts"])
        self.assertEqual(d["counts"]["编译依赖"],2)
        self.assertEqual(d["features"][0],"OLED 屏幕显示")
        self.assertTrue(d["progress"]["pending"])
        self.assertEqual(d["progress"]["total"],0)
        self.assertEqual(self.lib.call(dict(op="projects",project=d["id"],category="项目源码",query="start.c"))["total"],2)

    def test_status_and_refresh(self):
        self.write("demo/package.json")
        self.write("demo/index.html")
        self.write("demo/TODO.md","- [x] Implement\n- [ ] Verify")
        self.write("demo/node_modules/lib/package.json")
        self.write("demo/third_party/lib/package.json")
        one,=self.refresh()
        def status():
            return self.lib.call(dict(op="projects",project=one["id"]))["progress"]
        self.assertEqual(status()["done"],1)
        self.assertEqual(status()["total"],2)
        self.write("demo/TODO.md","- [x] Implement\n- [x] Verify")
        self.refresh()
        self.assertEqual(status()["done"],2)
        self.lib.call(dict(op="remove",id=self.rid))
        self.assertEqual(self.lib.call(dict(op="projects")),[])

    def test_launch_needs_confirmation_and_validated_entry(self):
        self.firmware()
        app="original/control/dist/Control.app/Contents/"
        self.write(app+"Info.plist",plistlib.dumps({"CFBundleExecutable":"control"}))
        entry=self.write(app+"MacOS/control",b"demo")
        self.write("original/control/dist/自动量产.app/Contents/MacOS/auto")
        with patch("projects.sys.platform","darwin"):
            project=next(x for x in self.refresh() if x["title"]=="ABC135")
            item,=self.lib.call(dict(op="projects",project=project["id"]))["launch"]
            req=dict(op="launch",project=project["id"],id=item["id"],expected=item["path"])
            with patch("projects.subprocess.Popen") as run:
                with self.assertRaises(ValueError):
                    self.lib.call(req)
                run.assert_not_called()
                self.lib.call(dict(req,confirm=True))
                run.assert_called_once_with(["open",item["path"]])
                entry.write_bytes(b"modified")
                with self.assertRaises(ValueError):
                    self.lib.call(dict(req,confirm=True))
                self.assertEqual(run.call_count,1)

    def test_separate_similar_names(self):
        self.write("work/AA100_Source/test.ioc")
        self.write("work/AA1000_Source/test.ioc")
        self.write("work/firmware_updater/README.md","AA1000 固件升级")
        self.write("work/firmware_updater/main.py")
        found=self.refresh()
        def links(name):
            key=next(x["id"] for x in found if x["title"]==name)
            return self.lib.call(dict(op="projects",project=key))["links"]
        self.assertEqual(links("AA100"),[])
        self.assertEqual(len(links("AA1000")),1)
