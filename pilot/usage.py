"""Token totals include cached input once. Never infer missing provider counts."""
import json


def normalize(u):
    if not isinstance(u, dict):
        return None
    i = u.get("input_tokens", u.get("prompt_tokens"))
    o = u.get("output_tokens", u.get("completion_tokens"))
    c = u.get("cached_input_tokens", u.get("prompt_cache_hit_tokens",
              (u.get("prompt_tokens_details") or {}).get("cached_tokens")))
    if not all(type(x) is int and x >= 0 for x in (i, o)):
        return None
    return dict(input=i, output=o, cached_input=c if type(c) is int and 0 <= c <= i else None,
                total=i + o)


def codex(stream):
    stream.seek(0)
    turns = []
    for line in stream:
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if isinstance(event, dict) and event.get("type") == "turn.completed":
            turns.append(normalize(event.get("usage")))
    if not turns or None in turns:
        return None
    return {k: sum(t[k] for t in turns) if all(t[k] is not None for t in turns) else None
            for k in turns[0]}


def summary(state):
    rows = {}
    for event in state["history"]:
        if event.get("driver") == "exact":
            continue
        key = "/".join([event["phase"], event["agent"], event.get("model", "default")])
        row = rows.setdefault(key, dict(calls=0, unknown=0, known_tokens=0, retry_tokens=0,
                                         input_tokens=0, output_tokens=0, known_cached_input=0,
                                         rework_tokens=0, failed_calls=0, repeat_prompt=0))
        row["calls"] += 1
        row["failed_calls"] += int(event["outcome"] in ("error", "interrupted"))
        row["repeat_prompt"] += int(event.get("repeat_prompt", False))
        tokens = event.get("usage")
        if tokens is None:
            row["unknown"] += 1
            continue
        row["known_tokens"] += tokens["total"]
        row["input_tokens"] += tokens.get("input", 0)
        row["output_tokens"] += tokens.get("output", 0)
        row["known_cached_input"] += tokens.get("cached_input") or 0
        if event.get("retry"):
            row["retry_tokens"] += tokens["total"]
        elif event.get("rework"):
            row["rework_tokens"] += tokens["total"]
    return dict(by_step=rows, known_tokens=sum(r["known_tokens"] for r in rows.values()),
                unknown_calls=sum(r["unknown"] for r in rows.values()),
                hotspots=[key for key, r in rows.items() if r["repeat_prompt"] or r["calls"] >= 3])
