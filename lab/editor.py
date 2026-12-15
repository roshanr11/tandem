"""Cove. A small, standalone Qt image editor used as a black-box desktop target."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QEvent, QIODevice, Qt
from PySide6.QtGui import QFont, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QVBoxLayout,
    QWidget,
)

from lab.print import headland

STYLE = """
QWidget { background: #191c20; color: #ebecee; font: 16px "Open Sans"; }
QFrame#panel, #panel * { background-color: #22262b; }
QFrame#strip, #strip * { background-color: #25292f; }
QPushButton, #strip QPushButton, #panel QPushButton {
    color: #e2e4e9; background-color: #30353d; border: 1px solid #40454b;
    border-radius: 7px; padding: 7px 16px; font: 600 14px "Open Sans";
}
QPushButton:hover, #strip QPushButton:hover, #panel QPushButton:hover { background-color: #424952; }
QPushButton:focus, #strip QPushButton:focus, #panel QPushButton:focus { border: 1px solid #8de5e3; }
#strip QPushButton#save { background: #fdc28a; color: #2c1b13; border: 1px solid #ffd2ab; }
#strip QPushButton#save:hover { background: #ffd8ae; }
QLabel#subtle { color: #a7aeb9; font-size: 13px; }
QLabel#title { font-size: 20px; font-weight: 650; }
QLabel#number { color: #ffd3a9; font: 600 17px "Open Sans"; }
QLabel#name { font: 600 17px "Open Sans"; }
QLabel#wordmark { color: #ffd2a8; font: 700 22px "Open Sans"; }
QSlider:horizontal { min-height: 26px; }
QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: #535b67; }
QSlider::sub-page:horizontal { background: #fdc28a; border-radius: 3px; }
QSlider::handle:horizontal {
    background: #fbf3e9; width: 16px; height: 16px; margin: -5px 0; border-radius: 8px;
}
QSlider::handle:horizontal:focus { background: #8de5e3; }
"""


def png(image: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buf, "PNG"):
        raise ValueError("PNG encoder unavailable")
    return bytes(buf.data())


def label(text: str, style: str = "") -> QLabel:
    q = QLabel(text)
    q.setTextFormat(Qt.TextFormat.PlainText)
    q.setObjectName(style)
    return q


class Scale(QSlider):
    """Absolute clicks on the rail, normal native drag and keyboard behavior."""

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderHandle, self
        )
        if not handle.contains(event.position().toPoint()):
            self.setValue(
                QStyle.sliderValueFromPosition(
                    self.minimum(),
                    self.maximum(),
                    event.position().toPoint().x() - handle.width() // 2,
                    self.width() - handle.width(),
                )
            )
        super().mousePressEvent(event)


class Preview(QWidget):
    def __init__(self):
        super().__init__()
        self.pixmap = QPixmap()
        self.setMinimumSize(560, 380)
        self.setAccessibleName("Image preview")

    def paintEvent(self, _event):
        if self.pixmap.isNull():
            return
        size = self.pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        rect = self.rect()
        rect.setSize(size)
        rect.moveCenter(self.rect().center())
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(rect, self.pixmap)
        if self.painted:
            self.painted()


class Editor(QWidget):
    def __init__(
        self,
        path: Path,
        seed: int,
        audit: Path | None,
        delayed: int = 0,
        labels=None,
        *,
        compact=False,
    ):
        super().__init__()
        self.path = path
        self.audit = audit
        self.delay = delayed
        self.reloading = False
        self.values = {"Saturation": 0, "Exposure": 0, "Warmth": 0}
        self.undo: list[dict[str, int]] = []
        self.sliders: dict[str, Scale] = {}
        self.numbers: dict[str, QLabel] = {}
        self.setWindowTitle(f"{path.stem} — Cove")
        self.setMinimumSize(968, 380 if compact else 612)
        rng = random.Random(seed)
        self.resize(1170 + rng.randrange(0, 68), 690 + rng.randrange(0, 28))
        self.move(48 + rng.randrange(10, 58), 22 + rng.randrange(0, 26))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QFrame()
        top.setObjectName("strip")
        tools = QHBoxLayout(top)
        tools.setContentsMargins(26, 7 if compact else 13, 20, 7 if compact else 13)
        tools.setSpacing(10)
        tools.addWidget(label("◒  Cove", "wordmark"))
        tools.addSpacing(18)
        tools.addWidget(label(path.stem, "name"))
        tools.addStretch()
        self.status = label("New image", "subtle")
        tools.addWidget(self.status)
        tools.addSpacing(12)
        for name, action, shortcut in [
            ("Undo", self.revert, "Ctrl+Z"),
            ("Reopen", self.load, "F5"),
            ("Save", self.save, "Ctrl+S"),
        ]:
            button = QPushButton(name)
            button.setObjectName(name.lower())
            button.clicked.connect(action)
            button.setToolTip(f"{name}  {shortcut}")
            tools.addWidget(button)
            QShortcut(QKeySequence(shortcut), self, activated=action)
        layout.addWidget(top)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(0)
        layout.addLayout(bottom, 1)

        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(rng.randint(342, 384))
        opts = QVBoxLayout(panel)
        opts.setContentsMargins(*((24, 10, 24, 10) if compact else (30, 28, 30, 26)))
        opts.setSpacing(0)
        opts.addWidget(label("Adjustments", "title"))
        if not compact:
            opts.addSpacing(6)
            opts.addWidget(label("Light & color", "subtle"))
        gap = rng.randint(26, 42)
        opts.addSpacing(8 if compact else gap)
        captions = dict(zip(self.values, labels or self.values, strict=True))
        names = list(self.values)
        rng.shuffle(names)
        for name in names:
            row = QHBoxLayout()
            caption = label(captions[name], "name")
            row.addWidget(caption)
            row.addStretch()
            self.numbers[name] = label("0", "number")
            row.addWidget(self.numbers[name])
            opts.addLayout(row)
            opts.addSpacing(2 if compact else 8)
            slider = Scale(Qt.Orientation.Horizontal)
            slider.setAccessibleName(captions[name])
            slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            caption.setBuddy(slider)
            bound = 3 if name == "Exposure" else 50
            slider.setRange(-bound, bound)
            slider.setPageStep(1 if bound == 3 else 5)
            slider.valueChanged.connect(lambda v, n=name: self.adjust(n, v))
            self.sliders[name] = slider
            opts.addWidget(slider)
            endpoints = QHBoxLayout()
            endpoints.addWidget(label(str(-bound), "subtle"))
            endpoints.addStretch()
            endpoints.addWidget(label(str(bound), "subtle"))
            opts.addLayout(endpoints)
            opts.addSpacing(8 if compact else 30)
        opts.addStretch()
        reset = QPushButton("Reset adjustments")
        reset.clicked.connect(self.reset_values)
        opts.addWidget(reset)
        preview_col = QVBoxLayout()
        self.preview = Preview()
        if compact:
            preview_col.setContentsMargins(22, 11, 22, 10)
            self.preview.setMinimumSize(468, 234)
        else:
            preview_col.setContentsMargins(34, 24, 34, 19)
        self.preview.painted = (
            (lambda: self.log("paint", values=self.values)) if self.audit else None
        )
        preview_col.addWidget(self.preview, 1)
        caption = QHBoxLayout()
        caption.addWidget(label("960 × 600 px     /     RGB", "subtle"))
        caption.addStretch()
        caption.addWidget(label("Fit to window", "subtle"))
        preview_col.addLayout(caption)

        if rng.random() < 0.25:
            bottom.addWidget(panel)
            bottom.addLayout(preview_col, 1)
        else:
            bottom.addLayout(preview_col, 1)
            bottom.addWidget(panel)

        if path.exists():
            self.load()
        else:
            self.source = headland(seed)
            self.prepare()
            self.render()
        QApplication.instance().installEventFilter(self)

    def prepare(self):
        self.source = self.source.convertToFormat(QImage.Format.Format_RGB888)
        self.rgb = (
            np.frombuffer(self.source.constBits(), np.uint8).reshape(600, 960, 3).astype("float32")
        )
        self.gray = (self.rgb * np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)).sum(
            2, keepdims=True
        )
        self.chroma = self.rgb - self.gray

    def log(self, kind: str, **data):
        if self.audit:
            with self.audit.open("a", encoding="utf-8") as f:
                print(json.dumps({"t": time.monotonic_ns(), "kind": kind, **data}), file=f)

    def eventFilter(self, obj, event):
        if self.audit and event.spontaneous() and isinstance(obj, QWidget):
            if event.type() in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseMove,
            ):
                self.log(
                    event.type().name,
                    x=event.globalPosition().x(),
                    y=event.globalPosition().y(),
                    button=event.button().value,
                    name=obj.accessibleName(),
                )
            elif event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                self.log(
                    event.type().name,
                    key=event.key(),
                    mod=event.modifiers().value,
                    name=obj.accessibleName(),
                )
            elif event.type() == QEvent.Type.Wheel:
                self.log("Wheel", name=obj.accessibleName())
        return False

    def render(self):
        for name, value in self.values.items():
            self.numbers[name].setText(str(value))
        delta = self.values["Warmth"] * np.array([1.2, 0.1, -1.1], np.float32)
        data = self.gray + self.chroma * (1 + self.values["Saturation"] / 50)
        data += delta
        data *= 2 ** self.values["Exposure"]
        self.result = QImage(
            np.clip(data, 0, 255).astype("uint8").tobytes(),
            960,
            600,
            3 * 960,
            QImage.Format.Format_RGB888,
        ).copy()
        self.preview.pixmap = QPixmap.fromImage(self.result)
        self.preview.update()

    def adjust(self, name: str, value: int):
        if self.reloading or self.values[name] == value:
            return
        if self.delay:
            time.sleep(self.delay / 1000)
        self.undo.append(self.values.copy())
        self.values[name] = value
        self.log("change", name=name, value=value)
        self.render()
        self.status.setText("Edited")

    def set_values(self, values: dict[str, int]):
        self.reloading = True
        try:
            for k, control in self.sliders.items():
                v = values[k]
                if type(v) is not int or not control.minimum() <= v <= control.maximum():
                    raise ValueError("Invalid adjustment")
                control.setValue(v)
            self.values = values.copy()
            self.render()
        finally:
            self.reloading = False

    def revert(self):
        if self.undo:
            self.set_values(self.undo.pop())
            self.status.setText("Undone")

    def reset_values(self):
        self.undo.append(self.values.copy())
        self.set_values(dict.fromkeys(self.values, 0))
        self.status.setText("Reset")

    def save(self):
        # Atomic because the runner may be watching for this file.
        image = png(self.result)
        doc = {
            "v": 1,
            "adjustments": self.values,
            "base": base64.b64encode(png(self.source)).decode(),
            "rendered": base64.b64encode(image).decode(),
            "sha256": hashlib.sha256(image).hexdigest(),
        }
        tmp = self.path.with_suffix(".writing")
        tmp.write_text(json.dumps(doc))
        os.replace(tmp, self.path)
        self.status.setText("Saved")
        self.log("save", sha256=doc["sha256"])

    def load(self):
        if not self.path.is_file():
            self.status.setText("Save first")
            return
        doc = json.loads(self.path.read_text())
        self.source = QImage.fromData(base64.b64decode(doc["base"]), "PNG")
        self.prepare()
        self.set_values(doc["adjustments"])
        self.undo.clear()
        checksum = hashlib.sha256(png(self.result)).hexdigest()
        if doc["sha256"] != checksum:
            raise ValueError("Rendered image disagrees with saved adjustments")
        self.log("reopen", sha256=checksum, values=self.values)
        self.status.setText("Reopened")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path)
    parser.add_argument("--seed", type=int, default=5)
    parser.add_argument(
        "--audit", type=Path, help="Synthetic trials only. Never enable on personal documents."
    )
    parser.add_argument("--render-delay", type=int, default=0)
    parser.add_argument("--staged", action="store_true", help="Leave room for the control panel")
    parser.add_argument("--labels", nargs=3, help="Three alternative inspector names")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Cove")
    app.setStyle("Fusion")
    app.setFont(QFont("Open Sans", 11))
    app.setStyleSheet(STYLE)
    area = app.primaryScreen().availableGeometry()
    compact = args.staged and area.height() < 876
    win = Editor(
        args.document, args.seed, args.audit, args.render_delay, args.labels, compact=compact
    )
    if args.staged:
        width = min(1224, area.width() - 32)
        height = min(646, area.height() - 230)
        win.setGeometry((area.width() - width) // 2, 12 if compact else 24, width, height)
    win.show()
    win.activateWindow()
    app.exec()


if __name__ == "__main__":
    main()
