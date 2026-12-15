"""The pause benchmark uses only the initial movement and keeps misses."""

from benchmarks.pace import summary


def test_later_corrections_cannot_pad_the_measured_pause():
    def event(ms, kind, epoch=1):
        return {"ns": ms * 1_000_000, "kind": kind, "epoch": epoch, "data": {}}

    result = summary(
        [
            {
                "target_offset_ms": 200,
                "passed": False,
                "completed": True,
                "completion_ms": 2500,
                "cue_ns": 230_000_000,
                "brake": {"cue": 2, "after_cue": 3, "estimate": 3, "corrected": False},
                "document": {
                    "painted_at_cue": 2,
                    "settings": {"Saturation": 3},
                    "previews": [
                        {"property": "Saturation", "paint_ns": 231_000_000},
                        {"property": "Exposure", "paint_ns": 230_000_000},
                    ],
                },
                "trace": [
                    event(0, "dispatch"),
                    event(50, "step"),
                    event(225, "dispatch"),
                    event(260, "step"),
                    event(450, "brake", 2),
                    event(700, "dispatch", 3),
                ],
            },
            {"target_offset_ms": 205, "passed": False},
        ]
    )
    assert result["attempts"] == 2 and result["completed"] == 1
    assert result["exact"] == result["obsolete_dispatches"] == 0
    assert result["disagreeing_samples"] == 1 and len(result["failures"]) == 2
    assert result["failures"][0]["paint_minus_cue_ms"] == 1
    assert result["failures"][1]["shown"] is None
    assert result["step_to_dispatch_ms"] == {"n": 1, "minimum": 175, "p50": 175}
    assert result["dispatch_to_dispatch_ms"] == {"n": 1, "minimum": 225, "p50": 225}
