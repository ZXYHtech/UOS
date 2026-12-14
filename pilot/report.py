"""Aggregate comparable runs, including every failed attempt in cost per acceptance."""
import argparse
from pathlib import Path
import json
import usage
import policy


def compare(paths):
    groups = {}
    seen = set()
    for root in paths:
        state = json.loads((root / "state.json").read_text())
        if state["uid"] in seen:
            continue
        seen.add(state["uid"])
        goal = json.loads((root / "goal.json").read_text())
        key = policy.fingerprint([goal.get("family") or state["contract"], goal.get("rubric_version", 1),
                                  goal.get("grader", "model"), goal["threshold"], state["roster"]])
        group = groups.setdefault(key, dict(family=goal.get("family"), runs=0, accepted=0,
                                            known_tokens=0, unknown_calls=0, steps={}, hotspots=[]))
        totals = usage.summary(state)
        group["runs"] += 1
        group["accepted"] += int(state["status"] == "ACCEPTED" and (root / "accepted.txt").is_file())
        group["known_tokens"] += totals["known_tokens"]
        group["unknown_calls"] += totals["unknown_calls"]
        group["hotspots"].extend([dict(run=root.name, step=k) for k in totals["hotspots"]])
        for k, counts in totals["by_step"].items():
            row = group["steps"].setdefault(k, {})
            for name, count in counts.items():
                row[name] = row.get(name, 0) + count
        group["tokens_per_acceptance"] = (round(group["known_tokens"] / group["accepted"], 2)
                                          if group["accepted"] and not group["unknown_calls"] else None)
    return groups


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs", nargs="+", type=Path)
    print(json.dumps(compare(p.parse_args().runs), indent=2, ensure_ascii=False))
