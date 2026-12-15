"""Read only visible toolbar and menu headings on a private X11 display.

The host uses neither Composite nor XTest. It has no text, pointer, screen
capture, media or input interface. The overlay is a separate shaped window.
"""

from __future__ import annotations

import os
import time
from dataclasses import replace

from jeepney import new_method_call
from PIL import Image
from Xlib import X, display

from ..menus import BRANCHES, HEADINGS, CommandPath, MenuQuery, command_path
from ..timing import RealClock
from ..tour import safe_label
from ..types import Control, Frame, Rect, Refused, Role, Surface
from .atspi import A11Y, ACCESS, PROPS, ROLES, Element, TreeReader
from .overlay import Overlay
from .x11 import _focus, _verify_surface

# Only traverse structural containers. In particular do not descend into
# menus, document areas, tabs, lists, text inputs or applications in a web view.
CONTAINERS = frozenset(
    {"frame", "panel", "filler", "root pane", "layered pane", "menu bar", "tool bar", "grouping"}
)
PRIVATE = frozenset({"password text", "password", "alert", "dialog"})


class ToolLabels(TreeReader):
    def read(self, surface: Surface) -> tuple[Control, ...]:
        with self.guard:
            root = self._selected_root(surface)
            todo = {root: False}
            seen = {root}
            controls = []
            while todo:
                level, todo = todo, {}
                roles = self._batch([new_method_call(n.addr(ACCESS), "GetRoleName") for n in level])
                for node, label in zip(level, roles, strict=True):
                    if label in PRIVATE:
                        raise Refused("Private field or dialog")
                    if label in CONTAINERS:
                        tools = level[node] or label in ("menu bar", "tool bar")
                        for child in self._children(node):
                            if child.bus != root.bus and self._pid(child.bus) != surface.pid:
                                raise Refused("Unexpected application in the selected window")
                            if child not in seen:
                                if len(seen) >= 256:
                                    raise Refused("Too many controls")
                                seen.add(child)
                                todo[child] = tools
                    elif level[node]:
                        role = Role.MENU if label == "menu" else ROLES.get(label)
                        if role in (Role.BUTTON, Role.MENU):
                            controls.append((node, role))
            queries = []
            for node, _ in controls:
                queries.append(
                    new_method_call(node.addr(A11Y + "Component"), "GetExtents", "u", (0,))
                )
                queries.append(new_method_call(node.addr(ACCESS), "GetState"))
            fields = iter(self._batch(queries))
            visible = []
            for node, role in controls:
                x, y, w, h = next(fields)
                state = next(fields)[0]
                if w <= 0 or h <= 0 or not all(state & (1 << b) for b in (8, 25, 30)):
                    continue
                rect = Rect(x, y, w, h)
                if surface.bounds.encloses(rect):
                    visible.append((node, role, rect))
            names = self._batch(
                [
                    new_method_call(node.addr(PROPS), "Get", "ss", (ACCESS, "Name"))
                    for node, _, _ in visible
                ]
            )
            return tuple(
                Control(name, role, rect, ref=node.token)
                for (node, role, rect), (_, name) in zip(visible, names, strict=True)
                if isinstance(name, str) and 1 <= len(name) <= 80 and name.isprintable()
            )

    def menu_paths(
        self, surface: Surface, deadline: float, submenus: frozenset[str] = BRANCHES
    ) -> tuple[CommandPath, ...]:
        """An explicit one-off lookup. The normal capture path never calls this."""
        menus = [
            (Element(*c.ref.split("|", 1)), (c.name,))
            for c in self.read(surface)
            if c.role == Role.MENU and c.name in HEADINGS
        ]
        results = []
        with self.guard:
            root = self._selected_root(surface)
            remaining = 256
            visited = set()
            while menus:
                node, parents = menus.pop()
                if (
                    node in visited
                    or len(visited) >= 32
                    or node.bus != root.bus
                    or time.monotonic() >= deadline
                ):
                    raise Refused("I couldn't verify this menu.")
                visited.add(node)
                children = self._children(node)
                remaining -= len(children)
                if remaining < 0 or any(child.bus != root.bus for child in children):
                    raise Refused("I couldn't verify the menu items.")
                roles = self._batch(
                    [new_method_call(child.addr(ACCESS), "GetRoleName") for child in children]
                )
                items = [
                    (child, role)
                    for child, role in zip(children, roles, strict=True)
                    if role in ("menu item", "radio menu item", "check menu item", "menu")
                ]
                names = self._batch(
                    [
                        new_method_call(c.addr(PROPS), "Get", "ss", (ACCESS, "Name"))
                        for c, _ in items
                    ]
                )
                for (child, role), (_, name) in zip(items, names, strict=True):
                    if not isinstance(name, str) or len(name) > 80:
                        continue
                    if role == "menu":
                        if len(parents) == 1 and name.strip(" ") in BRANCHES & submenus:
                            menus.append((child, parents + (name.strip(" "),)))
                    elif hit := command_path(parents + (name,)):
                        results.append(hit)
        return tuple(results)


