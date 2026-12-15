"""Private X11 test desktop. X11 is not a security boundary on a shared display."""

from __future__ import annotations

import contextlib
import os
import re
import select
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageChops
from Xlib import XK, X, Xatom, display, error
from Xlib.ext import composite, damage, xtest

from ..gate import Block, Blocked, CaretRepaint, Kind, Stroke, Ticket
from ..policy import PRIVATE
from ..timing import Clock, RealClock
from ..types import Control, Frame, Rect, Refused, Role, Surface
from .atspi import Accessibility, document_title
from .overlay import Overlay

SENSITIVE = re.compile(
    PRIVATE.pattern + r"|password|passcode|private browsing|incognito|keychain|authentication|"
    r"sign in|secret|permission|authorize|security settings",
    re.I,
)


def surface_of(conn, w) -> Surface | None:
    if w.get_attributes().map_state != X.IsViewable:
        return None
    pid = w.get_full_property(conn.intern_atom("_NET_WM_PID"), Xatom.CARDINAL)
    title = w.get_full_property(conn.intern_atom("_NET_WM_NAME"), conn.intern_atom("UTF8_STRING"))
    kind = w.get_wm_class()
    if not pid or not title or not kind:
        return None
    pos = conn.screen().root.translate_coords(w, 0, 0)
    g = w.get_geometry()
    if g.width < 60 or g.height < 48:
        return None
    return Surface(
        conn.get_display_name(),
        int(pid.value[0]),
        str(w.id),
        kind[-1],
        document_title(kind[-1], title.value.decode("utf-8", "replace")),
        Rect(pos.x, pos.y, g.width, g.height),
    )


def windows(*, pid: int | None = None) -> list[Surface]:
    conn = display.Display()
    try:
        items = []
        for window in reversed(conn.screen().root.query_tree().children):
            with contextlib.suppress(error.XError):
                if pid is not None:
                    prop = window.get_full_property(conn.intern_atom("_NET_WM_PID"), Xatom.CARDINAL)
                    if not prop or int(prop.value[0]) != pid:
                        continue
                surface = surface_of(conn, window)
                if (
                    surface
                    and not SENSITIVE.search(surface.document)
                    and not SENSITIVE.search(surface.app)
                ):
                    items.append(surface)
        return items
    finally:
        conn.close()


def _focus(conn):
    return getattr(conn.get_input_focus().focus, "id", None)


def _win(conn, surface):
    return conn.create_resource_object("window", int(surface.window))


def _image(pixmap, x, y, w, h):
    reply = pixmap.get_image(x, y, w, h, X.ZPixmap, 0xFFFFFFFF)
    if reply is None or reply.depth not in (24, 32):
        raise Refused("A 24 or 32 bit X display is required")
    return reply.data


def caret_only(expected, actual, box):
    # This never certifies the input. The caller must obtain a new frame
    # and a new reservation with an exact pixel match at the same target.
    changed = ImageChops.difference(expected, actual).getbbox()
    if not changed:
        return False
    x, y, right, bottom = changed
    return right - x == 1 and 12 <= bottom - y <= 18 and box.encloses(Rect(x, y, 1, bottom - y))


def sample_window(pixmap, bounds: Rect, region: Rect | None = None):
    """Exclude pixels at the X request, preserving the window coordinate system."""
    area = region or bounds
    if not bounds.encloses(area):
        raise Refused("Sample outside the selected window")
    x, y = area.x - bounds.x, area.y - bounds.y
    raw = _image(pixmap, x, y, area.w, area.h)
    tile = Image.frombytes("RGB", (area.w, area.h), raw, "raw", "BGRX")
    if area != bounds:
        image = Image.new("RGB", (bounds.w, bounds.h))
        image.paste(tile, (x, y))
    else:
        image = tile
    return image, Frame.fingerprint(raw)


def covers(area: Rect, control: Control):
    return area.encloses(control.rect) and all(area.encloses(r) for r in control.guard_regions)


def _verify_surface(conn, surface, require_focus=True):
    window = _win(conn, surface)
    actual = surface_of(conn, window)
    if actual != surface or SENSITIVE.search(actual.document) or SENSITIVE.search(actual.app):
        raise Blocked(Block.SCOPE, "The window changed or may be sensitive")
    if require_focus and _focus(conn) != window.id:
        raise Blocked(Block.FOCUS, "Window focus changed")
    return window


