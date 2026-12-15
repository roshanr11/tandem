"""External scoring from the game journal, the X server and a post-handoff picture."""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

from PIL import Image

STEP = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def distances(beacon, rocks):
    """Count moves remaining by spreading a wave from the beacon."""
    distance = {beacon: 0}
    for turn in range(1, 70):
        ring = set()
        for (x, y), steps in distance.items():
            if steps == turn - 1:
                ring.update(((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)))
        available = {p for p in ring - rocks - distance.keys() if 0 <= p[0] < 10 and 0 <= p[1] < 7}
        if not available:
            return distance
        distance.update(dict.fromkeys(available, turn))
    return distance


def arrived(screen, goal):
    """Verify the gold and cream sprite interiors in the expected square."""
    # Use the full visible window. Infer the cell size from its two colored
    # corners, independently of the control supplied to the planner.
    border = (67, 135, 145)
    pixels = screen.load()
    w, h = screen.size
    corner = next(
        (
            (x, y)
            for y in range(60, min(h, 140))
            for x in range(min(w, 88))
            if pixels[x, y] == border
        ),
        None,
    )
    if not corner:
        return False
    x, y = corner
    side = (w - x * 2 - 4) // 10
    if not 50 <= side <= 90:
        return False
    i, j = goal
    u, v = x + 2 + i * side, y + 2 + j * side
    patch = screen.crop((u, v, u + side, v + side))
    colors = {color: n for n, color in patch.getcolors(10000) or ()}
    return (
        colors.get((249, 255, 240), 0) > 60
        and colors.get((255, 202, 80), 0) > 60
        and colors.get((255, 120, 106), 0) > 28
    )


def score(journal, expected, picture):
    first, *moves = journal
    goal = tuple(first["goal"])
    rocks = set(map(tuple, first["reefs"]))
    dist = distances(goal, rocks)
    pos = tuple(first["boat"])
    start = pos
    path = [start]
    keys = []
    correct = True
    times = [first["ns"]]
    for m in moves:
        key = m["key"]
        keys.append(key)
        dx, dy = STEP[key]
        next_pos = (pos[0] + dx, pos[1] + dy)
        correct &= (
            m["event"] == "move"
            and tuple(m["boat"]) == next_pos
            and next_pos in dist
            and m["ns"] >= times[-1]
        )
        pos = tuple(m["boat"])
        times.append(m["ns"])
        path.append(pos)
    turn = expected["turn"]
    correction = turn + 3
    count = len(keys) - 2
    manual = expected["manual"]
    events = [(e["event"], e["direction"]) for e in expected["events"]]
    enough = count >= correction
    checks = dict(
        controls=correct and first["event"] == "start",
        keys=events == [(event, key) for key in keys for event in ("key", "release")],
        opening=enough and keys[:2] == expected["initial"] and path[2] == start,
        correction=(
            enough
            and keys[correction - 1] == expected["reverse"]
            and path[correction] == path[correction - 2]
            and times[correction - 1] <= expected["correction_ns"] < times[correction]
        ),
        arrival=(
            enough
            and pos == goal
            and path[-3] == goal
            and goal not in path[:-3]
            and arrived(picture, goal)
        ),
        handoff=(
            enough and keys[-2:] == manual and times[-3] <= expected["handoff_ns"] < times[-2]
        ),
    )
    optimal = enough and count == dist[start] + 4
    # The shorter period takes effect on the next unscheduled wait.
    gaps = [(b - a) / 1e6 for a, b in itertools.pairwise(times[3 : 3 + turn])]
    return dict(
        exact=all(checks.values()),
        checks=checks,
        efficient=optimal,
        moves=count,
        shortest=dist[start],
        slow_ms=gaps[:2],
        faster_ms=gaps[2:],
        inputs=len(events),
        correction_ms=(times[correction] - expected["correction_ns"]) / 1e6 if enough else None,
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    journal = [json.loads(line) for line in (root / "play.jsonl").read_text().splitlines()]
    with Image.open(root / "final.png") as screen:
        print(json.dumps(score(journal, json.load(sys.stdin), screen)))
