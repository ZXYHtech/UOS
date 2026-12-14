"""Read-only bridge for macOS scans started before the progress UI was installed."""
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
DB = Path.home() / ".file-atlas" / "index.db"


def output(*args):
    return subprocess.run(args, capture_output=True, text=True, errors="replace").stdout.splitlines()


def find_app():
    for line in output("/bin/ps", "-axww", "-o", "pid=,command="):
        if line.endswith(" -B app.py"):
            pid = line.split()[0]
            if "n" + str(HERE) in output("/usr/sbin/lsof", "-a", "-d", "cwd", "-p", pid, "-Fn"):
                return pid


def status(pid):
    elapsed = output("/bin/ps", "-p", pid, "-o", "etime=")
    if not elapsed:
        return None
    helper = str(HERE / "AtlasVision") + " "
    for line in output("/bin/ps", "-axww", "-o", "ppid=,command="):
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[0] == pid and parts[1].startswith(helper):
            path = parts[1][len(helper):]
            return elapsed[0].strip(), "".join(c if c.isprintable() else " " for c in path)
    return elapsed[0].strip(), ""


def watch():
    pid = find_app()
    if not pid:
        print("未找到从此目录启动的旧版应用。新版可直接在页面查看进度。")
        return
    last = "暂未捕获图片路径"
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as db:
        while True:
            state = status(pid)
            if state is None:
                print("原服务已退出。")
                return
            elapsed, path = state
            if path:
                last = time.strftime("%H:%M:%S") + "  " + path
            row = db.execute("SELECT 1 FROM files LIMIT 1").fetchone()
            print("\033[2J\033[H文件图谱  ·  旧版扫描观察   " + time.strftime("%H:%M:%S"))
            print("服务运行时间", elapsed)
            print("数据库已有记录，请回应用查看扫描状态。" if row else "首次索引尚未写入数据库。")
            print("正在识别图片" if path else "最近捕获的图片（其他步骤在旧版中不可见）")
            print(last, "\n\n每 2 秒更新 · 按 Ctrl+C 关闭观察，不会停止扫描。", flush=True)
            if "--once" in sys.argv:
                return
            time.sleep(2)


if __name__ == "__main__":
    try:
        watch()
    except KeyboardInterrupt:
        pass
