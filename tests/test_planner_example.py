"""Exercise extension discovery before granting a planner any host resources."""

from dataclasses import replace
from pathlib import Path

import pytest

from aftertouch import config, probe
from aftertouch.types import Op, Refused, Role
from examples.marker.tandem_marker import Marker

PROFILE = Path(__file__).resolve().parents[1] / "examples/marker/profile.toml"


@pytest.mark.parametrize("count", [0, 1, 2])
def test_exactly_one_planner_can_own_the_name(monkeypatch, count):
    profile = config.load(PROFILE)
    assert profile.settings().local_only
    loaded = []

    class Entry:
        def load(self):
            loaded.append(self)
            return Marker

    def installed(*, group, name):
        assert group == "aftertouch.planners" and name == "marker"
        return [Entry() for _ in range(count)]

    monkeypatch.setattr(config.importlib.metadata, "entry_points", installed)
    if count == 1:
        planner = profile.planner.create()
        assert planner.profile is profile.planner and len(loaded) == 1
    else:
        with pytest.raises(Refused):
            profile.planner.create()
        assert loaded == []


@pytest.mark.parametrize("case", ["plain", "missing", "edit", "disabled", "duplicate", "sensitive"])
async def test_example_only_highlights_one_clear_named_slider(case):
    marker = Marker(config.load(PROFILE).planner)
    request = probe.sample()
    field = request.frame.controls[0]
    visible = {
        "missing": (),
        "disabled": (replace(field, enabled=False),),
        "duplicate": (field, replace(field, role=Role.BUTTON)),
        "sensitive": (replace(field, name="Password"),),
    }.get(case, (field,))
    words = {"edit": "Raise warmth by one", "sensitive": "Show me password"}.get(
        case, "Show me WARMTH?"
    )
    result = await marker.propose(
        replace(request, instruction=words, frame=replace(request.frame, controls=visible))
    )
    assert result.op == (Op.ANNOTATE if case == "plain" else Op.ASK)
    assert result.target == ("Warmth" if case == "plain" else "")
    await marker.close()
