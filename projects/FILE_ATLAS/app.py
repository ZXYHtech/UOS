"""File Atlas. Local-only, single user, Python 3.9+."""
import argparse
import base64
import json
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from atlas_index import Index
from catalog import Catalog, owner
from projects import Projects
import atlas_actions as actions

HERE = Path(__file__).resolve().parent
DATA = Path(os.getenv("LOCALAPPDATA") or Path.home()) / ".file-atlas"
INTERVAL = 45


def pick():
    if sys.platform == "darwin":
        r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "文件图谱 · 选择本地目录")'],
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    if sys.platform.startswith("linux") and shutil.which("zenity"):
        return subprocess.run(["zenity", "--file-selection", "--directory"],
                              capture_output=True, text=True).stdout.strip()
    # Tk dialogs must run on the main thread of their own process.
    c = [sys.executable, "--pick"] if getattr(sys, "frozen", False) else [sys.executable, str(HERE / "app.py"), "--pick"]
    r = subprocess.run(c, capture_output=True, text=True, encoding="utf8")
    if r.returncode:
        raise RuntimeError("无法打开选择器，请手动输入本地绝对路径")
    return r.stdout.strip()


def local(raw):
    if not raw or raw.startswith(("\\\\", "//")) or not Path(raw).is_absolute():
        raise ValueError("请填写本机目录的绝对路径")
    p = actions._absolute(raw)
    if not p.is_dir() or p.is_symlink() or p.resolve() != p:
        raise ValueError("目录不存在，或为符号链接")
    return p.resolve()


def open_file(p):
    if not p.is_file() or p.is_symlink() or p.suffix.lower() not in {
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic", ".pdf",
        ".txt", ".md", ".csv", ".docx", ".xlsx", ".pptx", ".mp4", ".mov", ".mp3", ".wav"}:
        raise ValueError("此格式仅允许预览或复制路径")
    if sys.platform == "win32":
        os.startfile(str(p))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)])