@dataclass
class Target:
    surface: Surface
    pixmap: object


def _state(controls: tuple[Control, ...], *, slider_scope=False) -> str:
    import hashlib

    local = tuple(
        (
            c.anchor,
            None if slider_scope and c.role == Role.SLIDER else (c.value, c.native_value),
            c.checked,
            c.focused,
            c.content,
            c.caret,
            c.selection,
        )
        for c in controls
    )
    return hashlib.sha256(repr(local).encode("utf-8")).hexdigest()


class XDesktop:
    """Grant specific, already-visible windows only. Use in a disposable Xvfb session."""

    def __init__(
        self,
        allowed: list[Surface],
        *,
        pixel_only=False,
        visual=None,
        region: Rect | None = None,
        numbers_only=False,
        visual_fields=False,
        hsl_srgb8=False,
        rgba_windows: tuple[Surface, ...] = (),
        text_windows: tuple[Surface, ...] = (),
        review_windows: tuple[Surface, ...] = (),
        clock: Clock | None = None,
    ):
        if not allowed or not os.environ.get("DISPLAY", "").startswith(":"):
            raise Refused("Select a local test window")
        if numbers_only and (pixel_only or text_windows or review_windows):
            raise Refused("Use a numeric-only grant for this window")
        if region and (
            not pixel_only
            or visual is None
            or len(allowed) != 1
            or allowed[0].scale != 1
            or not allowed[0].bounds.encloses(region)
            or text_windows
            or review_windows
            or numbers_only
        ):
            raise Refused("A region needs one selected pixel view")
        self.region = region
        self.allowed = tuple(allowed)
        self.text_windows = text_windows
        if visual_fields and (
            not pixel_only
            or region
            or numbers_only
            or not callable(getattr(visual, "active", None))
            or len(allowed) != 1
            or os.environ.get("AFTERTOUCH_LAB") != "private"
        ):
            raise Refused("Visual numeric input needs a dedicated private window")
        self.visual_fields = visual_fields
        self.numbers_only = numbers_only
        if hsl_srgb8 and not numbers_only:
            raise Refused("Use a numeric-only window for HSL colors")
        if rgba_windows and (
            not hsl_srgb8
            or not set(rgba_windows) <= set(allowed)
            or os.environ.get("AFTERTOUCH_LAB") != "private"
        ):
            raise Refused("RGBA undo requires a private, selected numeric inspector")
        self.rgba_windows = tuple(rgba_windows)
        if review_windows and (
            os.environ.get("AFTERTOUCH_LAB") != "private"
            or pixel_only
            or not set(review_windows) <= set(allowed) & set(text_windows)
        ):
            raise Refused("Review only supported in a private, text-authorized fixture")
        self.review_windows = review_windows
        self.clock = clock or RealClock()
        self.reader = display.Display()
        self.writer = display.Display()
        self._writer_lock = threading.RLock()
        self._prepared = None
        self._grabbed = False
        self.overlay = Overlay()
        self.targets: dict[str, Target] = {}
        self.sequence = 0
        self.fence = 0
        self.before_input: Callable | None = None
        self.watch = None
        self.compose: tuple[int, Callable[[int], None]] | None = None
        self.guard = None
        if numbers_only:
            from .values import NumericAccessibility

            self.ax = NumericAccessibility(hsl_srgb8=hsl_srgb8, rgba_windows=self.rgba_windows)
        else:
            self.ax = None if pixel_only else Accessibility()
        if visual is not None and not pixel_only:
            raise ValueError("A custom pixel reader requires pixel_only")
        self.visual = visual
        if pixel_only and visual is None:
            from .pixels import PixelReader

            self.visual = PixelReader()
        if not self.reader.has_extension("Composite") or not self.writer.has_extension("XTEST"):
            raise Refused("X Composite and XTEST required")
        self.reader.composite_query_version()
        for surface in self.allowed:
            w = _verify_surface(self.reader, surface, False)
            w.composite_redirect_window(composite.RedirectAutomatic)
            self.reader.sync()
            self.targets[surface.window] = Target(surface, w.composite_name_window_pixmap())
        self.reader.sync()

    def listen(self, active, callback):
        from .release import ReleaseGuard
        from .watch import Input, Watch

        if os.environ.get("AFTERTOUCH_LAB") != "private":
            raise Refused("Input observation requires the private lab")

        def lost():
            self.fence += 1
            surface = active()
            if surface:
                callback(Input(time.monotonic_ns(), surface, None, False, True, "failure"))

        self.guard = ReleaseGuard(lost)
        try:
            self.watch = Watch(active, callback, compose=self.compose)
        except BaseException:
            self.guard.close()
            raise
        self.before_input = self.watch.expect

    def _target(self, surface) -> Target:
        target = self.targets.get(surface.window)
        if not target or target.surface != surface:
            raise Refused("Not an authorized window")
        return target

    def capture(self, surface: Surface) -> Frame:
        target = self._target(surface)
        _verify_surface(self.reader, surface, False)
        controls_ns = self.clock.now()
        review = surface in self.review_windows
        controls = (
            self.ax.read(surface, observe=True)
            if self.numbers_only
            else self.ax.read(
                surface, text_access=surface in self.text_windows, inspect_menu=review
            )
            if self.ax
            else ()
        )
        focus = _focus(self.reader)
        ns = self.clock.now()
        img, digest = sample_window(target.pixmap, surface.bounds, self.region)
        # A changed window invalidates even a successful capture.
        _verify_surface(self.reader, surface, False)
        if self.visual:
            controls = self.visual.read(surface, img)
            if self.region and not all(covers(self.region, c) for c in controls):
                raise Refused("Visual controls escaped the selected region")
        modified = None
        if surface.app in ("Mousepad", "Inkscape"):
            name = _win(self.reader, surface).get_full_property(
                self.reader.intern_atom("_NET_WM_NAME"), self.reader.intern_atom("UTF8_STRING")
            )
            modified = name.value.startswith(b"*") if name else None
        self.sequence += 1
        return Frame(
            self.sequence,
            ns,
            surface,
            controls,
            img,
            digest,
            self.clock.wall(),
            "ax" if self.ax else "pixel",
            # Deliberate opt-in for inert local review. Bind actual control state
            # including exact text rather than a model's description of the document.
            state=_state(controls) if review else "",
            # This inert host includes rendered size in the approved payload.
            # Preserve the full digest above. A heading-size gesture alone can
            # change its numeric value while the draft and destination stay put.
            slider_scope=_state(controls, slider_scope=True) if review else None,
            focused=focus == int(surface.window),
            bar_focused=bool(self.compose and focus == self.compose[0]),
            modified=modified,
            controls_ns=controls_ns if self.ax else None,
            capture_region=self.region,
        )

    @staticmethod
    def motion_token(control: Control):
        from .color import patch_token

        return patch_token(control)

    def sample_motion(self, frame: Frame, control: Control, active, report):
        """Sample a narrow strip in a separate connection during one gesture.

        This evidence can refine a brake report. It cannot authorize a post.
        Only run while the selected surface, grant and gesture are unchanged.
        """
        from .pixels import read_thumb

        surface = frame.surface
        if control.number:
            if not self.visual or not hasattr(self.visual, "read_strip"):
                return
            read_thumb = self.visual.read_strip
        if control.stepper:
            from .color import locate_color

            r = locate_color(frame.image, control)
            if not r:
                return
        else:
            r = control.rect.offset(-surface.bounds.x, -surface.bounds.y)
        x = r.x
        y, height = (r.y, r.h) if control.stepper else (r.center[1] - 12, 24)
        if (
            surface.scale != 1
            or x < 0
            or x + r.w > frame.image.width
            or y < 0
            or y + height > frame.image.height
            or r.w * height > 50000
            or (control.stepper and not self.numbers_only)
        ):
            return
        if self.region and not self.region.encloses(
            Rect(x + surface.bounds.x, y + surface.bounds.y, r.w, height)
        ):
            return
        if not control.stepper:
            try:
                if (
                    read_thumb(frame.image.crop((x, y, x + r.w, y + height)), control)
                    != control.value
                ):
                    return
            except Refused:
                return
        display_conn = display.Display()
        try:
            pixmap = display_conn.create_resource_object("pixmap", self._target(surface).pixmap.id)
            # Wake on real paint notifications as well as the periodic sample.
            # A timeout still gives us a pair bracketing a quiet cue.
            subscribed = False
            if display_conn.has_extension("DAMAGE"):
                with contextlib.suppress(error.XError, AttributeError):
                    display_conn.damage_query_version()
                    _win(display_conn, surface).damage_create(damage.DamageReportRawRectangles)
                    display_conn.sync()
                    subscribed = True
            while active():
                started = self.clock.now()
                _verify_surface(display_conn, surface)
                t0 = self.clock.now()
                raw = _image(pixmap, x, y, r.w, height)
                t1 = self.clock.now()
                if active() and t1 - t0 < 10_000_000:
                    strip = Image.frombytes("RGB", (r.w, height), raw, "raw", "BGRX")
                    with contextlib.suppress(Refused):
                        # Color readings are matched to independently verified
                        # numeric steps only at the end. Never store the crop.
                        reading = (
                            Frame.fingerprint(strip.tobytes())
                            if control.stepper
                            else read_thumb(strip, control)
                        )
                        report((t0 + t1) // 2, reading)
                delay = max(0.001, 0.008 - (self.clock.now() - started) / 1e9)
                if subscribed:
                    if not display_conn.pending_events():
                        select.select([display_conn.fileno()], [], [], delay)
                    for _ in range(min(display_conn.pending_events(), 128)):
                        display_conn.next_event()
                else:
                    time.sleep(delay)
        except (Refused, error.XError, OSError):
            return
        finally:
            display_conn.close()

    def calibrate(self, frame: Frame, control: Control) -> Control:
        from dataclasses import replace

        from .pixels import Rail, read_thumb

        b = frame.surface.bounds
        r = control.rect.offset(-b.x, -b.y)
        y = r.center[1]
        crop = frame.image.crop((r.x, y - 12, r.x + r.w, y + 12))
        if read_thumb(crop, control) != control.value:
            raise Refused("The thumb doesn't match the value")
        _, radius = Rail(0, r.w, 12).thumb(crop.convert("L"))
        return replace(control, rail=(control.rect.x + radius, control.rect.x + r.w - radius))

    def buttons(self):
        mask = self.writer.screen().root.query_pointer().mask
        return bool(mask & X.Button1Mask), bool(mask & (X.Button2Mask | X.Button3Mask))

    def pointer(self):
        q = self.writer.screen().root.query_pointer()
        return q.root_x, q.root_y

    def number_ready(self, frame: Frame, control: Control):
        return bool(self.visual_fields and frame.focused and self.visual.active(frame, control))

    def check(self, frame: Frame, control: Control | None, stroke: Stroke):
        self._target(frame.surface)
        if not self.guard or self.guard.proc.poll() is not None:
            raise Refused("Local input cleanup unavailable")
        if self.region and (
            frame.capture_region != self.region
            or not control
            or not covers(self.region, control)
            or stroke.kind not in (Kind.MOVE, Kind.DOWN, Kind.UP)
            or not stroke.point
            or not self.region.contains(stroke.point)
        ):
            raise Refused("Only pointer input inside the selected view is available")
        if control and control.number:
            from ..numeric import check_stroke

            if self.ax or self.region or not self.visual or not self.visual_fields:
                raise Refused("This window has no visual numeric grant")
            if not self.number_ready(frame, control):
                raise Refused("The active numeric field is not visible")
            check_stroke(control, stroke)
        elif self.visual_fields:
            raise Refused("Only the selected numeric controls are available")
        if self.numbers_only and stroke.kind not in (Kind.FOCUS, Kind.SET, Kind.RESTORE_GROUP):
            raise Refused("Only numeric adjustments are available here")
        if stroke.reviewed or stroke.kind == Kind.TAP:
            if not (
                stroke.reviewed
                and self.ax
                and frame.surface in self.review_windows
                and frame.state
                and frame.state == _state(frame.controls)
                and stroke.kind in (Kind.TAP, Kind.PRESS, Kind.KEY)
            ):
                raise Refused("No local review binding")
            # Outside the dispatch lock. A physical stop can invalidate the
            # ticket while the accessibility bridge is busy.
            current = self.ax.read(frame.surface, text_access=True, inspect_menu=True)
            if _state(current) != frame.state:
                raise Refused("Review expired because the contents changed")
        if stroke.kind in (Kind.SET, Kind.RESTORE_GROUP):
            if not self.ax or not control or not control.ref:
                raise Refused("No native value interface")
            if (
                control.low is None
                or control.high is None
                or not control.low <= stroke.value <= control.high
            ):
                raise Refused("Outside slider limits")
            if self.numbers_only:
                current = self.ax.read(frame.surface)
                if current != frame.controls:
                    raise Refused("The current selection or numbers have changed")
        if stroke.kind == Kind.RESTORE_GROUP:
            from .color import HSL8

            old = stroke.original
            if not (
                frame.surface in self.rgba_windows
                and control
                and old
                and old.anchor == control.anchor
                and old.value == stroke.value
                and isinstance(control.linked, HSL8)
                and control.linked.field
                and isinstance(old.linked, HSL8)
                and old.linked.field == control.linked.field
                and control.linked.restore(control.name, old.linked) is None
                and not stroke.text
                and not stroke.keys
                and stroke.point is None
            ):
                raise Refused("No matching exact color checkpoint")
        if stroke.kind == Kind.PRESS:
            if not self.ax or not control or not control.ref:
                raise Refused("No native press interface")
            self.ax.validate_activation(control)
        if stroke.kind in (Kind.TEXT, Kind.KEY):
            self._keycodes(stroke)

    def _uncovered(self, w, rect: Rect):
        """Check occlusion independently of window-scoped capture.

        Composite shows the selected app even behind a different window.
        Never read the covering window. Inspect stacking and geometry under
        the server grab, including transients that do not take focus.
        """
        stack = self.writer.screen().root.query_tree().children
        above = 0
        for sibling in reversed(stack):
            if sibling.id == w.id:
                return
            if sibling.id == self.overlay.id:
                continue
            above += 1
            if above > 48:
                raise Refused("Cannot establish visibility within the window budget")
            if sibling.get_attributes().map_state != X.IsViewable:
                continue
            g = sibling.get_geometry()
            if (
                g.x < rect.x + rect.w
                and g.y < rect.y + rect.h
                and g.x + g.width + 2 * g.border_width > rect.x
                and g.y + g.height + 2 * g.border_width > rect.y
            ):
                raise Blocked(Block.OCCLUDED, "The target is covered. Uncover it first.")
        raise Refused("The selected window is no longer visible")

    def _match_pixels(self, frame: Frame, control: Control):
        # Compare current rendered target with the exact region used for grounding.
        if control.number and control.number.wheel:
            r = control.rect
            self._match_region(frame, r, caret=control.number.rect.offset(-r.x, -r.y))
        else:
            self._match_region(frame, control.rect)

    def _match_region(self, frame: Frame, rect: Rect, *, caret: Rect | None = None):
        if self.region and not self.region.encloses(rect):
            raise Refused("Cannot compare pixels outside your selected region")
        r = rect.offset(-frame.surface.bounds.x, -frame.surface.bounds.y)
        pixmap = self.writer.create_resource_object("pixmap", self._target(frame.surface).pixmap.id)
        if r.w * r.h > 1_000_000:
            raise Refused("Select a smaller target for visual confirmation")
        raw = _image(pixmap, *r.xywh)
        expected = frame.image.crop((r.x, r.y, r.x + r.w, r.y + r.h))
        actual = Image.frombytes("RGB", (r.w, r.h), raw, "raw", "BGRX")
        if actual.tobytes() != expected.tobytes():
            if caret and caret_only(expected, actual, caret):
                raise CaretRepaint("Recheck the number after a cursor blink")
            raise Blocked(Block.PIXELS, "The control changed before input")

    def _keycodes(self, stroke: Stroke):
        codes = []
        if stroke.kind == Kind.TEXT:
            if len(stroke.text) != 1 or not 32 <= ord(stroke.text) <= 126:
                raise Refused("The X11 text path supports printable US keyboard characters")
            for code, index in self.writer.keysym_to_keycodes(ord(stroke.text)):
                if index in (0, 1):
                    if index:
                        codes.append(self.writer.keysym_to_keycode(XK.XK_Shift_L))
                    codes.append(code)
                    break
            if not codes:
                raise Refused("No matching key in the current layout")
        else:
            names = {
                "ctrl": "Control_L",
                "shift": "Shift_L",
                "alt": "Alt_L",
                "return": "Return",
                "escape": "Escape",
                "backspace": "BackSpace",
                "space": "space",
                "tab": "Tab",
                "left": "Left",
                "right": "Right",
                "up": "Up",
                "down": "Down",
                "end": "End",
                "home": "Home",
                "f5": "F5",
                "delete": "Delete",
            }
            for key in stroke.keys:
                sym = XK.string_to_keysym(names.get(key, key))
                code = self.writer.keysym_to_keycode(sym)
                if not code:
                    raise Refused("Unknown key")
                codes.append(code)
        return codes

    def _inject(self, event, detail=0, point=None):
        if self.before_input:
            self.before_input(event, detail, point)
        x, y = point or (0, 0)
        xtest.fake_input(self.writer, event, detail, x=x, y=y)

    def _ungrab(self):
        if self._grabbed:
            self._grabbed = False
            self.writer.ungrab_server()
            self.writer.sync()

    @contextlib.contextmanager
    def reserve_input(self, frame: Frame, control: Control | None, stroke: Stroke):
        """Hold only this private X server stable, without owning the stop lock.

        No injection is available during the checks. Gate.post must still
        validate its epoch, lifetime and hold again before calling post.
        """
        with self._writer_lock:
            if self._grabbed or not self.guard:
                raise Refused("Cannot reserve the selected window")
            self.writer.grab_server()
            self._grabbed = True
            try:
                checked = self._inspect(frame, control, stroke)
                self._prepared = (threading.get_ident(), frame, control, stroke, checked)
                yield
            finally:
                self._prepared = None
                self._ungrab()

    def _inspect(self, frame: Frame, control: Control | None, stroke: Stroke):
        conn = self.writer
        guard = self.guard
        w = _verify_surface(conn, frame.surface, stroke.kind != Kind.FOCUS)
        mask = conn.screen().root.query_pointer().mask
        ours = guard.packet == bytes((1,))
        if bool(mask & X.Button1Mask) != ours or mask & (
            X.Button2Mask | X.Button3Mask | X.Button4Mask | X.Button5Mask
        ):
            raise Blocked(Block.BUSY, "Another input is active")
        if mask & (X.ShiftMask | X.ControlMask | X.Mod1Mask | X.Mod4Mask | X.LockMask):
            raise Blocked(Block.MODIFIERS, "Release modifier keys first")
        if stroke.point is not None:
            x, y = stroke.point
            hit = w.translate_coords(conn.screen().root, x, y)
            root_child = conn.screen().root.translate_coords(conn.screen().root, x, y).child
            if (
                root_child != w
                or not 0 <= hit.x < frame.surface.bounds.w
                or not 0 <= hit.y < frame.surface.bounds.h
            ):
                raise Blocked(Block.OCCLUDED, "Target is covered")
            if (
                stroke.kind in (Kind.DOWN, Kind.UP)
                or (control and control.number and stroke.kind == Kind.SCROLL)
            ) and self.pointer() != stroke.point:
                raise Blocked(Block.POINTER, "Pointer moved")
        if stroke.reviewed or self.numbers_only:
            self._uncovered(w, frame.surface.bounds)
        elif control and stroke.kind in (Kind.SET, Kind.PRESS, Kind.KEY, Kind.TEXT):
            self._uncovered(w, control.rect)
        if stroke.reviewed:
            # Fail closed on a changed visible payload up to the enqueue.
            # No display-server transaction can recall a delivered event.
            pixmap = conn.create_resource_object("pixmap", self._target(frame.surface).pixmap.id)
            width, height = frame.image.size
            if (
                width * height > 1_000_000
                or Frame.fingerprint(_image(pixmap, 0, 0, width, height)) != frame.digest
            ):
                raise Refused("The review surface changed")
        elif control and (
            stroke.kind in (Kind.DOWN, Kind.SET, Kind.PRESS, Kind.RESTORE_GROUP)
            or (control.number and stroke.kind in (Kind.SCROLL, Kind.TEXT, Kind.KEY))
            or (stroke.kind == Kind.KEY and control.role == Role.CANVAS)
            or (ours and control.role == Role.CANVAS and control.guard_regions)
        ):
            # The drawing itself can change during a drag. The selected
            # tool strip may not. Recheck it on every intermediate post.
            if not (ours and stroke.kind in (Kind.MOVE, Kind.UP)):
                self._match_pixels(frame, control)
            if control.guard_regions:
                regions = control.guard_regions
                if len(regions) > 4 or sum(r.w * r.h for r in regions) > 1_000_000:
                    raise Refused("Too many visual dependencies")
                self._uncovered(w, frame.surface.bounds)
                for region in regions:
                    if not frame.surface.bounds.encloses(region):
                        raise Refused("View outside the selected window")
                    self._match_region(frame, region)
            if stroke.kind == Kind.RESTORE_GROUP:
                self._match_region(frame, control.linked.field.rect)
        codes = []
        if stroke.kind in (Kind.KEY, Kind.TEXT):
            codes = self._keycodes(stroke)
            if any(conn.query_keymap()):
                raise Blocked(Block.BUSY, "Another key is held")
        return w, ours, codes

    def post(self, frame: Frame, control: Control | None, stroke: Stroke, ticket: Ticket):
        ready = self._prepared
        if (
            not self._grabbed
            or not ready
            or ready[0] != threading.get_ident()
            or ready[1] is not frame
            or ready[2] is not control
            or ready[3] is not stroke
        ):
            raise Refused("No matching input reservation")
        self._prepared = None
        w, ours, codes = ready[4]
        guard = self.guard
        try:
            if not guard or guard.proc.poll() is not None:
                raise Refused("Local input cleanup unavailable")
            if self.clock.now() >= ticket.expires_ns or ticket.fence != self.fence:
                raise Blocked(Block.EXPIRED, "Input deadline expired")
            match stroke.kind:
                case Kind.RESTORE_GROUP:
                    self.ax.restore_hex(stroke.original)
                case Kind.SET | Kind.PRESS:
                    assert self.ax and control
                    self.ax.post(control, stroke.value if stroke.kind == Kind.SET else None)
                case Kind.FOCUS:
                    w.configure(stack_mode=X.Above)
                    w.set_input_focus(X.RevertToParent, X.CurrentTime)
                case Kind.MOVE:
                    if ours:
                        guard.arm(1)
                    self._inject(X.MotionNotify, point=stroke.point)
                case Kind.DOWN:
                    guard.arm(stroke.button)
                    self._inject(X.ButtonPress, stroke.button)
                case Kind.UP:
                    self._inject(X.ButtonRelease, stroke.button)
                case Kind.TAP:
                    self._inject(X.MotionNotify, point=stroke.point)
                    guard.arm(stroke.button)
                    try:
                        self._inject(X.ButtonPress, stroke.button)
                    finally:
                        self._inject(X.ButtonRelease, stroke.button)
                case Kind.SCROLL:
                    button = 4 if stroke.value > 0 else 5
                    guard.arm(button)
                    self._inject(X.ButtonPress, button)
                    self._inject(X.ButtonRelease, button)
                case Kind.KEY | Kind.TEXT:
                    guard.arm(keys=codes)
                    pressed = []
                    try:
                        for code in codes:
                            pressed.append(code)
                            self._inject(X.KeyPress, code)
                    finally:
                        for code in reversed(pressed):
                            self._inject(X.KeyRelease, code)
        finally:
            self._ungrab()
        if stroke.kind in (Kind.UP, Kind.SCROLL, Kind.KEY, Kind.TEXT, Kind.TAP):
            guard.arm()

    def release(self, button: int):
        with self._writer_lock:
            self._release(button)

    def _release(self, button: int):
        if not self.guard or self.guard.packet != bytes((button,)):
            return
        conn = self.writer
        conn.grab_server()
        try:
            if conn.screen().root.query_pointer().mask & X.Button1Mask:
                self._inject(X.ButtonRelease, button)
        finally:
            conn.ungrab_server()
            conn.sync()
        if self.guard.proc.poll() is None:
            self.guard.arm()

    def close(self):
        if self.guard:
            self.guard.close()
        if self.watch:
            self.watch.close()
        self.overlay.close()
        if self.ax:
            self.ax.close()
        for target in self.targets.values():
            target.pixmap.free()
        self.reader.close()
        self.writer.close()
