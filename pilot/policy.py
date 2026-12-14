"""One local controller owns this ledger. No model may edit it."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import tempfile
import time

VERSION = 1
PASSES = 2


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def key(goal, name, agent):
    return fingerprint([VERSION, name, agent, "skip-plan", goal.get("family"), goal.get("risk"),
                        goal.get("grader", "model"), goal["threshold"],
                        goal["min_tier"], goal.get("context_class"), goal.get("tools", []),
                        goal.get("review_tier"), goal.get("rubric_version", 1)])


@contextmanager
def ledger(path):
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        book = json.loads(path.read_text()) if path.exists() else {}
        yield book
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            json.dump(book, f, sort_keys=True, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)


def apply(path, goal, name, agent, attempt):
    scope = key(goal, name, agent)
    with ledger(path) as book:
        record = book.setdefault(scope, {"wins": [], "events": {}, "version": 0})
        decision = dict(scope=scope, attempt=attempt, version=record["version"], route="guided",
                        successes=len(record["wins"]), reason="collect-evidence")
        if goal["mode"] != "auto" or not goal.get("family") or goal.get("risk") != "LOW":
            decision["reason"] = "policy"
        elif agent.get("request_skip") is not True:
            decision["reason"] = "not-requested"
        elif record.get("lease") not in (None, attempt) and record.get("until", 0) > time.time():
            decision["reason"] = "other-trial"
        elif len(record["wins"]) >= PASSES:
            decision.update(route="direct" if record.get("qualified") else "trial", reason="eligible")
            record["lease"] = attempt
            record["until"] = time.time() + 86400
        return decision


def settle(path, decision, evidence, passed, score, task):
    with ledger(path) as book:
        record = book[decision["scope"]]
        attempt = decision["attempt"]
        if attempt in record["events"]:
            return
        record["events"][attempt] = dict(passed=passed, score=score, task=task,
                                          route=decision["route"], artifact=evidence)
        authorized = record.get("lease") == attempt and record.get("until", 0) >= time.time()
        if record.get("lease") == attempt:
            del record["lease"]
        if not passed:
            record.update(wins=[], qualified=False, version=record["version"] + 1)
        elif decision["version"] == record["version"]:
            if decision["route"] == "trial" and authorized:
                record["qualified"] = True
            if task not in record["wins"]:
                record["wins"].append(task)
