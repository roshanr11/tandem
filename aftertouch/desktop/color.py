"""Opt-in host binding for HSL inspectors backed by 8-bit sRGB.

All three fields can change after a single adjustment. A restored readout
does not imply a restored pixel. Work in the local numeric domain, verify
the linked result, and never send a second speculative edit.
"""

from __future__ import annotations

import colorsys
import math
from dataclasses import dataclass, replace

from ..types import Control, Rect, Refused, UnavailableStep

NAMES = ("Hue", "Lightness", "Saturation")
_LIMITS = (360, 100, 100)
_PIECES = ((0, 60, 120, 180, 240, 300, 360), (0, 50, 100), (0, 100))
_BUFFER = 0.0005  # Channel code units. Avoid ties under float32 conversion.


def _codes(hls):
    h, light, s = hls
    return tuple(255 * x for x in colorsys.hls_to_rgb(h / 360, light / 100, s / 100))


def _round(codes):
    return tuple(math.floor(c + 0.5) for c in codes)


def _at(hls, index, value):
    return _codes((*hls[:index], value, *hls[index + 1 :]))


def _interval(start, end, lower, upper, rgb):
    """Intersect three affine functions with the correct quantization bins."""
    lo, hi = 0.0, 1.0
    for a, b, code in zip(lower, upper, rgb, strict=True):
        left, right = code - 0.5 + _BUFFER, code + 0.5 - _BUFFER
        if abs(b - a) < 1e-8:
            if not left <= a <= right:
                return None
        else:
            t, u = sorted(((left - a) / (b - a), (right - a) / (b - a)))
            lo, hi = max(lo, t), min(hi, u)
            if hi <= lo:
                return None
    return (start + lo * (end - start), start + hi * (end - start))


@dataclass(frozen=True)
class HexField:
    """Local handle to a visible hexadecimal color value. No text payload."""

    ref: str
    rect: Rect


@dataclass(frozen=True)
class HSL8:
    hls: tuple[float, float, float]
    displayed: tuple[float, float, float]
    binding: tuple
    field: HexField | None = None

    @property
    def rgb(self):
        return _round(_codes(self.hls))

    def agrees(self, name: str, sent: float, result) -> bool:
        return (
            isinstance(result, HSL8)
            and self.binding == result.binding
            and self.field == result.field
            and _round(_at(self.hls, NAMES.index(name), sent)) == result.rgb
        )

    def _resolve_lightness(self, value: float) -> float:
        """Find a robust representation of the nominal 8-bit result near a tie.

        The displayed value is an integer. Reconstruct the nominal RGB from
        the exact 8-bit starting point using the public binary64 convention.
        Accept only that code, within 0.01 of the requested level. A narrower
        input range or a control with different precision needs its own model.
        """
        hue, _, sat = colorsys.rgb_to_hls(*(n / 255 for n in self.rgb))
        nominal = _round(255 * x for x in colorsys.hls_to_rgb(hue, value / 100, sat))
        for a, b in ((0, 50), (50, 100)):
            lo, hi = max(a, value - 0.0099), min(b, value + 0.0099)
            if lo >= hi:
                continue
            endpoints = _at(self.hls, 1, lo), _at(self.hls, 1, hi)
            window = _interval(lo, hi, *endpoints, nominal)
            if window and window[1] - window[0] >= 0.0005:
                return sum(window) / 2
        raise UnavailableStep("The next step falls between two colors.")

    def check_step(self, name: str, value: float, origin) -> float:
        """Avoid starting a step we already know cannot be reversed."""
        i = NAMES.index(name)
        native = value
        codes = _at(self.hls, i, value)
        if i == 1 and any(abs(n - round(n)) >= 0.5 - _BUFFER for n in codes):
            native = self._resolve_lightness(value)
            codes = _at(self.hls, i, native)
        if any(abs(n - round(n)) >= 0.5 - _BUFFER for n in codes):
            raise UnavailableStep("The next step falls between two colors.")
        projected = _round(codes)
        if self.field and any(abs(n - round(n)) > 0.002 for n in _codes(self.hls)):
            # A round trip through persisted RGB must not change the meaning
            # of the user's requested step at this precision.
            prior = list(colorsys.rgb_to_hls(*(v / 255 for v in self.rgb)))
            prior[i] = value / _LIMITS[i]
            if projected != _round(v * 255 for v in colorsys.hls_to_rgb(*prior)):
                raise Refused("The stored and displayed colors predict different results.")
        h, light, sat = colorsys.rgb_to_hls(*(v / 255 for v in projected))
        hls = (h * 360, light * 100, sat * 100)
        if abs(hls[i] - value) >= 0.4999:
            raise UnavailableStep("This field can't display the next step in 8-bit color.")
        predicted = HSL8(hls, tuple(round(x) for x in hls), self.binding, self.field)
        # A step must be reversible to the starting point, even in a gesture.
        predicted.restore(name, origin)
        if origin != self:
            predicted.restore(name, self)
        return native

    def restore(self, name: str, original) -> float | None:
        if (
            not isinstance(original, HSL8)
            or self.binding != original.binding
            or self.field != original.field
        ):
            raise Refused("The color selection changed")
        index = NAMES.index(name)
        target = original.rgb
        prior = original.hls[index]
        codes = _at(self.hls, index, prior)
        if all(abs(c - t) < 0.5 - _BUFFER for c, t in zip(codes, target, strict=True)):
            return prior

        # Constrain the only authorized channel to the original readout.
        # HSL to RGB is affine within one hue sector and lightness half.
        shown = original.displayed[index]
        pieces = _PIECES[index]
        choices = []
        for a, b in zip(pieces[:-1], pieces[1:], strict=True):
            lo, hi = max(a, shown - 0.4999), min(b, shown + 0.4999)
            if lo >= hi:
                continue
            valid = _interval(lo, hi, _at(self.hls, index, lo), _at(self.hls, index, hi), target)
            if valid:
                x, y = valid
                choices.append((y - x, (x + y) / 2))
        if not choices:
            if self.field is not None:
                return None
            raise Refused("I can't recover that exact color with this field alone.")
        return max(choices)[1]


