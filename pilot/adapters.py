"""Trusted launchers only. Project text never supplies commands, models or URLs."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import urllib.request
import usage


class Unavailable(Exception):
    pass


def available(agent):
    kind = agent["driver"]
    if kind == "codex":
        return bool(shutil.which("codex"))
    if kind == "deepseek":
        return bool(os.getenv("DEEPSEEK_API_KEY") and agent.get("model"))
    if kind == "cli":
        cmd = agent["argv"]
        return bool(cmd and isinstance(cmd, list) and os.path.isabs(cmd[0])
                    and os.access(cmd[0], os.X_OK))
    return False


def invoke(agent, prompt, timeout, event):
    kind = agent["driver"]
    if kind == "deepseek":
        body = json.dumps({"model": agent["model"], "stream": False,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request("https://api.deepseek.com/chat/completions", data=body,
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"]})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None
        with urllib.request.build_opener(NoRedirect).open(req, timeout=timeout) as response:
            result = json.loads(response.read(2000000))
            event["usage"] = usage.normalize(result.get("usage"))
            choice = result["choices"][0]
            if choice["finish_reason"] != "stop":
                raise Unavailable("incomplete DeepSeek response")
            return choice["message"]["content"]

    with tempfile.TemporaryDirectory(prefix="uos-agent-") as directory:
        answer = Path(directory) / "answer.txt"
        if kind == "codex":
            cmd = ["codex", "exec", "--json", "--ephemeral", "--ignore-user-config",
                   "--skip-git-repo-check", "--sandbox", "read-only", "-o", str(answer)]
            if agent.get("model"):
                cmd.extend(["--model", agent["model"]])
            cmd.append("-")
        elif kind == "cli":
            cmd = agent["argv"]
        else:
            raise ValueError("unsupported driver")
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "USER",
                                          "CODEX_HOME", "LC_ALL", "SystemRoot") if k in os.environ}
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=output, stderr=errors,
                                    cwd=directory, env=env, start_new_session=True)
            try:
                proc.communicate(prompt.encode(), timeout=timeout)
            except BaseException:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                raise
            finally:
                if kind == "codex":
                    event["usage"] = usage.codex(output)
            if proc.returncode:
                raise Unavailable(f"{kind} exit {proc.returncode}. Check login, model and network")
            if kind == "codex":
                return answer.read_text(encoding="utf-8")
            output.seek(0)
            return output.read(500000).decode()
