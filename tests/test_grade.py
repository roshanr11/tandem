"""No font files or private editor images needed to check the visual invariants."""

import pytest

from aftertouch.types import Rect, Refused

np = pytest.importorskip("numpy")
pytest.importorskip("PySide6")
pytest.importorskip("Xlib")

grade = pytest.importorskip("lab.grade")
bracket = pytest.importorskip("lab.gradescore").bracket
new_cut = pytest.importorskip("lab.grading").new_cut
BLUE, NEUTRAL, THUMB = grade.BLUE, grade.NEUTRAL, grade.THUMB
Meter, single_keyframe = grade.Meter, grade.single_keyframe


def test_diamond_inventory():
    y, x = np.indices((9, 832))
    bar = np.full((9, 832, 3), 38, dtype=np.uint8)
    bar[abs(y - 4) + abs(x - 9) <= 4] = 252
    single_keyframe(bar)
    for col in (9, 15, 300, 831):
        altered = bar.copy()
        altered[3, col] = 91
        with pytest.raises(Refused):
            single_keyframe(altered)
    with pytest.raises(Refused):
        single_keyframe(bar[:, 107:])


def test_sample_claim_needs_close_brackets_outside_capture():
    a = (10_000_000, 11_000_000, 1.15)
    b = (22_000_000, 23_000_000, 1.15)
    assert bracket([a, b], 15_000_000)["certain"]
    assert not bracket([a, b], 10_500_000)["certain"]
    assert not bracket([a, b], 23_000_000)["certain"]
    assert not bracket([a, (b[0], b[1], 1.2)], 15_000_000)["certain"]
    assert not bracket([a, (b[0], 100_000_000, 1.15)], 15_000_000)["certain"]


def test_project_destination_must_be_a_new_folder(tmp_path):
    new = tmp_path / "Aftertouch_1"
    new_cut(new)
    marker = new / "original"
    marker.touch()
    for name in (new, tmp_path / "a b", new / ".." / "cut", marker):
        with pytest.raises(Refused):
            new_cut(name)
    assert list(new.iterdir()) == [marker]


class FixedRead:
    """Test only the selection geometry independent of the font matcher."""

    advance = {"0.000": 33.5}

    def __init__(self, name):
        self.word = name

    def read(self, *args, **kw):
        return self.word, True


def test_complete_selection_and_active_thumb_before_typing():
    c = Meter("Exposure", Rect(0, 0, 500, 32), 55, 443, -3, 3, 1, False)
    pixels = np.full((32, 500, 3), 32, dtype=np.uint8)
    pixels[16, 55:242] = BLUE
    pixels[16, 242:256] = THUMB
    pixels[16, 256:443] = NEUTRAL
    pixels[9:24, 457:491] = (61, 174, 233)

    def read(data):
        return c.read(data, FixedRead("Exposure"), FixedRead("0.000"))

    assert read(pixels) == (0.0, True, True, None)
    for zone in (
        np.s_[9:24, 457:461],
        np.s_[9:24, 486:491],
        np.s_[11:14, 470:473],
        np.s_[16, 80:120],
    ):
        changed = pixels.copy()
        changed[zone] = 20
        with pytest.raises(Refused):
            read(changed)


def test_repaint_must_fit_inside_a_single_column_of_the_field():
    from PIL import Image, ImageDraw

    from aftertouch.desktop.x11 import caret_only

    a = Image.new("RGB", (280, 32))
    box = Rect(222, 1, 55, 30)
    assert not caret_only(a, a, box)
    for x, y, w, h, accepted in [
        (240, 6, 1, 14, True),
        (240, 6, 1, 11, False),
        (240, 6, 1, 19, False),
        (240, 6, 2, 14, False),
        (208, 6, 1, 14, False),
        (227, 0, 1, 15, False),
    ]:
        b = a.copy()
        ImageDraw.Draw(b).rectangle((x, y, x + w - 1, y + h - 1), fill="white")
        assert caret_only(a, b, box) == accepted


def test_only_practice_title_strips_a_dirty_marker():
    from aftertouch.desktop.atspi import document_title

    changed = "review */ 640x360 25.00fps — Kdenlive"
    assert document_title("kdenlive", changed) == "review / 640x360 25.00fps — Kdenlive"
    assert document_title("other", changed) == changed
    for title in (
        "my " + changed,
        changed + "2",
        changed.replace("25.", "24."),
        changed.replace(" *", "*"),
    ):
        assert document_title("kdenlive", title) == title


@pytest.mark.parametrize(
    "nominal,left,blue,gray,expected",
    [
        # Measured solid fill lengths before and after reopening the same clip.
        (611, 251, 129, 457, 1.10),
        (611, 246, 128, 456, 1.10),
        (611, 246, 134, 450, 1.15),
        (611, 246, 169, 415, 1.45),
        (611, 246, 99, 485, 0.85),
        (681, 448, 132, 530, 1.00),
        (681, 448, 139, 523, 1.05),
    ],
)
def test_dial_measures_visible_rail_after_reopening(nominal, left, blue, gray, expected):
    from lab.gradescore import _fill_value

    line = np.zeros((nominal + 48, 3), dtype=np.uint8)
    offset = 24 + left - {611: 251, 681: 448}[nominal]
    line[offset : offset + blue] = BLUE
    end = offset + blue + 19
    line[end : end + gray] = NEUTRAL
    assert _fill_value(line, nominal) == expected


def test_dial_rejects_ambiguous_or_interrupted_pixels():
    from lab.gradescore import _fill_value

    line = np.zeros((611 + 48, 3), dtype=np.uint8)
    assert _fill_value(line, 611) is None
    line[24:153] = BLUE
    line[172:629] = NEUTRAL
    assert _fill_value(line, 611) == 1.10
    for i in [10, 51, 151, 174, 254, 621, 641]:
        broken = line.copy()
        broken[i] = BLUE if i in (10, 641) else (0, 0, 0)
        assert _fill_value(broken, 611) is None
    for corrupt in [line[1:], np.roll(line, -18, axis=0), np.roll(line, 20, axis=0)]:
        assert _fill_value(corrupt, 611) is None
    line[153:155] = BLUE
    line[172:174] = 0
    assert _fill_value(line, 611) is None