class Library:
    def __init__(self, folder):
        self.folder = folder.resolve()
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.index = Index(str(self.folder / "index.db"))
        self.catalog = Catalog(self.index)
        self.catalog.sync()
        self.projects = Projects(self.catalog)
        self.lock = threading.Lock()
        self.busy = ""
        self.version = 1
        self.last = 0
        self.error = ""
        self.result = ""
        self.paused = False
        self.cancel = threading.Event()
        self.progress = {}
        self.scanning = False
        self.receipts = {}
        self.stop = threading.Event()
        self.favorites = self.folder / "favorites.json"
        self.stars = set(json.loads(self.favorites.read_text())) if self.favorites.exists() else set()

    def background(self, label, fn):
        if not self.lock.acquire(False):
            raise ValueError("正在执行其他任务，请稍后再试")
        self.progress = {}
        self.cancel.clear()
        self.busy = label
        self.scanning = not fn
        self.error = ""
        if fn:
            self.result = ""
        def worker():
            try:
                if fn:
                    self.result = fn() or ""
                self.scanning = True
                self.busy = "扫描中" if fn else label
                last_refresh = 0
                last_catalog = time.monotonic()
                def report(progress):
                    nonlocal last_refresh, last_catalog
                    self.progress = progress
                    now = time.monotonic()
                    if progress["saved"] or progress["done"]:
                        if not last_refresh or now - last_catalog >= 20 or progress["phase"]=="内容索引":
                            self.catalog.sync()
                            last_catalog = now
                    if (progress["saved"] or progress["done"]) and now - last_refresh >= 4:
                        self.version += 1
                        last_refresh = now
                result = self.index.scan(report, self.cancel)
                self.busy = "本地归类中"
                self.catalog.sync()
                if not self.cancel.is_set():
                    self.busy = "自动导出检查"
                    self.catalog.export(self.cancel)
                if result.get("errors"):
                    self.error = "部分目录或文件无法读取：" + str(result["errors"])[:250]
            except Exception as exc:
                self.error = str(exc)[:400]
            finally:
                self.scanning = False
                self.last = time.time()
                self.version += 1
                self.busy = ""
                self.lock.release()
        threading.Thread(target=worker, daemon=False).start()

    def watch(self):
        while not self.stop.wait(2):
            if not self.paused and not self.busy and time.time() - self.last >= INTERVAL:
                if any(r["active"] for r in self.index.roots()):
                    try:
                        self.background("扫描中", None)
                    except ValueError:
                        pass

    def active(self, item):
        p = Path(item["path"])
        if item["status"] == "missing" or p.is_symlink() or p.resolve() != p:
            raise ValueError("文件已变化，请重新扫描")
        for r in self.index.roots():
            if r["active"] and r["id"] == item["root_id"] and Path(r["path"]) in p.parents:
                return p
        raise ValueError("文件不在监测范围内")

    def trash(self):
        parents = set()
        roots = self._active_roots
        with self.index._connect() as db:
            paths = [r[0] for r in db.execute("SELECT path FROM files WHERE status='missing'")]
        for path in paths:
            try:
                p = Path(path)
                if p.parent.resolve() == p.parent and any(p.is_relative_to(r) for r in roots):
                    parents.add(str(p.parent))
            except OSError:
                continue
        entries = actions.trashed(sorted(parents))
        self.receipts = {x["receipt"]: x for x in entries}
        return entries

    @property
    def _active_roots(self):
        return [Path(r["path"]) for r in self.index.roots() if r["active"]]

    def call(self, d):
        op = d["op"]
        db = self.index
        if op == "status":
            progress = self.progress.copy()
            if progress:
                now = progress.get("finished", time.monotonic())
                progress.update(elapsed=int(now-progress["started"]), idle=int(now-progress["touched"]),
                                seconds=round(now-progress.get("phase_start", now), 2))
            return dict(catalog=self.catalog.rev, scanning=self.scanning, stopping=self.cancel.is_set() and self.scanning,
                        progress=progress, busy=self.busy, last=self.last, version=self.version, error=self.error,
                        result=self.result, paused=self.paused)
        if op == "projects":
            return self.projects.get(d)
        if op == "launch":
            return self.projects.launch(self,d)
        if op == "page":
            return self.catalog.page(d,self.stars)
        if op == "graph":
            with db._connect() as conn:
                return self.catalog.graph(conn,d)
        if op == "items":
            with db._connect() as conn:
                return self.catalog.items(conn,d["ids"])
        if op == "policy":
            if self.busy:
                raise ValueError("请等本轮完成或先停止扫描")
            method=d["method"]
            self.catalog.policy(method,str(local(d["target"])) if method else "")
            self.version+=1
            if method:
                self.background("扫描中",None)
            return True
        if op == "stop_scan":
            if self.scanning:
                self.paused = True
                self.cancel.set()
            return True
        if op == "updates":
            return dict(db.updates(float(d.get("since", 0))), roots=db.roots(), stars=list(self.stars))
        if op == "matches":
            return db.matches(d["q"])
        if op == "list":
            rows = db.search(d["q"]) if d.get("q") else db.files()
            return dict(rows=rows, roots=db.roots(), stars=list(self.stars))
        if op == "events":
            return db.events(200, int(d.get("offset", 0)))
        if op == "pick":
            return pick()
        if op == "pause":
            self.paused = not self.paused
            return self.paused
        if op == "detail":
            item = dict(db.get(int(d["id"])))
            with db._connect() as conn:
                info = self.catalog.items(conn,[item["id"]])
                item["group_size"]=info[0]["n"] if info else 0
                item["bucket"]=info[0]["bucket"] if info else ""
                item["copies"]=[dict(r) for r in conn.execute(
                    "SELECT id,path FROM catalog WHERE sha=? AND sha!='' AND id!=? LIMIT 50",
                    (item["sha256"],item["id"]))]
            item["text"] = item.get("text", "")[:16000]
            if item["kind"] == "image" and item["status"] != "missing":
                try:
                    p = self.active(item)
                    mime = mimetypes.guess_type(p.name)[0]
                    if mime in ("image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp") and p.stat().st_size < 16000000:
                        item["image"] = "data:" + mime + ";base64," + base64.b64encode(p.read_bytes()).decode()
                except (ValueError, OSError):
                    pass
            return item
        if op == "open":
            open_file(self.active(db.get(int(d["id"]))))
            return True
        if op == "favorite":
            file_id = int(d["id"])
            self.stars.symmetric_difference_update({file_id})
            self.favorites.write_text(json.dumps(list(self.stars)))
            self.version += 1
            return True
        if op == "trashlist":
            return self.trash()
        if self.busy:
            raise ValueError("请先等待当前操作完成")
        if op == "restore":
            self.trash()
            if d["receipt"] not in self.receipts:
                raise ValueError("找不到可恢复记录")
            self.background("恢复中", lambda: "已恢复 " + str(actions.restore(d["receipt"])))
        elif op == "add":
            p = local(d["path"])
            if self.folder == p or self.folder in p.parents or (p in self.folder.parents and self.folder.name != ".file-atlas"):
                raise ValueError("不能监测程序数据目录")
            if any(p == other or p in other.parents or other in p.parents for other in self._active_roots):
                raise ValueError("与现有监测目录重叠，请先停止原目录的监测")
            db.add_root(str(p))
            self.background("首次扫描", None)
        elif op == "remove":
            db.remove_root(int(d["id"]))
            self.catalog.sync()
            self.version += 1
        elif op == "scan":
            self.background("扫描中", None)
        elif op == "process":
            method = d["method"]
            if method not in ("organize", "backup", "zip", "dedupe", "trash", "mark"):
                raise ValueError("未知操作")
            items = [db.get(i) for i in dict.fromkeys(map(int, d["ids"]))]
            if not items or d.get("confirm") is not True:
                raise ValueError("请先确认选中的文件")
            destination = str(local(d["destination"])) if method in ("organize", "backup", "zip") else ""
            for item in items:
                self.active(item)
                if method=="dedupe" and owner(item["path"])[1]=="项目依赖":
                    raise ValueError("包含项目依赖，已阻止去重。请在所属工程中管理环境。")
                if d.get("expected") is not None and d["expected"].get(str(item["id"])) != item["sha256"]:
                    raise ValueError("文件已变化，请重新预览")
                if item["kind"] != "folder" and not item["sha256"] and method != "mark":
                    raise ValueError("所选文件尚未完成校验，请继续扫描")
                if item["kind"] == "folder" and method != "mark":
                    raise ValueError("仅可对文件执行此操作")
            def process():
                result = actions.execute(method, items, destination) if method != "mark" else {}
                for item in items:
                    if method not in ("dedupe", "trash"):
                        db.mark(item["id"], "processed", method)
                return result.get("message", "已标记处理")
            self.background("处理中", process)
        else:
            raise ValueError("未知请求")
        return True


