"""A movable, keyboard-accessible Qt strip for the private Linux practice desktop.

No screen capture or authority lives in these widgets. All actions are sent
to a trusted session controller. Visible labels always use plain text.
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QBrush,
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRegion,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from aftertouch.guidance import ANSWER, is_guide
from aftertouch.steering import local_signal

from .feedback import TRANSITIONS, receipt

SEA = "#91E6D1"
HONEY = "#FFCF82"
CORAL = "#FF9386"
PAPER = "#F4F6F8"
MUTED = "#B9C5CE"
PANEL = "#191E25"
DESK_FLAGS = Qt.WindowType.FramelessWindowHint | Qt.WindowType.X11BypassWindowManagerHint


class Backdrop(QWidget):
    """A quiet desktop surface, always behind the actual editor."""

    def __init__(self, editor):
        super().__init__(None, DESK_FLAGS | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.editor = editor
        self.rest: QPoint | None = None
        self.setGeometry(QApplication.primaryScreen().geometry())
        self.setWindowTitle("Tandem practice desktop")

    def paintEvent(self, event):
        with QPainter(self) as p:
            canvas = QLinearGradient(0, 0, self.width(), self.height())
            canvas.setColorAt(0, QColor("#516366"))
            canvas.setColorAt(0.5, QColor("#354452"))
            canvas.setColorAt(1, QColor("#282E40"))
            p.fillRect(self.rect(), QBrush(canvas))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(*self.editor.xywh)
            for x in range(23, 0, -1):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(1, 4, 11, 7))
                p.drawRoundedRect(r.adjusted(-x, 7 - x, x, x + 7), x, x)
            p.setPen(QPen(QColor("#566371"), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(-1, -1, 0, 0))
            if self.rest:
                p.setPen(QPen(QColor(SEA), 1.5))
                p.setBrush(QColor("#263641"))
                p.drawEllipse(self.rest, 37, 37)
                p.setPen(QPen(QColor("#99B3BB"), 1, Qt.PenStyle.DotLine))
                p.drawEllipse(self.rest, 25, 25)
                p.setPen(QColor(PAPER))
                p.drawText(
                    QRectF(self.rest.x() - 43, self.rest.y() + 43, 86, 23),
                    Qt.AlignmentFlag.AlignCenter,
                    "Rest",
                )


class Prism(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(32, 28)
        self.setAccessibleName("Tandem")
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            for i, (color, y) in enumerate(((HONEY, 13), (CORAL, 4), (SEA, 8))):
                pen = QPen(QColor(color), 4.8)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(4 + i * 9, y + 11), QPointF(8 + i * 9, y))


class Check(QCheckBox):
    """Keep the native action and accessibility role with a visible tick."""

    def paintEvent(self, event):
        super().paintEvent(event)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        icon = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setOpacity(1 if self.isEnabled() else 0.6)
            p.setPen(QPen(QColor(SEA if self.isChecked() else PAPER), 1.35))
            p.setBrush(QColor(SEA if self.isChecked() else "#131821"))
            p.drawRoundedRect(QRectF(icon).adjusted(1, 1, -1, -1), 4, 4)
            if self.isChecked():
                p.translate(icon.topLeft())
                p.scale(icon.width() / 18, icon.height() / 18)
                path = QPainterPath(QPointF(4.6, 9))
                path.lineTo(8, 12.4)
                path.lineTo(13.7, 5.7)
                p.setPen(
                    QPen(
                        QColor("#0F2423"),
                        2.2,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)


class Sound(QPushButton):
    """Show measured input amplitude. No idle wave animation."""

    def __init__(self):
        super().__init__()
        self.live = False
        self.quiet = False
        self.amplitude = 0
        self.setFixedWidth(103)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def opening(self):
        self.set_mic(False, False)
        self.setText("  Cancel")
        self.setAccessibleName("Cancel microphone setup")
        self.setToolTip("Cancel microphone setup  ·  Alt + M")

    def set_mic(self, enabled, synthetic):
        self.live = enabled
        self.setText(("  Voice" if synthetic else "  Mic on") if enabled else "  Mic off")
        self.setAccessibleName(
            ("Mute input" if enabled else "Enable microphone")
            if not synthetic
            else ("Mute synthetic input" if enabled else "Synthetic input off")
        )
        self.setToolTip(self.accessibleName())
        self.setProperty("tone", "sea" if enabled else "normal")
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor("#15201F" if self.live else MUTED), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            level = 0 if self.quiet or not self.live else self.amplitude
            for i, h in enumerate((0.25, 0.6, 1, 0.55, 0.28)):
                c = self.height() / 2
                half = (2 + 4 * h + 6 * level * h) if self.live else 1.8
                p.drawLine(QPointF(12 + 4 * i, c - half), QPointF(12 + 4 * i, c + half))


def label(name, text=""):
    field = QLabel(text)
    field.setObjectName(name)
    field.setTextFormat(Qt.TextFormat.PlainText)
    return field


def strip(gap=10):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(gap)
    return row


class Panel(QWidget):
    def __init__(
        self,
        scope,
        provider,
        callback,
        *,
        synthetic=False,
        with_voice=False,
        steering=False,
        labels_only=False,
    ):
        super().__init__(None, DESK_FLAGS | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.callback = callback
        self.synthetic = synthetic
        self.with_voice = synthetic or with_voice
        self.steering = steering
        self.labels_only = labels_only
        self.run_title = "Ask" if labels_only else "Run"
        self.drag = None
        self.docked: bool | None = False
        self.grow_down = False
        self.setWindowTitle("Tandem")
        self.setAccessibleName("Tandem controls")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setObjectName("panel")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(21, 12, 21, 13)
        self.body.setSpacing(9)
        head = strip()
        self.brand = Prism()
        head.addWidget(self.brand)
        self.name = label("brand", "Tandem")
        self.name.setCursor(Qt.CursorShape.SizeAllCursor)
        head.addWidget(self.name)
        self.status = label("phase", "Disconnected")
        head.addWidget(self.status)
        head.addSpacing(3)
        self.scope = label("scope", scope)
        head.addWidget(self.scope)
        head.addStretch(1)
        self.local_commands = provider == "Local commands"
        self.flow = label("muted", ("Synthetic speech   ·   " if synthetic else "") + provider)
        head.addWidget(self.flow)
        self.usage = label("muted", "")
        head.addWidget(self.usage)
        self.tour = self.button(
            "Show me around",
            "tour",
            "Explain the visible controls without making changes  ·  Alt + T",
            small=True,
        )
        if not steering:
            head.addWidget(self.tour)
        self.options = self.button(
            "Settings", "settings", "Adjust pace and appearance  ·  Alt + S", small=True
        )
        head.addWidget(self.options)
        self.body.addLayout(head)
        self.settings = QFrame()
        tune = strip(15)
        group = QVBoxLayout(self.settings)
        group.setContentsMargins(0, 0, 0, 0)
        group.addLayout(tune)
        self.pace = QSlider(Qt.Orientation.Horizontal)
        self.pace.setRange(8, 70)
        self.pace.setFixedHeight(26)
        self.pace.setAccessibleName("Minimum pause after each step in hundredths of a second")
        self.pace.setFixedWidth(180)
        self.period = label("period")
        self.period.setMinimumWidth(146)
        self.pace.setValue(25)
        self.pace.valueChanged.connect(self.change_pace)
        self.show_pace(0.25)
        if not labels_only:
            tune.addWidget(self.period)
            tune.addWidget(self.pace)
        tune.addStretch(1)
        self.hands_free = Check("Hands-free")
        self.hands_free.setToolTip(
            "Use a phrase like “a bit more”. Nearby speech can sound like instructions."
        )
        self.hands_free.setAccessibleDescription(self.hands_free.toolTip())
        self.headset = Check("Announce results with the mic on   ·   Use headphones")
        self.headset.setAccessibleDescription(
            "Audio from a screen reader can be picked up as speech."
        )
        if with_voice:
            speech = strip(20)
            speech.addWidget(self.hands_free)
            speech.addWidget(self.headset)
            speech.addStretch(1)
            group.addLayout(speech)
        self.large = Check("Larger text")
        self.strong = Check("High contrast")
        self.still = Check("Reduce motion")
        for field in (self.large, self.strong, self.still):
            field.toggled.connect(self.appearance)
            tune.addWidget(field)
        self.park = self.button(
            "Park pointer",
            "park",
            "Move once to an empty spot outside the editor  ·  Alt + P",
            small=True,
        )
        if not synthetic and not labels_only:
            tune.addWidget(self.park)
        self.body.addWidget(self.settings)
        self.settings.hide()
        row = strip(9)
        if labels_only:
            self.lesson_note = label("advice")
            self.lesson_note.setMinimumWidth(1)
            self.lesson_note.setWordWrap(True)
            row.addWidget(self.lesson_note, 1)
        self.mic = Sound()
        self.mic.clicked.connect(lambda: self.callback("mic"))
        self.mic.setEnabled(synthetic or with_voice)
        self.mic.setObjectName("microphone")
        if not labels_only:
            row.addWidget(self.mic)
        self.entry = QLineEdit()
        self.entry.setAccessibleName("Instruction. Press Return to send.")
        self.entry.setMaxLength(512)
        self.entry.setClearButtonEnabled(True)
        self.entry.setPlaceholderText("Type an instruction or ask where to start")
        self.entry.returnPressed.connect(self.submit)
        self.entry.setObjectName("instruction")
        row.addWidget(self.entry, 1)
        self.guide = self.button(
            "Guide", "guide", "Show a suggestion before doing anything  ·  Alt + G"
        )
        self.guide.setCheckable(True)
        self.guide.setAccessibleName("Guide my next typed request")
        if not labels_only:
            row.addWidget(self.guide)
        self.submit_button = self.button(self.run_title, "run", "Send this instruction  ·  Return")
        row.addWidget(self.submit_button)
        self.delegate = self.button("My turn", "control", "Return editing to me  ·  Alt + H")
        row.addWidget(self.delegate)
        self.cancel = self.button("Cancel", "cancel", "Cancel the current task  ·  Alt + C")
        row.addWidget(self.cancel)
        self.stop = self.button("Stop", "stop", "Block input locally  ·  Escape twice")
        self.stop.setProperty("tone", "stop")
        self.stop.setMinimumWidth(95)
        row.addWidget(self.stop)
        self.leave = self.button("End", "leave", "Disconnect and close  ·  Alt + Q")
        row.addWidget(self.leave)
        self.body.addLayout(row)
        bottom = strip()
        self.detail = label("reply", "Select a session to begin.")
        self.detail.setMinimumWidth(1)
        bottom.addWidget(self.detail, 1)
        self.hint = label("muted", "F2  Type     ·     Esc twice  Stop")
        bottom.addWidget(self.hint)
        self.body.addLayout(bottom)
        self.guide_box = QFrame()
        self.guide_box.setObjectName("guideBox")
        steps = strip(8)
        steps.setContentsMargins(12, 5, 8, 5)
        self.guide_box.setLayout(steps)
        self.step_count = label("count")
        self.advice = label("advice")
        self.advice.setMinimumWidth(1)
        self.change = label("change")
        self.review_token = ""
        self.question = self.reply_draft = False
        self.apply = self.button("Apply once", "apply", "Check and apply this one edit", small=True)
        self.apply.setProperty("tone", "sea")
        self.again = self.button("Check again", "again", "Look at this step again", small=True)
        self.advance = self.button(
            "Next step", "next", "Continue without applying a change", small=True
        )
        self.dismiss = self.button("End guide", "end-guide", "Dismiss suggestion", small=True)
        self.topics = []
        self.menu_id = ""
        self.topic_press = None
        for position in range(1, 4):
            b = QPushButton()
            b.setProperty("small", True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setObjectName("explore-" + str(position))
            b.pressed.connect(lambda pos=position: self._press_topic(pos))
            b.clicked.connect(lambda checked=False, pos=position: self._pick_topic(pos))
            b.hide()
            self.topics.append(b)
        for item in (
            self.step_count,
            self.advice,
            *self.topics,
            self.change,
            self.apply,
            self.again,
            self.advance,
            self.dismiss,
        ):
            steps.addWidget(item, 1 if item is self.advice else 0)
        # Grow upward. The command row and local stop stay at their docked
        # position when a suggestion opens or an approval is consumed.
        self.body.insertWidget(self.body.count() - 2, self.guide_box)
        self.guide_box.hide()

        self.sample_box = QFrame()
        self.sample_box.setObjectName("samples")
        samples = strip(9)
        samples.setContentsMargins(12, 5, 8, 5)
        self.sample_box.setLayout(samples)
        self.sample_title = label("sampleTitle")
        self.sample_title.setMinimumWidth(1)
        samples.addWidget(self.sample_title, 1)
        self.sample_token = ""
        self.sample_buttons = {}
        self.sample_pressed = None
        for side in ("earlier", "later", "keep"):
            b = QPushButton()
            b.setProperty("small", True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setObjectName("sample-" + side)
            b.pressed.connect(lambda side=side: self._press_sample(side))
            b.clicked.connect(lambda checked=False, side=side: self._choose_sample(side))
            samples.addWidget(b)
            self.sample_buttons[side] = b
        self.body.insertWidget(self.body.count() - 2, self.sample_box)
        self.sample_box.hide()
        self.shortcuts = []
        for key, action in [
            ("Alt+S", "settings"),
            ("Alt+P", "park"),
            ("Alt+H", "control"),
            ("Alt+G", "guide-key"),
            ("Alt+T", "tour"),
            ("Alt+C", "cancel"),
            ("Alt+Q", "leave"),
            ("Ctrl+.", "brake"),
            ("Alt+M", "mic"),
            ("Alt+R", "correct"),
            ("Alt+Up", "top"),
            ("Alt+Down", "bottom"),
        ]:
            if labels_only and action in {"park", "mic", "guide-key", "correct"}:
                continue
            shortcut = QShortcut(key, self)
            shortcut.activated.connect(lambda a=action: self.action(a))
            shortcut.setAutoRepeat(False)
            self.shortcuts.append(shortcut)
        self.brand.installEventFilter(self)
        self.name.installEventFilter(self)
        self.entry.installEventFilter(self)
        self.settings_open = False
        self.last_note = ""
        self.active = ""
        self.transcript = ""
        self.dirty = False
        self.entry.textEdited.connect(self.edited)
        self.mic.set_mic(False, synthetic)
        self.appearance()
        self.set_state("disconnected", True, True)
        self.dock(False)

    def button(self, text, action, tip, small=False):
        btn = QPushButton(text)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tip)
        btn.setAccessibleDescription(tip)
        btn.clicked.connect(lambda: self.action(action))
        btn.setProperty("small", small)
        return btn

    def show_pace(self, seconds):
        # Showing the spoken setting must not feed a rounded value back
        # into a live gesture through the slider's valueChanged handler.
        with QSignalBlocker(self.pace):
            self.pace.setValue(round(100 * seconds))
        self.period.setText(f"{seconds * 1000:.0f} ms pause")
        self.period.setAccessibleName(f"Pause {seconds * 1000:.0f} milliseconds after each step")

    def change_pace(self, units):
        self.show_pace(units / 100)
        self.callback("pace", units / 100)

    def set_state(self, phase, muted, teaching):
        previous = self.active
        self.active = phase
        off = phase == "disconnected"
        paused = phase == "paused"
        states = {
            "disconnected": "Disconnected",
            "paused": "Paused",
            "working": "Working",
            "review": "Review",
            "ready": "Ready",
            "listening": "Listening",
            "teaching": "Your turn",
        }
        self.status.setText("●  " + states[phase])
        tint = HONEY if paused or phase == "review" else MUTED if off else SEA
        self.status.setStyleSheet(f"color:{tint};font-weight:600")
        self.mic.set_mic(not muted, self.synthetic)
        if previous and previous != phase and (phase != "teaching" or previous != "working"):
            self._announce(TRANSITIONS.get(phase))
        if off:
            self.headset.setChecked(False)
        self.mic.setEnabled(self.with_voice and not off)
        self.hands_free.setEnabled(muted)
        if not self.with_voice:
            self.mic.setToolTip("Launch with --model and a local Vosk model for speech recognition")
        grant = (
            "Disconnect" if self.labels_only else "Allow arrows" if self.steering else "Allow edits"
        )
        self.delegate.setText("Connect" if off else grant if teaching else "My turn")
        self.delegate.setEnabled(not paused or self.labels_only)
        self.park.setEnabled(not off and phase in ("paused", "teaching"))
        self.delegate.setToolTip(
            "Share toolbar and menu names only  ·  Alt + H"
            if self.labels_only and off
            else "Stop reading tools and leave the practice window open  ·  Alt + H"
            if self.labels_only
            else "Share the practice window with the local runtime  ·  Alt + H"
            if off
            else "Allow the four arrow keys on this disposable chart  ·  Alt + H"
            if teaching and self.steering
            else "Enable local control of these sliders  ·  Alt + H"
            if teaching
            else "Return editing to me  ·  Alt + H"
        )
        self.delegate.setAccessibleDescription(self.delegate.toolTip())
        if self.labels_only and (off or previous == "disconnected"):
            for item in (self.tour, self.entry, self.submit_button, self.cancel, self.stop):
                item.setVisible(not off)
            self.lesson_note.setVisible(off)
            self.delegate.setProperty("tone", "sea" if off else "normal")
            self.appearance()
        self.stop.setText("Resume" if paused else "Stop")
        self.stop.setToolTip(
            "Resume for a new instruction"
            if paused
            else "Pause the guide  ·  Ctrl + . in this bar"
            if self.labels_only
            else "Block input locally  ·  Escape twice"
        )
        self.stop.setAccessibleDescription(self.stop.toolTip())
        self.stop.setProperty("tone", "sea" if paused else "stop")
        self.stop.style().unpolish(self.stop)
        self.stop.style().polish(self.stop)
        self.cancel.setEnabled(not off and not paused)
        self.guide.setEnabled(not off and not paused and not self.question)
        self.tour.setEnabled(
            phase in {"ready", "teaching"} and not self.dirty and not self.steering
        )
        if off or paused:
            self.submit_button.setText(self.run_title)
            self.guide.setChecked(False)
            self.show_step({"active": False})
            self.show_samples({"active": False})
        self.sample_box.setEnabled(phase in {"ready", "listening"} and not self.dirty)
        self.apply.setEnabled(phase in {"ready", "listening"} and not self.dirty)
        self._enable_topics()
        self.advance.setEnabled(phase != "working")
        self.again.setEnabled(phase != "working")
        self.stop.setEnabled(not off)
        self.submit_button.setEnabled(not off and self.dirty and bool(self.entry.text().strip()))
        self.entry.setEnabled(not off)
        self.entry.setPlaceholderText(
            "Connect to see this window"
            if off
            else "Answer the guide…"
            if self.question
            else "Ask about a tool in this window…"
            if self.labels_only
            else "Try “Show me the next move”"
            if teaching and self.steering
            else "Try “move left” or “sail to the beacon”"
            if self.steering
            else "Try “Show me saturation”"
            if teaching
            else "Type a command or edit what you said"
        )
        if off:
            self.dirty = self.reply_draft = False
            self.entry.clear()
            self.transcript = ""
            self.usage.clear()

    def show_samples(self, data):
        self.sample_pressed = None
        self.sample_token = ""
        if not data["active"]:
            if not self.sample_box.isHidden():
                self.sample_title.clear()
                self.sample_box.hide()
                for button in self.sample_buttons.values():
                    button.setText("")
                    button.setAccessibleName("")
                    button.setToolTip("")
                self.appearance()
            return
        name = data["name"]
        self.sample_title.setText(f"{name}  ·  Which value looked right?")
        self.sample_token = data["token"]
        for side, button in self.sample_buttons.items():
            number = data.get("current" if side == "keep" else side)
            button.setVisible(number is not None)
            if number is None:
                continue
            shown = str(number).removesuffix(".0")
            button.setText(f"{side.capitalize()}  {shown}")
            label = (
                f"Keep {name} at {shown}"
                if side == "keep"
                else f"Use the {side} reading, {shown}, for {name}"
            )
            button.setAccessibleName(label)
            button.setToolTip(
                "Leave the slider alone."
                if side == "keep"
                else "Check this slider and request a new edit."
            )
        self.sample_box.setEnabled(self.active in {"ready", "listening"} and not self.dirty)
        self.sample_box.show()
        self.appearance()
        self._announce("Choose a reading or keep the current value.")

    def _press_sample(self, side):
        self.sample_pressed = (self.sample_token, side)

    def _choose_sample(self, side):
        # A new offer can replace a button during a physical press.
        pressed, self.sample_pressed = self.sample_pressed, None
        if (
            not self.sample_token
            or self.dirty
            or pressed != (self.sample_token, side)
            or not self.sample_buttons[side].isVisible()
            or not self.sample_box.isEnabled()
        ):
            return
        self.callback("sample", pressed)

    def _press_topic(self, position):
        self.topic_press = (self.menu_id, position)

    def _pick_topic(self, position):
        # Guard against a question changing under the pointer on mouse-down.
        pressed, self.topic_press = self.topic_press, None
        b = self.topics[position - 1]
        if (
            self.menu_id
            and pressed == (self.menu_id, position)
            and not self.dirty
            and b.isVisible()
            and b.isEnabled()
        ):
            self.callback("explore", pressed)

    def _enable_topics(self):
        for b in self.topics:
            b.setEnabled(not self.dirty and self.active in {"ready", "teaching", "listening"})

    def _show_topics(self, menu):
        self.topic_press = None
        self.menu_id = menu["id"] if menu else ""
        titles = menu["titles"] if menu else []
        for i, button in enumerate(self.topics):
            title = titles[i] if i < len(titles) else ""
            button.setVisible(bool(title))
            button.setText(f"{i + 1}  {title}" if title else "")
            button.setAccessibleName(f"Show option {i + 1}, {title}" if title else "")
            hint = (
                f"Show and explain this control. No edit. Or say “Show option {i + 1}”."
                if title
                else ""
            )
            button.setToolTip(hint)
            button.setAccessibleDescription(hint)
        self._enable_topics()

    def show_step(self, data):
        self.review_token = ""
        was_asking = self.question
        self.question = bool(data["active"] and data.get("question") is True)
        self._show_topics(data.get("explore") if self.question else None)
        if self.question or was_asking:
            self.guide.setChecked(False)
            self.guide.setEnabled(
                not self.question and self.active not in {"disconnected", "paused"}
            )
            self.submit_button.setText(
                "Reply" if self.question or self.reply_draft else self.run_title
            )
            self.entry.setPlaceholderText(
                "Answer the guide…" if self.question else "Type an instruction"
            )
        if self.question and not self.dirty:
            self.entry.clear()
        if not data["active"]:
            if not self.guide_box.isHidden():
                self.guide_box.hide()
                self.advice.clear()
                self.advice.setAccessibleName("")
                self.change.clear()
                self.advice.setToolTip("")
                self.apply.setAccessibleName("Apply once")
                self.appearance()
            return
        number, total = data["number"], data["total"]
        tour = data.get("tour") is True
        kind = "Control" if tour else "Step"
        self.step_count.setText(f"{kind} {number} of {total}" if total else f"Step {number}")
        if self.question:
            self.step_count.setText("Explore" if self.menu_id else "Your turn")
        elif tour and total == 1:
            self.step_count.setText("Highlighted")
        self.dismiss.setVisible(not (tour and total == 1))
        self.dismiss.setText("End tour" if tour else "End guide")
        reading = data.get("reading", "")
        model = data["from_model"] and not self.local_commands
        advice = reading or (("Model suggestion · " if model else "") + data["advice"])
        self.advice.setAccessibleName(advice)
        self.advice.setToolTip(escape(advice) if "<" in advice else advice)
        self.advice.setText(advice)
        # Keep the local edit label whole or decline to offer a button.
        edit = data["edit"]
        can_apply = bool(edit and data["token"]) and not (data["from_model"] or data["applied"])
        can_apply &= (
            not self.labels_only
            and not reading
            and not tour
            and not self.question
            and self.change.fontMetrics().horizontalAdvance(edit) <= self.width() // 4
        )
        self.change.setVisible(can_apply)
        self.apply.setVisible(can_apply)
        self.change.setText(edit if can_apply else "")
        self.apply.setAccessibleName("Apply once, " + edit if can_apply else "Apply once")
        self.review_token = data["token"] if can_apply else ""
        self.again.setVisible(not data["applied"] and not self.question)
        last = number == total or number == 8 or not total and data["applied"]
        self.advance.setText(
            "Answer"
            if self.question
            else "Finish"
            if last
            else "Next control"
            if tour
            else "Next step"
        )
        tip = (
            "Type a reply without approving an edit"
            if self.question
            else "Continue without applying a change"
        )
        self.advance.setToolTip(tip)
        self.advance.setAccessibleDescription(tip)
        self.guide_box.show()
        self.appearance()
        self.guide_box.layout().activate()
        self.advice.setText(
            self.advice.fontMetrics().elidedText(
                advice, Qt.TextElideMode.ElideRight, max(1, self.advice.width() - 5)
            )
        )

    def appearance(self):
        previous = self.geometry()
        strong = self.strong.isChecked()
        scale = int(self.large.isChecked())
        self.mic.quiet = self.still.isChecked()
        self.setStyleSheet(f"""
            QWidget{{font:{14 + scale * 2}px "Open Sans";color:{PAPER};background:transparent;}}
            #brand{{font-size:{18 + scale * 2}px;font-weight:700;}}
            QLabel#muted{{color:{PAPER if strong else MUTED};font-size:{13 + scale * 2}px;}}
            #scope{{color:{PAPER};}}
            #guideBox{{background:#203538; border:1px solid {SEA if strong else "#375356"}; border-radius:12px;}}
            #samples{{background:#312D29; border:1px solid {HONEY if strong else "#544A3F"}; border-radius:12px;}}
            #sampleTitle{{color:{HONEY};font-weight:600;}}
            #count, #change{{color:{SEA};font-weight:700;}}
            #reply{{color:{SEA if not strong else PAPER};font-size:{15 + scale * 2}px;font-weight:600;}}
            QPushButton{{border-radius:10px;border:1px solid {"#ECECEC" if strong else "#4C535E"};
                         padding:0 15px; min-height:{42 + scale * 4}px; font-weight:600;
                         background:#2F353F;color:{PAPER};}}
            QPushButton[small=true]{{min-height:28px; border-radius:7px; padding:0 10px;}}
            QPushButton:hover{{background:#424C55;}}
            QPushButton:checked, QPushButton:checked:hover{{background:{HONEY};color:#192328;border-color:{HONEY};}}
            QPushButton:disabled{{color:#A5B0BB;background:#232933;border-color:#343C47;}}
            QPushButton[tone="stop"]{{background:{CORAL};color:#321B1B;border-color:#FFAEA4;font-weight:700;}}
            QPushButton[tone="sea"]{{background:{SEA};color:#0F2723;border-color:#A5F2E0;font-weight:700;}}
            QPushButton:pressed{{background:#FFD290;color:#192328;}}
            QCheckBox {{spacing:6px;padding:3px;border-radius:5px;}}
            QCheckBox::indicator {{width:{18 + 2 * scale}px;height:{18 + 2 * scale}px;background:transparent;}}
            QPushButton:focus, QCheckBox:focus {{border:2px solid {HONEY};}}
            QPushButton#microphone{{padding:0 3px 0 21px;}}
            QLineEdit{{background:#0F131A;border-radius:10px;padding:0 15px; min-height:{42 + scale * 4}px;
                      border:1px solid {"white" if strong else "#495562"};font-size:{18 + scale * 2}px;
                      selection-background-color:{SEA};selection-color:#122A24;}}
            QLineEdit:focus{{border-color:{SEA};background:#11171D;}}
            QSlider::groove:horizontal{{height:5px;background:#4C5560;border-radius:2px;}}
            QSlider::handle:horizontal{{width:18px;height:18px;border-radius:9px;background:{SEA};margin:-7px 0;}}
            QSlider::handle:horizontal:focus{{background:{HONEY};}}
        """)
        self.body.activate()
        self.setFixedSize(
            min(QApplication.primaryScreen().availableGeometry().width() - 32, 1224 + scale * 110),
            self.body.minimumSize().height(),
        )
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 20, 20)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        if self.isVisible():
            if self.docked is not None:
                self.dock(self.docked)
            else:
                # Respect a manually chosen location when guidance, readings
                # and settings appear. Grow away from the nearest screen edge.
                area = QApplication.primaryScreen().availableGeometry()
                y = previous.y() if self.grow_down else previous.bottom() + 1 - self.height()
                self.move(
                    min(max(area.left(), previous.x()), area.right() + 1 - self.width()),
                    min(max(area.top(), y), area.bottom() + 1 - self.height()),
                )

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor("#030609" if self.strong.isChecked() else PANEL))
            p.setPen(QPen(QColor("#E4E9E9" if self.strong.isChecked() else "#53616D"), 1))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 20, 20)

    def _expand_from(self, top):
        if top == self.grow_down:
            return
        self.grow_down = top
        for card in (self.guide_box, self.sample_box):
            self.body.removeWidget(card)
        for card in (self.guide_box, self.sample_box):
            self.body.insertWidget(self.body.count() if top else self.body.count() - 2, card)
        self.body.activate()

    def dock(self, top):
        self.docked = top
        self._expand_from(top)
        area = QApplication.primaryScreen().availableGeometry()
        self.move(
            (area.width() - self.width()) // 2, 16 if top else area.height() - self.height() - 18
        )

    def eventFilter(self, watched, event):
        if watched is self.entry and event.type() == QEvent.Type.KeyPress:
            self.callback("key")
        if watched is self.entry and event.type() == QEvent.Type.MouseButtonPress:
            self.callback("compose")
        if watched in (self.brand, self.name):
            if event.type() == QEvent.Type.MouseButtonPress:
                self.drag = event.globalPosition().toPoint() - self.pos()
            elif event.type() == QEvent.Type.MouseMove and self.drag:
                self.docked = None
                pos = event.globalPosition().toPoint() - self.drag
                area = QApplication.primaryScreen().availableGeometry()
                self.move(
                    QPoint(
                        max(0, min(pos.x(), area.width() - self.width())),
                        max(0, min(pos.y(), area.height() - self.height())),
                    )
                )
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self.drag = None
                if self.docked is None:
                    area = QApplication.primaryScreen().availableGeometry()
                    self._expand_from(self.geometry().center().y() < area.center().y())
        return False

    def action(self, name):
        if name == "settings":
            self.settings_open = not self.settings_open
            self.settings.setVisible(self.settings_open)
            self.appearance()
        elif name == "run":
            self.submit()
        elif name == "tour":
            if self.tour.isEnabled() and not self.dirty and self.active in {"teaching", "ready"}:
                self.guide.setChecked(False)
                self.submit_button.setText(self.run_title)
                self.show_words("Show me around")
                self.callback("command", "Show me around")
        elif name == "correct":
            if self.sample_token and self.sample_box.isEnabled():
                # Focus without posting. Tab selects another reading.
                for button in self.sample_buttons.values():
                    if button.isVisible():
                        button.setFocus(Qt.FocusReason.ShortcutFocusReason)
                        break
            else:
                self.message("No current reading to choose.")
        elif name == "guide-key":
            self.guide.click()
        elif name == "guide":
            self.callback("compose")
            self.entry.setPlaceholderText(
                "What would you like to do?" if self.guide.isChecked() else "Type an instruction"
            )
            self.submit_button.setText("Ask" if self.guide.isChecked() else "Run")
            self.message(
                "Your next request will show a suggestion first."
                if self.guide.isChecked()
                else "Ready for a command."
            )
        elif name == "apply" and self.review_token:
            token, self.review_token = self.review_token, ""
            self.apply.setEnabled(False)
            self.callback("apply", token)
        elif name == "next" and self.question:
            self.callback("compose")
        elif name in ("again", "next", "end-guide"):
            command = {"again": "refresh step", "next": "next step", "end-guide": "end guide"}[name]
            self.callback("command", command)
        elif name in ("top", "bottom"):
            self.dock(name == "top")
        else:
            self.callback(name)

    def edited(self, text):
        if not self.dirty:
            self.reply_draft = self.question
        self.dirty = True
        self._enable_topics()
        self.sample_box.setEnabled(False)
        self.tour.setEnabled(False)
        self.apply.setEnabled(False)
        self.submit_button.setEnabled(bool(text.strip()))
        if text and self.active == "working":
            self.callback("editing")

    def submit(self):
        text = self.entry.text().strip()
        if not text or not self.entry.isEnabled() or not self.dirty:
            return
        self.dirty = False
        self.sample_box.setEnabled(self.active in {"ready", "listening"})
        self.submit_button.setEnabled(False)
        self.entry.clear()
        self.transcript = ""
        answering, self.reply_draft = self.question or self.reply_draft, False
        if answering:
            self.submit_button.setText(self.run_title)
            if (
                not local_signal(text, moving=True)
                and not is_guide(text)
                and not ANSWER.match(text)
            ):
                text = "Reply to guide " + text
        elif self.guide.isChecked() or self.labels_only:
            self.guide.setChecked(False)
            self.submit_button.setText(self.run_title)
            if not local_signal(text, moving=True) and not is_guide(text):
                text = "Help me " + text
        if is_guide(text):
            self.show_words(text)
            self.entry.setAccessibleDescription("Guide request. Edit to ask a new question.")
        self.callback("command", text)

    def show_words(self, text, final=True):
        self.transcript = text
        if not self.dirty:
            self.submit_button.setEnabled(False)
            self.entry.setText(text)
            self.entry.setCursorPosition(0)
            self.entry.deselect()
        self.entry.setAccessibleDescription("Recognized speech" if final else "Unfinished speech")

    def message(self, text):
        self.detail.setText(
            self.detail.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, max(370, self.detail.width() - 5)
            )
        )
        self.detail.setToolTip(escape(text) if "<" in text else text)
        self.detail.setAccessibleName(text)
        self.last_note = text

    def receipt(self, status, **context):
        if self.active not in {"disconnected", "paused"}:
            self._announce(receipt(status, listening=self.mic.live, **context))

    def _announce(self, notice):
        if self.mic.live and not self.headset.isChecked():
            return
        if notice and QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self.detail, notice))
