"""Independent audit of Wayfinder document and actual input effects."""

import argparse
import json
from pathlib import Path


def score(document: Path, audit: Path, task: str, amount: int):
    fields = json.loads(document.read_text())
    log = [json.loads(line) for line in audit.read_text().splitlines()]
    counts = {}
    for e in log:
        k = e["kind"]
        counts[k] = counts.get(k, 0) + 1
    first = log[0]
    target = first["destination"] if task == "drag" else first["origin"]
    checks = {
        "exact_position": [fields["x"], fields["y"]] == target
        and fields["arrived"] == (task == "drag"),
        "exact_size": fields["size"] == (amount if task == "slider" else 0),
        "guide_state": fields["guides"] == (task == "hover"),
        "one_drop": counts.get("place", 0) == int(task == "drag"),
        "one_menu": counts.get("guides", 0) == int(task == "hover")
        and counts.get("activate", 0) == int(task == "hover"),
        "reveal": bool(counts.get("reveal")) == (task == "hover"),
        "no_secondary": not any(e.get("button", 0) not in (0, 1) for e in log),
        "released": counts.get("MouseButtonPress", 0) == counts.get("MouseButtonRelease", 0),
    }
    changes = [e for e in log if e["kind"] in ("place", "guides", "size")]
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "counts": counts,
        "final": fields,
        "changes": len(changes),
        "reveal_ns": next((e["ns"] for e in log if e["kind"] == "reveal"), None),
        "transition_ns": next(
            (e["ns"] for e in log if e["kind"] in ("relayout", "vanished")), None
        ),
        "effect_ns": changes[-1]["ns"] if changes else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("document", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("task", choices=("drag", "hover", "slider"))
    parser.add_argument("amount", type=int)
    args = parser.parse_args()
    print(json.dumps(score(**vars(args))))