def instance(folder, browser=True):
    """Hold one OS lock per catalog. Subsequent launches reuse the existing window URL."""
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    handle = (folder / "session.lock").open("a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        import re
        with handle:
            for _ in range(80):
                handle.seek(1)
                url = handle.read(256).decode("ascii","ignore")
                if re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/#[\w-]+",url):
                    if browser:
                        webbrowser.open(url)
                    print("文件图谱已在运行")
                    return None
                time.sleep(.1)
        print("文件图谱正在启动")
        return None
    handle.truncate(0)
    handle.write(b" ")
    handle.flush()
    return handle


def serve(lib, browser=True, handle=None):
    token = secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, data, mime="application/json", status=200):
            if not isinstance(data, bytes):
                data = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf8", "backslashreplace")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self' data:; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/favicon.ico":
                return self.respond(b"", status=204)
            files = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                     "/map.js": ("map.js", "text/javascript"), "/map.css": ("map.css", "text/css"),
                     "/projects.js": ("projects.js", "text/javascript"), "/projects.css": ("projects.css","text/css"),
                     "/style.css": ("style.css", "text/css")}
            if self.headers.get("Host") != host or self.path not in files:
                return self.respond({}, status=404)
            file, mime = files[self.path]
            self.respond((HERE / file).read_bytes(), mime)

        def do_POST(self):
            if (self.path != "/api" or self.headers.get("Host") != host or
                self.headers.get("Origin") != origin or self.headers.get("X-Atlas") != token):
                return self.respond({}, status=403)
            try:
                n = int(self.headers["Content-Length"])
                if not 0 < n <= 1048576:
                    raise ValueError("请求过长")
                data = json.loads(self.rfile.read(n))
                if data["op"] == "exit" and not lib.busy:
                    lib.stop.set()
                    threading.Thread(target=server.shutdown, daemon=True).start()
                    result = True
                else:
                    if data["op"] == "process" and not data.get("expected"):
                        raise ValueError("请从最新预览确认操作")
                    result = lib.call(data)
                self.respond({"data": result})
            except Exception as exc:
                self.respond({"error": str(exc)[:400]}, status=400)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host = "127.0.0.1:" + str(server.server_port)
    origin = "http://" + host
    url = origin + "/#" + token
    threading.Thread(target=lib.watch, daemon=True).start()
    print("File Atlas  |  " + url, flush=True)
    if handle:
        handle.write(url.encode("ascii"))
        handle.flush()
    if browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        lib.stop.set()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--pick", action="store_true")
    args = parser.parse_args()
    if args.pick:
        from tkinter import Tk, filedialog
        ui = Tk()
        ui.withdraw()
        sys.stdout.buffer.write(filedialog.askdirectory().encode("utf8"))
        ui.destroy()
    else:
        session = instance(args.data, not args.no_browser)
        if session:
            with session:
                try:
                    serve(Library(args.data), not args.no_browser, session)
                finally:
                    session.truncate(0)
