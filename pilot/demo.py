"""Offline deterministic fixture. Does not call a model or certify real content."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
GOOD = "收货先核对采购单、料号和数量。数量不符时先隔离并通知采购，不得直接入库。全部一致方可入库。"


def fixture(role):
    prompt = sys.stdin.read()
    if role == "plan":
        print("先写核对步骤，再检查异常处置。")
    if role == "write":
        print(GOOD if "缺少异常处置" in prompt else "核对采购单、料号和数量。")
    if role == "review":
        ok = GOOD in prompt
        print(json.dumps({"checks": [
            {"score": 99, "ok": True, "quote": "采购单", "why": "有收货核对"},
            {"score": 96 if ok else 10, "ok": ok, "quote": "隔离" if ok else "", "why": "检查异常处置"}],
            "feedback": "通过" if ok else "缺少异常处置", "lesson": "收货流程先检查异常分支"}))


def demo():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        roster = root / "demo.json"
        roster.write_text(json.dumps({r: {"driver": "cli", "tier": 3, "roles": [r],
                                           "argv": [sys.executable, str(HERE / "demo.py"), r]}
                                      for r in ("plan", "write", "review")}))
        cmd = [sys.executable, "-B", str(HERE / "run.py"), str(HERE / "goal.json"),
               "--roster", str(roster), "--run-dir", str(root / "run")]
        first = subprocess.run(cmd + ["--once"], capture_output=True)
        if first.returncode != 3:
            raise RuntimeError(first.stderr)
        subprocess.run(cmd, check=True)
        state = json.loads((root / "run/state.json").read_text())
        if [e["phase"] for e in state["history"]] != ["plan", "write", "review", "plan", "write", "review"]:
            raise RuntimeError("unexpected workflow")
        print("离线模拟通过，未调用真实模型。")
        print((root / "run/accepted.txt").read_text())


if __name__ == "__main__":
    if len(sys.argv) == 2:
        fixture(sys.argv[1])
    else:
        demo()
