"""Guard the evaluation protocol without requiring a decoder or a corpus."""

from __future__ import annotations

from aftertouch.timing import MS, Words
from benchmarks.recognition import classify
from benchmarks.replay import events


def heard(text, *, interval="a", rev=1, final=True, hold=True):
    return (Words(interval, rev, text, MS, rev * 100 * MS, final), hold)


def test_premature_stop_is_still_a_veto_but_revision_is_not_an_edit():
    recordings = [heard("stop", final=False), heard("raise saturation by one", rev=2)]
    counts, failures = classify(1, "test-clean", recordings, True)
    assert len(failures) == 1
    assert failures[0]["variant"] == "phrases+name"
    assert len(events(failures[0])) == 1
    for counter, position in counts.values():
        assert counter["unrequested_brake"] == 1
        assert counter["would_enable"] == 0
        assert position is None


def test_never_forgive_a_risk_in_a_second_interval():
    recordings = [heard("stop"), heard("raise saturation by one", interval="b")]
    counts, failures = classify(4, "stop", recordings, True)
    assert counts["phrases"][0]["would_enable"] == 1
    assert counts["name"][0]["would_enable"] == 0
    assert len(failures) == 1 and failures[0]["failure"] == "would_enable"
    assert "saturation" not in str(failures).lower()
    for counter, position in counts.values():
        assert position == 100 * MS
        assert counter["positive_stop"] == 1
        assert counter["unrequested_brake"] == 0
        assert counter["recordings"] == 1
        assert counter["intervals"] == 2


def test_missed_and_unheard_count_as_failures():
    for sample in ([], [heard("pause")], [heard("stock")]):
        counts, failures = classify(77, "stop", sample, False)
        assert len(failures) == 1 and failures[0]["failure"] == "missed_stop"
        assert events(failures[0])
        for counter, position in counts.values():
            assert position is None
            assert counter["positive_stop"] == 0
            assert counter["positive_energy"] == 0
            assert counter["positive"] == 1


def test_blank_and_nonfinal_words_cannot_become_eligible():
    records = [heard("", final=True), heard("raise saturation by one", interval="b", final=False)]
    counts, failures = classify(9, "right", records, True)
    assert not failures and counts["phrases"][0]["would_enable"] == 0


def test_revision_uncertainty_comparison_uses_identical_decoder_output():
    from dataclasses import replace

    missed = heard("[unk]", final=False)
    recovered, h = heard("reduce saturation", rev=2)
    counts, failures = classify(
        1, "test-clean", [missed, (replace(recovered, uncertain=True), h)], True
    )
    assert not failures
    phrases = counts["phrases"][0]
    assert phrases["with_uncertainty"] == 1
    assert phrases["without_uncertainty_memory"] == 1
    assert phrases["would_enable"] == 0
    assert counts["name"][0]["without_uncertainty_memory"] == 0
