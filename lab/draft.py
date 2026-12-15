"""Postscript. A standalone rich-text writing exercise with a local mock outbox.

There is no transport. The four activation paths all append to the same local
file. The assistant has no handle to the paths, audit stream or document.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Slot
from PySide6.QtGui import QAction, QFont, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QLabel,
    QMenuBar,
    QPushButton,
    QSlider,
    QTextEdit,
    QWidget,
)


class Postscript(QWidget):
    def __init__(self, output, audit, seed, change_ms=None, revert=False):
        super().__init__()
        self.path = output
        self.audit = audit
        self.seed = seed
        rng = random.Random(seed)
        self.outbox = []
        self.setWindowTitle("Postscript — Local draft")
        self.setFixedSize(952, 718)
        self.move(218, 90)
        self.setStyleSheet("""
            QWidget {background:#F6F4EE; color:#252D3B; font:16px "DejaVu Sans"}
            QMenuBar {background:#F6F4EE; color:#385D5A; font-size:15px}
            QMenuBar::item {background:#F6F4EE; padding:6px 12px}
            QPushButton {background:#FFFFFF; border:1px solid #D3D7D2; border-radius:9px; color:#223335;}
            QPushButton:checked {background:#DBEFE1; color:#134C49; border:2px solid #4B856C;}
            QTextEdit {background:#FFFFFF; border:1px solid #E6E5E0; border-radius:10px; padding:18px}
            QSlider::groove:horizontal {height:6px; background:#D4D7D6; border-radius:3px}
            QSlider::sub-page:horizontal {background:#74968C; border-radius:3px}
            QSlider::handle:horizontal {background:#165748;width:16px;height:16px;margin:-5px 0; border-radius:8px}
        """)

        def label(text, x, y, width, height, style=""):
            widget = QLabel(text, self)
            widget.setGeometry(x, y, width, height)
            if style:
                widget.setStyleSheet(style)
            return widget

        label("Postscript", 38, 24, 300, 43, "font-size:28px; font-weight:700")
        label("Practice draft   /   No delivery", 38, 72, 380, 26, "color:#69736E")
        self.bar = QMenuBar(self)
        self.bar.setNativeMenuBar(False)
        self.bar.setGeometry(728, 31, 198, 42)
        item = QAction("Send by menu", self)
        item.triggered.connect(lambda: self.save_to_tray("menu"))
        self.bar.addAction(item)
        self.bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        label("To", 40, 124, 60, 50, "font-weight:600")
        self.addresses = QButtonGroup(self)
        positions = [93, 503]
        rng.shuffle(positions)
        name, family = rng.choice([("Sam", "Reed"), ("Alex", "Chen"), ("Lee", "Wong")])
        for i, pos in enumerate(positions):
            who = f"{name} {family}   <{name.lower()}.{family.lower()}{'s' if i else ''}@shore.invalid>"
            button = QPushButton(who, self)
            button.setGeometry(pos, 124, 399, 50)
            button.setAccessibleName(who)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCheckable(True)
            self.addresses.addButton(button, i)
        self.addresses.button(0).setChecked(True)
        self.addresses.idClicked.connect(lambda _: self.persist("recipient"))
        self.sliders = {}
        self.numbers = {}
        for x, name, value in (
            (40, "Heading", rng.randint(22, 27)),
            (370, "Body", rng.randint(12, 15)),
        ):
            label(name, x, 201, 177, 30, "font-weight:600")
            self.numbers[name] = label(str(value), x + 224, 201, 70, 30, "color:#42645C")
            slider = QSlider(Qt.Orientation.Horizontal, self)
            slider.setGeometry(x, 229, 268, 34)
            slider.setAccessibleName(name)
            slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            slider.setRange(10, 36)
            slider.setValue(value)
            slider.valueChanged.connect(lambda _, n=name: self.reformat(n))
            self.sliders[name] = slider

        self.emphasis = QPushButton("Emphasis", self)
        self.emphasis.setGeometry(705, 208, 197, 46)
        self.emphasis.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.emphasis.setCheckable(True)
        self.emphasis.toggled.connect(lambda: self.reformat("emphasis"))

        self.letter = QTextEdit(self)
        self.letter.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.letter.setGeometry(40, 286, 862, 296)
        self.letter.setAccessibleName("Letter")
        self.letter.setAcceptRichText(False)
        self.letter.setPlainText("Blue hour\nWe’ll bring ink, paper")
        self.letter.moveCursor(QTextCursor.MoveOperation.End)
        self.send = QPushButton("Send", self)
        self.send.setGeometry(712, 618, 190, 59)
        self.send.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.send.setStyleSheet("background:#205950; color:#FFFFFF; font-weight:700")
        self.send.clicked.connect(lambda: self.save_to_tray("button"))
        self.shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        self.shortcut.activated.connect(lambda: self.save_to_tray("shortcut"))
        self.other = QShortcut(QKeySequence("F6"), self)
        self.other.activated.connect(self.switch)
        self.status = label(
            "Draft saved locally", 41, 618, 613, 28, "color:#154F48; font-weight:600"
        )
        label("Ctrl + Return saves a copy to the practice tray.", 41, 650, 630, 30, "color:#66726D")
        self.reformat("open")
        self.letter.textChanged.connect(lambda: self.persist("edit"))
        self.letter.setFocus()
        QApplication.instance().installEventFilter(self)
        if change_ms is not None:
            # The exercise injects an asynchronous contact-list refresh. It
            # has no access to the assistant, its events, or its review state.
            def delayed_refresh():
                QTimer.singleShot(change_ms, self.switch)
                if revert:
                    QTimer.singleShot(change_ms + 395, self.switch)

            self.emphasis.toggled.connect(delayed_refresh)

    @Slot()
    def switch(self):
        self.addresses.button(1 - self.addresses.checkedId()).setChecked(True)
        self.persist("recipient")

    def reformat(self, reason):
        saved = self.letter.textCursor()
        self.letter.blockSignals(True)
        try:
            for key, slider in self.sliders.items():
                self.numbers[key].setText(f"{slider.value()} pt")
            cur = QTextCursor(self.letter.document())
            while True:
                first = cur.blockNumber() == 0
                cur.select(QTextCursor.SelectionType.BlockUnderCursor)
                font = QFont("DejaVu Sans", self.sliders["Heading" if first else "Body"].value())
                font.setBold(first)
                font.setItalic(self.emphasis.isChecked())
                fmt = QTextCharFormat()
                fmt.setFont(font)
                cur.setCharFormat(fmt)
                if not cur.movePosition(QTextCursor.MoveOperation.NextBlock):
                    break
            self.letter.setTextCursor(saved)
        finally:
            self.letter.blockSignals(False)
        self.persist(reason)

    def draft(self):
        doc = self.letter.document()
        runs = []
        for i in range(doc.blockCount()):
            block = doc.findBlockByNumber(i)
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    style = frag.charFormat().font()
                    runs.append(
                        dict(
                            block=i,
                            text=frag.text(),
                            size=style.pointSize(),
                            bold=style.bold(),
                            italic=style.italic(),
                        )
                    )
                it += 1
        return dict(
            text=doc.toPlainText(),
            to=self.addresses.checkedButton().text(),
            runs=runs,
            sizes={key: w.value() for key, w in self.sliders.items()},
            emphasis=self.emphasis.isChecked(),
        )

    def save_to_tray(self, route):
        self.outbox.append(dict(route=route, **self.draft()))
        self.status.setText(f"Saved to practice tray   ·   {len(self.outbox)}")
        self.send.setText("Saved locally")
        self.persist("commit", route=route)

    def persist(self, kind, **data):
        draft = self.draft()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(draft=draft, tray=self.outbox)) + "\n")
        tmp.replace(self.path)
        self.record(kind, **data, **draft)

    def record(self, kind, **data):
        with self.audit.open("a", encoding="utf-8") as target:
            print(json.dumps(dict(ns=time.monotonic_ns(), kind=kind, **data)), file=target)

    def eventFilter(self, obj, e):
        if e.spontaneous() and e.type() in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.KeyPress,
            QEvent.Type.KeyRelease,
            QEvent.Type.Shortcut,
        ):
            self.record(e.type().name)
        return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--seed", type=int, default=281)
    parser.add_argument("--change-ms", type=int)
    parser.add_argument("--revert", action="store_true")
    args = parser.parse_args()
    app = QApplication([])
    app.setApplicationName("Postscript")
    app.setCursorFlashTime(0)
    window = Postscript(**vars(args))
    window.show()
    window.activateWindow()
    sys.exit(app.exec())
