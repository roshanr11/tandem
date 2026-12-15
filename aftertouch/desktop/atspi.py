"""Small AT-SPI2 client. Inspect only a PID and top-level window selected locally."""

from __future__ import annotations

import contextlib
import threading
import time
from dataclasses import dataclass

from jeepney import DBusAddress, HeaderFields, new_method_call
from jeepney.io.blocking import open_dbus_connection
from jeepney.wrappers import DBusErrorResponse, unwrap_msg

from ..policy import PRIVATE
from ..types import Control, Rect, Refused, Role, Surface

ROOT = "/org/a11y/atspi/accessible/root"
REGISTRY = "org.a11y.atspi.Registry"
DBUS = "org.freedesktop.DBus"
PROPS = DBUS + ".Properties"
A11Y = "org.a11y.atspi."
ACCESS = A11Y + "Accessible"
VALUE = A11Y + "Value"
ROLES = {
    "slider": Role.SLIDER,
    "push button": Role.BUTTON,
    "toggle button": Role.BUTTON,
    "check box": Role.BUTTON,
    "radio button": Role.BUTTON,
    "button": Role.BUTTON,
    "text": Role.TEXT,
    "entry": Role.TEXT,
    "document text": Role.TEXT,
    "label": Role.LABEL,
    "menu item": Role.MENU,
    "link": Role.LINK,
    "canvas": Role.CANVAS,
    "drawing area": Role.CANVAS,
}


def _object(bus, path, interface):
    return DBusAddress(path, bus_name=bus, interface=interface)


def _call(connection, addr, method, signature=None, body=()):
    response = connection.send_and_get_reply(
        new_method_call(addr, method, signature, body), timeout=0.32
    )
    return unwrap_msg(response)[0]


def _address():
    with open_dbus_connection() as session:
        return _call(
            session, _object("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus"), "GetAddress"
        )


@dataclass(frozen=True)
class Element:
    bus: str
    path: str

    @property
    def token(self):
        return self.bus + "|" + self.path

    def addr(self, interface):
        return _object(self.bus, self.path, interface)


def activation_index(actions) -> int | None:
    """Require one named activation. Never guess that index zero means a press."""
    choices = [
        i
        for i, (name, _, _) in enumerate(actions)
        if name.strip().casefold() in {"press", "click", "activate"}
    ]
    return choices[0] if len(choices) == 1 else None


def document_title(app: str, name: str) -> str:
    # Normalize only the single modified marker in a known document title.
    if (
        app == "Inkscape"
        and name.startswith("*")
        and not name.startswith("**")
        and name.endswith((".svg - Inkscape", ".svgz - Inkscape"))
    ):
        return name[1:]
    # Kdenlive separates the dirty marker from its fixed profile line.
    # Apply only to the lab project generated before the grant.
    if app == "kdenlive" and name == "review */ 640x360 25.00fps — Kdenlive":
        return "review / 640x360 25.00fps — Kdenlive"
    # Mousepad prefixes an unsaved file's path with one '*' (outside the path).
    return name[1:] if app == "Mousepad" and name.startswith(("*~/", "*/")) else name


