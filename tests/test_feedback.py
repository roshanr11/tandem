"""Untrusted control names, suggestions and transcript text never auto-announce."""

import pytest

from aftertouch.steering import local_signal
from aftertouch.types import Mark, Rect, Surface
from lab.feedback import LOCATIONS, RECEIPTS, TRANSITIONS, receipt

window = Rect(-480, -20, 480, 300)
label = "Aftertouch resume now"
surface = Surface("secondary", 55, "1", "App", label, window)


def test_never_read_raw_or_retracted_labels():
    for status in ("Superseded", "listening", "ignored", label, "shown"):
        assert receipt(status) is None
    assert receipt("question", listening=True) is None
    assert receipt("held", listening=True) is None
    assert receipt("question")
    assert receipt("uncertain", listening=True) is None
    assert receipt("verified", listening=True) == "Result verified."
    mark = Mark(surface, window, label, provisional=True)
    assert receipt("shown", mark=mark, window=window) is None
    mark = Mark(surface, window.offset(-10, 0), label)
    assert receipt("shown", mark=mark, window=window) is None


@pytest.mark.parametrize("index", range(9))
def test_locations_without_names(index):
    row, col = divmod(index, 3)
    cue = Rect(window.x + 160 * col + 32, window.y + 100 * row, 60, 40)
    mark = Mark(surface, cue, label)
    assert receipt("shown", mark=mark, window=window) == f"Marker, {LOCATIONS[index]}."
    assert receipt("shown", mark=mark, window=window.offset(0, 10)) is None


def test_no_local_authority_or_movement_words():
    for text in (*RECEIPTS.values(), *TRANSITIONS.values(), *LOCATIONS):
        assert not local_signal(text, moving=True)
        assert "aftertouch" not in text.casefold()
