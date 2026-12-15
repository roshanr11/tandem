"""Check each character, node, edge and a real manual edit following handoff."""

import json
import sys
from pathlib import Path


def score(doc, events, labels):
    source = ". ".join(labels) + "."
    edits = [e for e in events if e["kind"] == "typed"]
    old = edits[-2]
    new = labels.copy()
    revised = events[-1]
    # The driver appends a literal digit to the second node, then presses Return.
    new[1] = labels[1] + "2"
    checks = dict(
        all_characters=[e["source"] for e in edits[:-1]]
        == [source[:i] for i in range(len(source) + 1)],
        no_reset=all(e["kind"] != "reset" for e in events),
        before=[n["label"] for n in old["nodes"]] == labels and old["source"] == source,
        editable=all(n["editable"] for n in old["nodes"]),
        graph=old["edges"] == doc["edges"] == [[0, 1], [1, 2]],
        edited_node=revised["kind"] == "revised" and revised["node"] == 1,
        persisted=[n["label"] for n in doc["nodes"]] == new
        and doc["source"] == ". ".join(new) + ".",
    )
    return dict(passed=all(checks.values()), checks=checks, edits=len(edits) - 2)


if __name__ == "__main__":
    content = json.loads(Path(sys.argv[1]).read_text())
    events = [json.loads(row) for row in Path(sys.argv[2]).read_text().splitlines()]
    print(json.dumps(score(content, events, json.loads(sys.argv[3]))))