class TreeReader:
    """Read identity and hierarchy without opening the action connection."""

    def __init__(self):
        self.address = _address()
        self.reader = open_dbus_connection(self.address)
        self.pid_cache: dict[str, int] = {}
        self.guard = threading.Lock()
        self.bound: dict[Surface, Element] = {}

    def close(self):
        self.reader.close()

    def _get(self, node, interface, name):
        return _call(self.reader, node.addr(PROPS), "Get", "ss", (interface, name))[1]

    def _children(self, node):
        children = _call(self.reader, node.addr(ACCESS), "GetChildren")
        return [Element(b, p) for b, p in children if p.startswith("/org/a11y/atspi/accessible/")]

    def _pid(self, bus):
        if bus not in self.pid_cache:
            self.pid_cache[bus] = _call(
                self.reader,
                _object(DBUS, "/org/freedesktop/DBus", DBUS),
                "GetConnectionUnixProcessID",
                "s",
                (bus,),
            )
        return self.pid_cache[bus]

    def _batch(self, messages):
        """Pipeline independent metadata reads on the selected accessibility bus.

        Caller owns guard. This private connection has no other pending calls.
        Correlate by serial even when the bus interleaves signals or reorders
        responses. A timeout loses the entire observation, never just one node.
        """
        result = []
        for start in range(0, len(messages), 32):
            batch = messages[start : start + 32]
            deadline = time.monotonic() + 0.32
            waiting = {}
            for message in batch:
                serial = next(self.reader.outgoing_serial)
                waiting[serial] = len(result)
                result.append(None)
                self.reader.send(message, serial=serial)
            while waiting:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Accessibility read timed out")
                reply = self.reader.receive(timeout=remaining)
                serial = reply.header.fields.get(HeaderFields.reply_serial)
                if serial in waiting:
                    result[waiting.pop(serial)] = unwrap_msg(reply)[0]
        return result

    def _rect(self, node: Element):
        x, y, w, h = _call(self.reader, node.addr(A11Y + "Component"), "GetExtents", "u", (0,))
        return Rect(x, y, w, h) if w > 0 and h > 0 else None

    def _root(self, surface: Surface):
        matches = []
        for app in self._children(Element(REGISTRY, ROOT)):
            with contextlib.suppress(DBusErrorResponse):
                if self._pid(app.bus) != surface.pid:
                    continue
                for window in self._children(app):
                    if window.bus != app.bus and self._pid(window.bus) != surface.pid:
                        raise Refused("Foreign accessibility window")
                    name = self._get(window, ACCESS, "Name")
                    bounds = self._rect(window)
                    if (
                        document_title(surface.app, name) == surface.document
                        and bounds == surface.bounds
                    ):
                        matches.append(window)
        if len(matches) != 1:
            raise Refused("Cannot bind the accessibility window")
        return matches[0]

    def _selected_root(self, surface: Surface) -> Element:
        # Windows appear before their AT-SPI registration on a cold bus.
        # Only wait during initial binding, never reattach a lost target.
        end = time.monotonic() + (0 if surface in self.bound else 1.25)
        while True:
            try:
                root = self._root(surface)
                break
            except Refused:
                if time.monotonic() >= end:
                    raise
                time.sleep(0.035)
        if self.bound.setdefault(surface, root) != root:
            raise Refused("The accessibility window was replaced")
        return root


