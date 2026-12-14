"""Export one existing UOS task to stdout. Never grants authority to publish."""
import argparse
import csv
import json
from pathlib import Path
import re


def export(repo, project, task):
    if not all(re.fullmatch(r"[A-Za-z0-9_-]+", part) for part in (project, task)):
        raise ValueError("invalid id")
    catalog = repo / "orchestration" / "projects" / project / "TASK_CATALOG.csv"
    catalog.resolve().relative_to(repo.resolve())
    with catalog.open(encoding="utf8", newline="") as f:
        row, = [r for r in csv.DictReader(f) if r["id"] == task and r["project_id"] == project]
    if not row["acceptance"].strip():
        raise ValueError("no acceptance criteria")
    return dict(goal=row["title"], criteria=[row["acceptance"]],
                context={"project": project, "task": task, "expected_output": row["output"],
                         "input_references_only": row["inputs"], "risk": row["risk_tier"]},
                tools=[s.strip() for s in re.split("[;,]", row["tool_requirements"]) if s.strip()],
                context_class=row["context_class"] or "S", min_tier=int(row["min_capability_tier"] or 1),
                review_tier=3, mode="auto", threshold=90, max_calls=8, max_reviews=3, timeout=180)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("project")
    p.add_argument("task")
    args = p.parse_args()
    print(json.dumps(export(args.repo, args.project, args.task), indent=2, ensure_ascii=False))
