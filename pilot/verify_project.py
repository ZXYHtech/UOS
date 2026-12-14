"""Run trusted local multi-file Python projects without an LLM or a shell."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import time


def verify(root, minimum):
    files = sorted(p for p in root.iterdir() if p.is_file() and not p.is_symlink()
                   and p.suffix in {'.py', '.swift', '.js', '.css', '.html', '.sh', '.command', '.bat'})
    def hashes():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    before = hashes()
    start = time.monotonic()
    checks = []
    commands = [[sys.executable, "-B", "-m", "unittest", "discover", "-s", "."]]
    commands += [["node", "--check", str(p)] for p in files if p.suffix == ".js"]
    for i, command in enumerate(commands):
        run = subprocess.run(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=180, text=True, errors="replace")
        log = run.stdout
        check = dict(check="unittest" if not i else Path(command[-1]).name, passed=run.returncode == 0)
        if not i:
            match = re.search(r"Ran (\d+) tests? in ", log)
            check["tests"] = int(match[1]) if match else 0
            check["passed"] &= check["tests"] >= minimum and "skipped=" not in log
        if not check["passed"]:
            print(log[-2000:], file=sys.stderr)
        checks.append(check)
    return dict(platform=platform.system(), python=platform.python_version(), checks=checks,
                passed=all(c["passed"] for c in checks) and hashes() == before,
                sha256=before, elapsed=round(time.monotonic()-start, 2), verification_model_calls=0,
                verification_tokens=0, development_tokens=None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--min-tests", type=int, required=True)
    args = parser.parse_args()
    if args.min_tests < 1:
        parser.error("set a positive test minimum")
    result = verify(args.directory.resolve(strict=True), args.min_tests)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["passed"] else 1)
