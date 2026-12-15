"""Exercise reply correlation without opening D-Bus or a display."""

import itertools
from types import SimpleNamespace

import pytest


class Bus:
    def __init__(self):
        self.outgoing_serial = itertools.count(20)
        self.pending = []
        self.max_seen = 0
        self.signal = True

    def send(self, message, serial):
        self.pending.append((serial, message))
        self.max_seen = max(len(self.pending), self.max_seen)

    def receive(self, timeout):
        from jeepney import HeaderFields, MessageType

        assert 0 < timeout <= 0.32
        if self.signal:
            self.signal = False
            return SimpleNamespace(
                header=SimpleNamespace(fields={}, message_type=MessageType.signal)
            )
        serial, body = self.pending.pop()
        if body == "lost":
            raise TimeoutError("No result")
        return SimpleNamespace(
            header=SimpleNamespace(
                fields={HeaderFields.reply_serial: serial}, message_type=MessageType.method_return
            ),
            body=(body,),
        )


def test_read_metadata_reordered_and_interleaved():
    pytest.importorskip("jeepney")
    from aftertouch.desktop.atspi import Accessibility

    ax = Accessibility.__new__(Accessibility)
    ax.reader = Bus()
    messages = list(range(115))
    assert ax._batch(messages) == messages
    assert ax.reader.max_seen == 32


def test_timeout_discards_partial_observation():
    pytest.importorskip("jeepney")
    from aftertouch.desktop.atspi import Accessibility

    ax = Accessibility.__new__(Accessibility)
    ax.reader = Bus()
    with pytest.raises(TimeoutError):
        ax._batch(["unrelated", "lost", "first"])
    assert ax._batch(["after"]) == ["after"]


def test_root_replacement_revokes_even_if_pid_bounds_and_title_are_unchanged():
    import threading

    pytest.importorskip("jeepney")
    from aftertouch.desktop.atspi import Accessibility, Element
    from aftertouch.types import Rect, Refused, Surface

    ax = Accessibility.__new__(Accessibility)
    surface = Surface("a", 38, "1", "Editor", "Test image", Rect(20, 10, 440, 280))
    ax.guard = threading.Lock()
    ax.bound = {surface: Element(":1.3", "/org/a11y/atspi/accessible/3662")}
    ax._root = lambda target: Element(":1.3", "/org/a11y/atspi/accessible/3664")
    with pytest.raises(Refused, match="replaced"):
        ax.read(surface)
    assert ax.bound[surface].path.endswith("3662")


@pytest.mark.parametrize(
    "verbs,expected",
    [
        (["Toggle", "Press"], 1),
        (["SetFocus", "click"], 1),
        (["activate"], 0),
        (["Toggle"], None),
        (["Toggle", "setFocus"], None),
        ([], None),
        (["Press", "activate"], None),
        (["Open", "Delete"], None),
    ],
)
def test_require_an_explicit_os_activation_verb(verbs, expected):
    pytest.importorskip("jeepney")
    from aftertouch.desktop.atspi import activation_index

    assert activation_index([(name, "", "") for name in verbs]) == expected


@pytest.mark.parametrize("name", ["Passwords", "API key", "access_token", "One-time codes"])
def test_private_name_blocks_even_a_focused_text_read(name):
    import threading

    pytest.importorskip("jeepney")
    from aftertouch.desktop.atspi import Accessibility, Element
    from aftertouch.types import Rect, Refused, Surface

    ax = Accessibility.__new__(Accessibility)
    ax.guard = threading.Lock()
    ax._selected_root = lambda _: Element(":1.3", "/org/a11y/atspi/accessible/7")
    replies = iter(
        [
            ["text"],
            [(10, 12, 120, 40), [sum(1 << n for n in (8, 12, 25, 30))]],
            [("s", name)],
        ]
    )
    ax._batch = lambda _: next(replies)
    ax._get = lambda *_: pytest.fail("Read private text metadata before refusing the control")
    surface = Surface("a", 38, "1", "Editor", "Test image", Rect(0, 0, 200, 120))
    with pytest.raises(Refused, match="Private") as error:
        ax.read(surface, text_access=True)
    assert name not in str(error.value)
