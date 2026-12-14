"""Print or run a macOS LaunchAgent definition for a single bounded project."""
import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("print", "install", "remove"))
    p.add_argument("goal", type=Path)
    p.add_argument("--roster", type=Path, required=True)
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--seed", type=Path)
    p.add_argument("--seconds", type=int, default=300)
    args = p.parse_args()
    root = args.run_dir.resolve()
    if args.seconds < 60:
        p.error("minimum interval 60 seconds")
    key = hashlib.sha256(str(root).encode()).hexdigest()[:12]
    label = "local.uos.pilot." + key
    path = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    domain = "gui/" + str(os.getuid())
    cmd = [sys.executable, "-B", str(HERE / "run.py"), str(args.goal.resolve()),
           "--roster", str(args.roster.resolve()), "--run-dir", str(root), "--once"]
    if args.seed:
        cmd += ["--seed", str(args.seed.resolve())]
    dirs = ["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin"]
    if shutil.which("codex"):
        dirs.insert(0, str(Path(shutil.which("codex")).parent))
    config = dict(Label=label, ProgramArguments=cmd, StartInterval=args.seconds,
                  RunAtLoad=True, EnvironmentVariables={"PATH": ":".join(dirs)},
                  StandardOutPath=str(root / "service.log"), StandardErrorPath=str(root / "errors.log"))
    if args.action == "print":
        print(plistlib.dumps(config).decode())
    elif args.action == "install":
        if not args.goal.is_file() or not args.roster.is_file():
            p.error("missing input")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            plistlib.dump(config, f)
        subprocess.run(["launchctl", "bootstrap", domain, str(path)], check=True)
        print(label)
    else:
        if path.is_symlink() or plistlib.loads(path.read_bytes()).get("ProgramArguments") != cmd:
            p.error("service definition mismatch")
        current = subprocess.run(["launchctl", "print", domain + "/" + label], capture_output=True)
        if current.returncode == 0:
            subprocess.run(["launchctl", "bootout", domain + "/" + label], check=True)
        path.unlink()
        print("Removed", path)


if __name__ == "__main__":
    main()