class ColorDisagreement(Refused):
    """The visible, well-formed RGBA value disagrees with an otherwise valid inspector."""


def bind_hsl(
    controls: tuple[Control, ...], rgba: tuple[HexField, str] | None = None
) -> tuple[Control, ...]:
    """Bind one visible, complete HSL group plus the other selection coordinates."""
    fields = []
    for name, limit in zip(NAMES, _LIMITS, strict=True):
        found = [c for c in controls if c.name == name]
        if len(found) != 1:
            raise Refused("Select a single color in HSL mode")
        c = found[0]
        if not (
            c.stepper
            and c.enabled
            and c.display_unit == c.step == 1
            and c.low == 0
            and c.high == limit
            and c.value is not None
            and c.native_value is not None
            and 0 <= c.native_value <= limit
        ):
            raise Refused("The three color fields are unavailable")
        fields.append(c)
    hls = tuple(c.native_value for c in fields)
    # Some inspectors temporarily preserve the exact HSL position when a
    # step lands close to (but not on) an 8-bit code. Without independent
    # RGBA evidence, that is still ambiguous. With it, require all channels
    # and alpha to agree below and retain the exact native values.
    if not rgba and any(abs(n - round(n)) > 0.002 for n in _codes(hls)):
        raise Refused("Cannot establish an 8-bit color")
    binding = tuple(
        (c.anchor, None if c.name in NAMES else (c.value, c.native_value)) for c in controls
    )
    linked = HSL8(hls, tuple(c.value for c in fields), binding, rgba[0] if rgba else None)
    if rgba:
        alpha = [c for c in controls if c.name in ("Alpha", "Alpha (opacity)")]
        if len(alpha) != 1 or alpha[0].native_value != 100 or alpha[0].high != 100:
            raise Refused("The visible RGBA field and the opaque HSL color must agree")
        if rgba[1].lower() != bytes(linked.rgb).hex() + "ff":
            raise ColorDisagreement("The visible RGBA field and the opaque HSL color must agree")
    return tuple(replace(c, linked=linked) if c.name in NAMES else c for c in controls)


# A solid preview often trails the inspector by a full frame. Use this
# evidence only for cue timing. No point here can ever become an input target.
_PATCH = 9


def patch_token(control: Control) -> str | None:
    from ..types import Frame

    if isinstance(control.linked, HSL8):
        return Frame.fingerprint(bytes(control.linked.rgb) * (_PATCH * _PATCH))
    return None


def locate_color(image, control: Control) -> Rect | None:
    """Find one sufficiently large solid preview without an app layout or template.

    A grid screens out small swatches in palettes and inspectors. Check an
    actual full-resolution square before choosing its central patch. Reject
    disconnected candidates and backgrounds. Later, require the patch to have
    followed *every* verified state in order.
    """
    import numpy as np
    from PIL import Image

    if not isinstance(control.linked, HSL8) or image.mode != "RGB":
        return None
    rgb = control.linked.rgb
    w, h = image.width // 8, image.height // 8
    if min(w, h) < 8 or w * h > 500_000:
        return None
    small = np.asarray(image.resize((w, h), Image.Resampling.NEAREST))
    match = (small == np.array(rgb, dtype=np.uint8)).all(axis=2)
    if match.mean() > 0.40:
        return None
    interior = np.lib.stride_tricks.sliding_window_view(match, (7, 7)).all(axis=(2, 3))
    ys, xs = interior.nonzero()
    if not len(xs) or len(xs) > 32_768:
        return None
    points = set(zip(xs.tolist(), ys.tolist(), strict=True))
    queue = [points.pop()]
    while queue:
        x, y = queue.pop()
        for p in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if p in points:
                points.remove(p)
                queue.append(p)
    if points:
        return None
    index = ((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2).argmin()
    x = int((xs[index] + 3.5) * image.width / w)
    y = int((ys[index] + 3.5) * image.height / h)
    if image.crop((x - 24, y - 24, x + 25, y + 25)).tobytes() != bytes(rgb) * 49**2:
        return None
    return Rect(x - _PATCH // 2, y - _PATCH // 2, _PATCH, _PATCH)
