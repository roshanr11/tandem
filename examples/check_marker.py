"""Check the installed extension against public sample data, without a desktop."""

import asyncio
import sys
from dataclasses import replace
from pathlib import Path

from aftertouch import config, probe
from aftertouch.menus import MenuQuery, command_path
from aftertouch.types import Op, Rect


async def main(path: Path) -> None:
    profile = config.load(path)
    assert profile.settings().local_only
    planner = profile.planner.create()
    try:
        assert planner.capabilities.name == "marker" and planner.capabilities.local
        # The separate menu vocabulary must also ship in the installed wheel.
        select_all = command_path(("Edit", "Select All"))
        assert select_all and MenuQuery("select everything").matches((select_all,)) == (select_all,)
        sample = probe.sample()
        controls = sample.frame.controls
        warmth = controls[0]
        assert warmth.name == "Warmth"
        for words, visible, expected in (
            ("Show me Warmth", controls, "Warmth"),
            ("Show me saturation.", controls, "Saturation"),
            ("Show me Depth", controls, ""),
            ("Raise exposure by one", controls, ""),
            ("Show me Warmth", (*controls, warmth), ""),
            ("Show me Warmth", (replace(warmth, enabled=False),), ""),
            ("Show me Warmth", (replace(warmth, rect=Rect(500, 20, 30, 30)),), ""),
        ):
            request = replace(
                sample, instruction=words, frame=replace(sample.frame, controls=visible)
            )
            response = await planner.propose(request)
            assert response.op == (Op.ANNOTATE if expected else Op.ASK)
            assert response.target == expected
        print("Marker returned 2 correct hints and 5 questions. No desktop connected.")
    finally:
        await planner.close()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Keep assertions enabled for this check.")
    asyncio.run(main(Path(sys.argv[1])))
