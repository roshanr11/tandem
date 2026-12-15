"""An X Shape overlay. No input region. Captures come from the target's pixmap."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFont
from Xlib import X, display
from Xlib.ext import shape

from ..types import Mark, Rect

ACCENT = {"mint": "#91EBD6", "gold": "#FFD27F", "rose": "#FFAFBF"}
DARK = "#11252B"


def position(mark: Mark, tw: int, th: int):
    """Return a label and leader path in local pixels, clear of the input itself."""
    bounds = mark.surface.bounds
    r = mark.rect.offset(-bounds.x, -bounds.y)
    w, h = bounds.w, bounds.h
    cx, cy = r.center
    left = max(4, min(w - tw - 4, cx - tw // 2))
    # A number field often has a gradient or rail next to it. Route the
    # leader along the margin of that column and leave every row readable.
    if mark.column:
        block = mark.column.offset(-bounds.x, -bounds.y)
        if block.w >= w // 4 and r.x > tw + 32:
            # A roomy left gutter is clearer than crossing the whole stack.
            top = max(4, min(h - th - 4, cy - th // 2))
            left = r.x - tw - 28
            return Rect(left, top, tw, th), [(r.x - 5, cy), (left + tw - 4, cy)]
        top = block.y + block.h + 6
        if top + th + 4 > h:
            top = block.y - th - 6
        if 4 <= top <= h - th - 4:
            right = r.x + r.w
            if block.w >= w // 4 and r.x > 15:
                x = r.x - 11
                edge = r.x - 5
            elif right + 11 < w - 3:
                x = right + 11
                edge = right + 5
            elif r.x > 15:
                x = r.x - 11
                edge = r.x - 5
            else:
                x = edge = 0
            if x:
                left = max(4, min(w - tw - 4, left))
                foot = max(left + 7, min(left + tw - 7, x))
                mid = top + th // 2
                return Rect(left, top, tw, th), [(edge, cy), (x, cy), (x, mid), (foot, mid)]
    if r.x > tw + 32 or w - r.x - r.w > tw + 32:
        # A wide inspector usually sits beside a larger preview. If
        # either side fits, leave the larger uninterrupted area visible.
        right = w - r.x - r.w
        if r.w >= w // 4 and min(r.x, right) > tw + 32:
            on_left = r.x <= right
        else:
            on_left = r.x > right
        top = max(4, min(h - th - 4, cy - th // 2))
        left = r.x - tw - 28 if on_left else r.x + r.w + 28
        side = left + tw - 4 if on_left else left + 4
        edge = r.x - 5 if on_left else r.x + r.w + 5
        return Rect(left, top, tw, th), [(edge, cy), (side, cy)]
    above = r.y >= th + 21
    top = r.y - th - 15 if above else r.y + r.h + 15
    if top + th > h - 3 or top < 3:
        return None, []
    x = max(left + 9, min(left + tw - 9, cx))
    edge = r.y - 4 if above else r.y + r.h + 4
    return Rect(left, top, tw, th), [(cx, edge), (x, top + th - 4 if above else top + 4)]


def paint(mark: Mark):
    """Construct only the visible bands. Everything else is a hole in the window."""
    bounds = mark.surface.bounds
    width, height = bounds.w, bounds.h
    r = mark.rect.offset(-bounds.x, -bounds.y)
    accent = "#C1CBD3" if mark.provisional else ACCENT[mark.tint]
    img = Image.new("RGB", (width, height), DARK)
    canvas = ImageDraw.Draw(img)
    size = 19 if mark.large else 15
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        font = ImageFont.load_default(size)
    caption = mark.caption[:90]
    while caption and canvas.textlength(caption, font) > width - 55:
        caption = caption[:-1]
    tw = math.ceil(canvas.textlength(caption, font)) + 32
    th = 38 if mark.large else 34
    label, line = position(mark, tw, th)
    rects = []

    def band(x, y, w, h):
        x1, y1 = min(width, x + w), min(height, y + h)
        x, y = max(0, x), max(0, y)
        if x < x1 and y < y1:
            rects.append((x, y, x1 - x, y1 - y))

    if caption and label:
        for a, b in zip(line, line[1:], strict=False):
            band(
                min(a[0], b[0]) - 2, min(a[1], b[1]) - 2, abs(b[0] - a[0]) + 5, abs(b[1] - a[1]) + 5
            )
        canvas.line(line, fill=DARK, width=5, joint="curve")
        canvas.line(line, fill=accent, width=3, joint="curve")
        x, y, tw, th = label.xywh
        radius = 11
        for i in range(radius):
            inset = round(radius - math.sqrt(radius**2 - (radius - i - 0.5) ** 2))
            band(x + inset, y + i, tw - 2 * inset, 1)
            band(x + inset, y + th - i - 1, tw - 2 * inset, 1)
        band(x, y + radius, tw, th - 2 * radius)
        canvas.rounded_rectangle((x, y, x + tw - 1, y + th - 1), radius, accent, DARK, 2)
        canvas.text(label.center, caption, fill=DARK, font=font, anchor="mm")

    # A paired light and dark outline stays legible over both paper and ink.
    weight = 4 if mark.large else 3
    pad = weight + 2
    x, y, w, h = r.x - pad, r.y - pad, r.w + 2 * pad, r.h + 2 * pad
    for left in (x, x + w - pad - 2):
        band(left, y, pad + 2, h)
    for top in (y, y + h - pad - 2):
        band(x, top, w, pad + 2)
    canvas.rounded_rectangle((x, y, x + w - 1, y + h - 1), 7, outline=DARK, width=weight + 2)
    canvas.rounded_rectangle((x + 1, y + 1, x + w - 2, y + h - 2), 6, outline=accent, width=weight)
    return img, rects


class Overlay:
    def __init__(self):
        self.conn = display.Display()
        self.root = self.conn.screen().root
        self.window = None
        self.pixmap = None
        self.mark: Mark | None = None

    @property
    def id(self):
        return self.window.id if self.window else None

    def clear(self):
        visible = self.window is not None
        if self.window:
            self.window.destroy()
            self.window = None
        if self.pixmap:
            self.pixmap.free()
            self.pixmap = None
        self.mark = None
        if visible:
            # The writer uses a separate X connection. Complete unmapping
            # before a later visibility check can see our own retired window.
            self.conn.sync()

    def draw(self, mark: Mark):
        bounds = mark.surface.bounds
        screen = self.conn.screen()
        img, rects = paint(mark)
        pixmap = self.root.create_pixmap(bounds.w, bounds.h, screen.root_depth)
        gc = pixmap.create_gc()
        try:
            # Put only the shaped bands. Stay under the X packet limit.
            for x, y, w, h in rects:
                step = max(1, 48000 // w)
                for offset in range(0, h, step):
                    rows = min(step, h - offset)
                    tile = img.crop((x, y + offset, x + w, y + offset + rows))
                    pixmap.put_image(
                        gc,
                        x,
                        y + offset,
                        w,
                        rows,
                        X.ZPixmap,
                        screen.root_depth,
                        0,
                        tile.tobytes("raw", "BGRX"),
                    )
        finally:
            gc.free()

        if self.mark and self.mark.surface != mark.surface:
            self.clear()
        # On revision the same click-through window swaps its backing image.
        # No momentary unmap, no second overlay and no focus transfer.
        live = self.window is not None
        if not live:
            self.window = self.root.create_window(
                *bounds.xywh,
                0,
                screen.root_depth,
                X.InputOutput,
                X.CopyFromParent,
                override_redirect=1,
                background_pixmap=pixmap,
            )
            self.window.set_wm_name("Tandem cue")
            self.window.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
        else:
            self.window.change_attributes(background_pixmap=pixmap)
        self.window.shape_rectangles(shape.SO.Set, shape.SK.Bounding, X.Unsorted, 0, 0, rects)
        if live:
            self.window.clear_area()
        else:
            self.window.map()
        if self.pixmap:
            self.pixmap.free()
        self.pixmap = pixmap
        self.mark = mark
        self.conn.sync()

    def close(self):
        self.clear()
        self.conn.close()