class ToolDesktop:
    """One-window label-only teaching. No listener for global keystrokes."""

    teaching_labels = True
    fence = 0

    def __init__(self, surface: Surface):
        if os.environ.get("AFTERTOUCH_LAB") != "private" or not os.environ.get(
            "DISPLAY", ""
        ).startswith(":"):
            raise Refused("Use a private X11 lab")
        self.allowed = (surface,)
        self.seq = 0
        self.clock = RealClock()
        self.conn = display.Display()
        self.ax = ToolLabels()
        self.overlay = Overlay()

    def _front(self, surface: Surface):
        if (surface,) != self.allowed:
            raise Refused("Select one window")
        target = _verify_surface(self.conn, surface, False)
        # Skip the cue. Never show an outline over a different window.
        for win in reversed(self.conn.screen().root.query_tree().children):
            if win.id == target.id:
                return _focus(self.conn) == target.id
            if win.id == self.overlay.id or win.get_attributes().map_state != X.IsViewable:
                continue
            g = win.get_geometry()
            r = surface.bounds
            if (
                g.x < r.x + r.w
                and g.y < r.y + r.h
                and g.x + g.width + 2 * g.border_width > r.x
                and g.y + g.height + 2 * g.border_width > r.y
            ):
                return False
        raise Refused("Window unavailable")

    def capture(self, surface: Surface):
        started = self.clock.now()
        focused = self._front(surface)
        fields = self.ax.read(surface) if focused else ()
        focused = self._front(surface) and focused
        self.seq += 1
        # Use the same 1×1 empty image as other label-only observations.
        # An empty digest prevents promoting a coordinate to a visual cue.
        frame = Frame(
            self.seq,
            self.clock.now(),
            surface,
            fields if focused else (),
            Image.new("RGB", (1, 1)),
            mode="labels",
            focused=focused,
            controls_ns=started,
        )

        return replace(frame, controls=tuple(c for c in frame.controls if safe_label(frame, c)))

    def find_menu(self, surface: Surface, text: str) -> tuple[CommandPath, ...]:
        query = MenuQuery(text)
        if not query.supported():
            return ()
        deadline = time.monotonic() + 2.5
        if not self._front(surface):
            raise Refused("Bring the selected window to the front.")
        first = query.matches(self.ax.menu_paths(surface, deadline, query.submenus))
        if not first:
            return ()
        if (
            not self._front(surface)
            or first != query.matches(self.ax.menu_paths(surface, deadline, query.submenus))
            or time.monotonic() >= deadline
            or not self._front(surface)
        ):
            raise Refused("The window or menu changed. Try again.")
        return first

    def pointer(self):
        raise Refused("No pointer in the teaching view")

    def check(self, *args):
        raise Refused("This view is read-only")

    post = release = check

    def close(self):
        self.overlay.close()
        self.ax.close()
        self.conn.close()
