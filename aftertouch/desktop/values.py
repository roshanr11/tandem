"""An AT-SPI reader for labeled, bounded numeric inputs in dense desktop windows."""

from __future__ import annotations

import math
import re

from jeepney import new_method_call

from ..policy import PRIVATE
from ..types import Control, Rect, Refused, Role, SupersededFrame
from .atspi import A11Y, ACCESS, PROPS, VALUE, Accessibility, Element, _call
from .color import HSL8, ColorDisagreement, HexField, bind_hsl

# AtspiRole IDs. Collection uses four signed 32-bit words for the role
# bitmap. Query only descendants of the selected top-level object.
# https://gitlab.gnome.org/GNOME/at-spi2-core/-/blob/main/xml/Collection.xml
_ROLES = {
    2: "alert",
    16: "dialog",
    40: "password text",
    51: "slider",
    52: "spin button",
    78: "embedded",
    95: "document web",
}
_NUMERIC = {"slider", "spin button"}
_VISIBLE = (1 << 25) | (1 << 30)


def _rule(rgba=False):
    roles = [0] * 4
    for n in (*_ROLES, *((61, 79) if rgba else ())):
        roles[n // 32] |= 1 << (n % 32)
    signed = [v if v < 2**31 else v - 2**32 for v in roles]
    # All the visibility bits, any one of the specified roles.
    return ([_VISIBLE, 0], 1, {}, 1, signed, 2, [], 1, False)


def displayed(text: str, native: float):
    """Derive the unit from actual accessible digits. No assumed tolerance."""
    if not re.fullmatch(r"[+-]?\d{1,12}(?:\.\d{1,8})?", text):
        return None
    unit = 10.0 ** -len(text.partition(".")[2])
    value = float(text)
    if not math.isfinite(native) or abs(value - native) > unit * 0.500001:
        return None
    return value, unit


def _clean(label):
    if not label or len(label) > 128 or not label.isprintable() or not label.strip():
        return ""
    if PRIVATE.search(label):
        raise Refused("Private numeric field")
    return re.sub(r"\s+", " ", label).strip()


class NumericAccessibility(Accessibility):
    """Traverse only the selected, visible window. A spin field has no pointer rail."""

    def __init__(self, *, hsl_srgb8=False, rgba_windows=()):
        super().__init__()
        self.hsl_srgb8 = hsl_srgb8
        self.rgba_windows = tuple(rgba_windows)

    def _visible_fields(self, root, rgba=False):
        match = _rule(rgba)
        refs = _call(
            self.reader,
            root.addr(A11Y + "Collection"),
            "GetMatches",
            "(aiia{ss}iaiiasib)uib",
            (match, 1, 129, True),
        )
        if len(refs) > 128:
            raise Refused("Too many numeric inputs")
        nodes = []
        requests = []
        for bus, path in refs:
            node = Element(bus, path)
            if (
                bus != root.bus
                or not path.startswith("/org/a11y/atspi/accessible/")
                or node in nodes
            ):
                raise Refused("Untrusted or duplicated control")
            nodes.append(node)
            requests.extend(
                (
                    new_method_call(node.addr(ACCESS), "GetRoleName"),
                    new_method_call(node.addr(ACCESS), "GetState"),
                )
            )
        replies = iter(self._batch(requests))
        fields = []
        for node in nodes:
            role = next(replies)
            state = next(replies)[0]
            if not state & (1 << 25) or not state & (1 << 30):
                continue
            if role not in _NUMERIC and not (rgba and role in ("text", "entry")):
                raise Refused("Private field or dialog")
            fields.append((node, role, state))
        return fields

    def _hex_value(self, surface, fields):
        # Inspect metadata first. Don't read arbitrary text boxes in the editor.
        matches = []
        for node, role, state in fields:
            if role not in ("text", "entry"):
                continue
            name = _clean(self._get(node, ACCESS, "Name"))
            desc = _clean(self._get(node, ACCESS, "Description"))
            if (name or desc).casefold() in {
                "rgba",
                "rgba:",
                "hexadecimal rgba",
                "hexadecimal rgba value of the color",
            }:
                matches.append((node, state))
        if len(matches) != 1:
            raise Refused("Select an inspector with one visible RGBA field")
        node, state = matches[0]
        rect = self._rect(node)
        if (
            not state & (1 << 8)
            or not state & (1 << 7)
            or state & (1 << 12)
            or not rect
            or not surface.bounds.encloses(rect)
            or rect.w * rect.h > 50000
        ):
            raise Refused("Finish editing the color manually first")
        interface = A11Y + "Text"
        if self._get(node, interface, "CharacterCount") != 8:
            raise Refused("The RGBA field is incomplete")
        rgba = _call(self.reader, node.addr(interface), "GetText", "ii", (0, 9))
        if not re.fullmatch(r"[0-9a-fA-F]{8}", rgba):
            raise Refused("Unrecognized RGBA color")
        return HexField(node.token, rect), rgba

    def read(self, surface, *, text_access=False, inspect_menu=False, observe=False):
        if text_access or inspect_menu:
            raise Refused("Numeric access is separate from document and menu access")
        with self.guard:
            root = self._selected_root(surface)
            rgba = surface in self.rgba_windows
            fields = self._visible_fields(root, rgba)
            hex_value = self._hex_value(surface, fields) if rgba else None
            fields = [f for f in fields if f[1] in _NUMERIC]
            queries = []
            for node, role, _ in fields:
                queries.append(
                    new_method_call(node.addr(A11Y + "Component"), "GetExtents", "u", (0,))
                )
                for prop in (
                    (ACCESS, "Name"),
                    (ACCESS, "Description"),
                    (VALUE, "MinimumValue"),
                    (VALUE, "MaximumValue"),
                    (VALUE, "CurrentValue"),
                    (VALUE, "MinimumIncrement"),
                ):
                    queries.append(new_method_call(node.addr(PROPS), "Get", "ss", prop))
                if role == "spin button":
                    queries.append(
                        new_method_call(node.addr(A11Y + "Text"), "GetText", "ii", (0, 28))
                    )
            replies = iter(self._batch(queries))
            controls = []
            for node, role, state in fields:
                x, y, w, h = next(replies)
                name, desc, lo, hi, current, step = (next(replies)[1] for _ in range(6))
                native = None
                unit = None
                if role == "spin button":
                    exact = displayed(next(replies), current)
                    if exact is None:
                        continue
                    native = current
                    current, unit = exact
                name, desc = _clean(name), _clean(desc)
                label = name or desc
                if not label or w < 1 or h < 1 or not surface.bounds.encloses(Rect(x, y, w, h)):
                    continue
                if (
                    not all(math.isfinite(x) for x in (lo, hi, current, step))
                    or step <= 0
                    or not lo <= current <= hi
                    or hi <= lo
                ):
                    continue
                controls.append(
                    Control(
                        label,
                        Role.SLIDER,
                        Rect(x, y, w, h),
                        current,
                        lo,
                        hi,
                        step,
                        node.token,
                        bool(state & (1 << 12)),
                        bool(state & (1 << 8)),
                        stepper=role == "spin button",
                        native_value=native,
                        display_unit=unit,
                    )
                )
            if not self.hsl_srgb8:
                return tuple(controls)
            try:
                return bind_hsl(tuple(controls), hex_value)
            except ColorDisagreement:
                # Independent AT-SPI calls can span a redraw. Only drop an
                # observation if we can prove the SAME visible RGBA entry
                # advanced to the value of the new readout. Never patch the
                # frame or allow a pre-dispatch check to use this exception.
                if observe and hex_value:
                    root = self._selected_root(surface)
                    updated = self._hex_value(surface, self._visible_fields(root, rgba=True))
                    if updated[0] == hex_value[0] and updated[1] != hex_value[1]:
                        bind_hsl(tuple(controls), updated)
                        raise SupersededFrame("Color changed during capture") from None
                raise

    def restore_hex(self, original: Control):
        linked = original.linked
        if not isinstance(linked, HSL8) or not linked.field:
            raise Refused("No exact color checkpoint")
        # Build the entire value from numeric observations. Neither a new
        # color nor arbitrary text can be supplied in an action proposal.
        node = Element(*linked.field.ref.split("|", 1))
        payload = bytes(linked.rgb).hex() + "ff"
        self._send(
            new_method_call(node.addr(A11Y + "EditableText"), "SetTextContents", "s", (payload,))
        )