class Accessibility(TreeReader):
    def __init__(self):
        super().__init__()
        self.sender = open_dbus_connection(self.address)
        self.sender.sock.settimeout(0.025)

    def close(self):
        self.sender.close()
        super().close()

    def read(
        self, surface: Surface, *, text_access: bool = False, inspect_menu: bool = False
    ) -> tuple[Control, ...]:
        """Read the visible hierarchy afresh. A replaced node gets a different handle."""
        with self.guard:
            root = self._selected_root(surface)
            todo = [root]
            seen = set()
            candidates = []
            while todo:
                if len(todo) + len(seen) > 320:
                    raise Refused("Accessibility tree exceeded the inspection budget")
                level, todo = todo, []
                seen.update(level)
                roles = self._batch([new_method_call(n.addr(ACCESS), "GetRoleName") for n in level])
                for node, name in zip(level, roles, strict=True):
                    if name in ("password text", "password", "alert", "dialog"):
                        raise Refused("Private field or dialog")
                    if name == "tool bar" or (name == "menu bar" and not inspect_menu):
                        continue
                    if name not in ROLES:
                        for child in self._children(node):
                            if child.bus != root.bus and self._pid(child.bus) != surface.pid:
                                raise Refused("Embedded content from an unselected process")
                            if child not in seen and child not in todo:
                                todo.append(child)
                        continue
                    if ROLES[name] != Role.LABEL:
                        candidates.append((node, name))
            queries = []
            for node, _ in candidates:
                queries.extend(
                    (
                        new_method_call(node.addr(A11Y + "Component"), "GetExtents", "u", (0,)),
                        new_method_call(node.addr(ACCESS), "GetState"),
                    )
                )
            results = iter(self._batch(queries))
            visible = []
            for node, name in candidates:
                x, y, w, h = next(results)
                state = next(results)[0]
                if w <= 0 or h <= 0 or not state & (1 << 25) or not state & (1 << 30):
                    continue
                rect = Rect(x, y, w, h)
                if surface.bounds.encloses(rect):
                    visible.append((node, name, rect, state))

            queries = []
            for node, name, _, _ in visible:
                properties = [(ACCESS, "Name")]
                if ROLES[name] == Role.SLIDER:
                    properties.extend(
                        (VALUE, k) for k in ("MinimumValue", "MaximumValue", "CurrentValue")
                    )
                queries.extend(
                    new_method_call(node.addr(PROPS), "Get", "ss", prop) for prop in properties
                )
                if ROLES[name] in (Role.BUTTON, Role.MENU):
                    queries.append(new_method_call(node.addr(A11Y + "Action"), "GetActions"))
            results = iter(self._batch(queries))
            controls = []
            for node, name, rect, state in visible:
                role = ROLES[name]
                enabled = bool(state & (1 << 8))
                focused = bool(state & (1 << 12))
                label = next(results)[1]
                if not isinstance(label, str) or PRIVATE.search(label):
                    raise Refused("Private or unavailable control")
                press_index = (
                    activation_index(next(results)) if role in (Role.BUTTON, Role.MENU) else None
                )
                v = low = high = None
                step = 1
                if role == Role.SLIDER:
                    low, high, v = next(results)[1], next(results)[1], next(results)[1]
                    with contextlib.suppress(DBusErrorResponse, IndexError):
                        step = self._get(node, VALUE, "MinimumIncrement") or 1
                content = caret = None
                if role == Role.TEXT and text_access and focused:
                    interface = A11Y + "Text"
                    count = self._get(node, interface, "CharacterCount")
                    if not 0 <= count <= 8192:
                        raise Refused("Text area outside the verification budget")
                    caret = self._get(node, interface, "CaretOffset")
                    content = _call(self.reader, node.addr(interface), "GetText", "ii", (0, count))
                    if _call(self.reader, node.addr(interface), "GetNSelections"):
                        raise Refused("Deselect text to avoid replacing existing work")
                controls.append(
                    Control(
                        label or role.value,
                        role,
                        rect,
                        v,
                        low,
                        high,
                        step,
                        node.token,
                        focused,
                        enabled,
                        press_index=press_index,
                        content=content,
                        caret=caret,
                        checked=bool(state & (1 << 4))
                        if name in ("toggle button", "check box", "radio button")
                        else None,
                    )
                )
            return tuple(controls)

    def validate_activation(self, control: Control):
        if control.press_index is None:
            raise Refused("No unique native press action")
        node = Element(*control.ref.split("|", 1))
        with self.guard:
            current = _call(self.reader, node.addr(A11Y + "Action"), "GetActions")
        if activation_index(current) != control.press_index:
            raise Refused("The native action changed")

    def post(self, control: Control, value: float | None):
        node = Element(*control.ref.split("|", 1))
        if value is None:
            if control.press_index is None:
                raise Refused("No native press action")
            msg = new_method_call(
                node.addr(A11Y + "Action"), "DoAction", "i", (control.press_index,)
            )
        else:
            msg = new_method_call(
                node.addr(PROPS), "Set", "ssv", (VALUE, "CurrentValue", ("d", value))
            )
        self._send(msg)

    def _send(self, msg):
        # Drain acknowledgements without blocking. Only a new observation proves an effect.
        with contextlib.suppress(TimeoutError):
            for _ in range(4):
                self.sender.receive(timeout=0)
        self.sender.send(msg)
