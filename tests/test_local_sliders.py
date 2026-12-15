"""A built-in picture starts with teaching. All writes use the normal receipt path."""

import hashlib
import json
import os
import struct
import time
from dataclasses import replace

import pytest
from PIL import Image

from aftertouch import protocol as p
from aftertouch.adapters.rules import Rules
from aftertouch.config import Profile
from aftertouch.desktop.native import NativeDesktop
from aftertouch.gate import Kind, Stroke, Ticket
from aftertouch.policy import Grant
from aftertouch.service import Service
from aftertouch.session import Session
from aftertouch.types import Refused

from .rig import Rig

WINDOW = p.Window(
    display="0", pid=88, window="0", app="Tandem", document="Point Reyes", bounds=(0, 0, 244, 168)
)
CONNECT = dict(windows=(WINDOW,), local_sliders=True, control=True, sliders=True)


@pytest.mark.parametrize(
    "change",
    [
        dict(text=True),
        dict(focus=True),
        dict(navigation=True),
        dict(teaching_labels=True),
        dict(consent="elsewhere"),
        dict(control=False),
        dict(sliders=False),
        dict(windows=()),
        dict(windows=(WINDOW, WINDOW)),
    ],
)
def test_in_app_wire_scope(change):
    with pytest.raises(ValueError):
        p.Connect(**(CONNECT | change))


@pytest.mark.parametrize(
    "change", ["text", "control", "remote", "image", "image2", "start", "other"]
)
async def test_session_restricts_builtin_surface_even_with_trusted_client(change):
    r = Rig()
    r.local_sliders = True
    planner = Rules()
    grant = Grant(r.surface, control=True, sliders=True)
    if change == "text":
        grant = replace(grant, editable=True)
    if change == "control":
        grant = replace(grant, sliders=False)
    if change == "other":
        grant = replace(grant, focus=True)
    if change == "remote":
        planner.capabilities = replace(planner.capabilities, local=False)
    if change.startswith("image"):
        planner.capabilities = replace(
            planner.capabilities, modalities=("image/jpeg" if change == "image" else "image/png",)
        )
    async with Session(r, planner) as s:
        with pytest.raises(Refused):
            await s.connect([grant], teaching=change != "start")
        assert not r.events


class Panel:
    def __init__(self, tmp_path):
        self.path = tmp_path / "stream"
        os.mkfifo(self.path, 0o600)
        self.fd = os.open(self.path, os.O_RDWR)
        self.posts = []
        self.receipt = None
        self.settings = {"Saturation": 0, "Exposure": 0, "Warmth": 0}
        self.bad = ""
        self.sent = []

    def send(self, packet):
        if isinstance(packet, p.Notice):
            self.emit(packet.event, packet.data)

    def emit(self, kind, values):
        self.sent.append(kind)
        if kind == "host.input":
            self.posts.append(values)
            assert values["stroke"]["kind"] == "set"
            self.settings[values["ref"]] = values["stroke"]["value"]
            self.receipt = {k: values[k] for k in ("serial", "frame", "window", "fence", "epoch")}
            now = time.monotonic_ns()
            self.receipt.update(status="posted", started_ns=now, finished_ns=now)
        if kind != "host.capture":
            return
        fields = [
            dict(name=n, role="slider", ref=n, value=v, low=-3, high=3, rect=[0, i * 56, 244, 56])
            for i, (n, v) in enumerate(self.settings.items())
        ]
        # The production app hashes its Core Image preview. This wire fixture
        # has a single solid RGB swatch and can deliberately freeze it.
        rgb = tuple(int(value) + 4 for value in self.settings.values())
        picture = Image.new("RGB", (4, 4), (4, 4, 4) if self.bad == "frozen" else rgb)
        header = dict(
            v=1,
            seq=values["seq"],
            window="0",
            ns=time.monotonic_ns(),
            fence=values["fence"],
            controls=fields,
            focused=True,
            state="pic",
            pointer=[-1, -1],
            local_sliders=True,
            render_hash=hashlib.sha256(picture.tobytes()).hexdigest(),
            receipt=self.receipt,
        )
        payload = b""
        if self.bad == "role":
            fields[0]["role"] = "text"
        if self.bad == "value":
            fields[0]["value"] = 50
        if self.bad == "duplicate":
            fields[0]["name"] = fields[1]["name"]
        if self.bad == "pointer":
            header["pointer"] = [1, 4]
        if self.bad == "body":
            fields[0]["content"] = "contents"
        if self.bad == "empty":
            header["controls"] = []
        if self.bad == "flag":
            header.pop("local_sliders")
        if self.bad == "teaching":
            header["teaching_labels"] = True
        if self.bad == "missing":
            header.pop("render_hash")
        if self.bad == "invalid":
            header["render_hash"] = "unverified"
        if self.bad == "image":
            payload = b"x"
        raw = json.dumps(header).encode()
        os.write(self.fd, struct.pack(">II", len(raw), len(payload)) + raw + payload)


@pytest.mark.parametrize(
    "bad",
    [
        "role",
        "value",
        "duplicate",
        "pointer",
        "body",
        "empty",
        "flag",
        "teaching",
        "image",
        "missing",
        "invalid",
        "",
    ],
)
def test_slot_observations_cannot_carry_pixels_input_focus_or_text(tmp_path, bad):
    panel = Panel(tmp_path)
    panel.bad = bad
    surface = WINDOW.surface()
    host = NativeDesktop([surface], panel.path, panel.emit, local_sliders=True)
    try:
        if bad:
            with pytest.raises(Refused):
                host.capture(surface)
            return
        frame = host.capture(surface)
        assert frame.mode == "panel" and len(frame.digest) == 64 and frame.image.size == (1, 1)
        ticket = Ticket(1, 1, surface, time.monotonic_ns() + 10**9, 0)
        for kind in Kind:
            if kind == Kind.SET:
                continue
            with pytest.raises(Refused):
                host.check(frame, frame.controls[0], Stroke(kind))
            with pytest.raises(Refused):
                host.post(frame, frame.controls[0], Stroke(kind), ticket)
        assert not panel.posts
    finally:
        host.close()
        os.close(panel.fd)


async def test_real_fifo_guide_permission_and_selective_correction(tmp_path, monkeypatch):
    panel = Panel(tmp_path)
    service = Service(panel.send, Profile(), native_pipe=panel.path)
    monkeypatch.setattr(
        Image, "open", lambda *a, **kwargs: pytest.fail("No desktop image expected")
    )
    n = 0

    async def send(action):
        nonlocal n
        n += 1
        packet = p.Packet(id=n, action=action)
        return await service.handle(p.packet(p.encode(packet)))

    try:
        connected = await send(p.Connect(**CONNECT))
        assert connected["teaching"] and connected["muted"]
        s = service.session
        await send(p.Command(text="Help me improve this picture"))
        topics = s.step.event()["explore"]
        request = p.ShowOption(id=topics["id"], number=topics["titles"].index("Warm or cool") + 1)
        assert (await send(request))["status"] == "guided"
        assert s.desktop.overlay.mark.owner[0] == "Warmth"
        assert not panel.posts and not s.step.edit and s.usage["requests"] == 1
        assert (await send(request))["status"] == "held"
        await send(p.Command(text="Help me make it warmer"))
        assert not s.step.edit and "picture" not in s.step.event()
        assert s.desktop.overlay.mark.owner[0] == "Warmth"
        panel.settings["Warmth"] = 2
        await s.obs.until(lambda _: bool(s.step.reading), s.clock.now(), 2)
        assert "0 to 2" in s.step.reading
        assert not panel.posts
        await send(p.Control(enabled=True))
        assert not s.teaching and not s.step
        await send(p.Command(text="Help me bring out the colors"))
        assert not panel.posts and s.step.edit
        picture = s.step.event()["picture"]
        assert isinstance(picture["frame"], int) and picture["frame"] > 0
        assert picture == dict(frame=picture["frame"], name="Saturation", before=0, after=1)
        assert s.step.edit.token not in repr(picture)
        apply = p.ApplyStep(token=s.step.edit.token)
        assert (await send(apply))["status"] == "verified"
        assert "picture" not in s.step.event()
        assert (await send(apply))["status"] == "held"
        assert (await send(p.Command(text="raise exposure by one")))["status"] == "verified"
        assert (await send(p.Command(text="undo just exposure")))["status"] == "verified"
        assert panel.settings == {"Warmth": 2, "Saturation": 1, "Exposure": 0}
        assert len(panel.posts) == 3
        assert s.desktop.receipt.serial == 3
        await send(p.Halt(reason="stop"))
        assert s.gate.paused
        assert (await send(apply))["status"] == "held" and len(panel.posts) == 3
    finally:
        await service.close()
        os.close(panel.fd)


async def test_value_without_changed_output_is_uncertain_and_never_resent(tmp_path):
    panel = Panel(tmp_path)
    service = Service(panel.send, Profile(), native_pipe=panel.path)
    panel.bad = "frozen"
    try:
        await service.connect(p.Connect(**CONNECT), 0)
        s = service.session
        s.set_control(True)
        await s.command("Help me raise saturation by two")
        token = s.step.edit.token
        result = await s.apply_step(token)
        assert result.status == "uncertain" and not result.verified
        assert len(panel.posts) == 1 and panel.settings["Saturation"] == 2
        assert (await s.apply_step(token)).status == "held"
        assert len(panel.posts) == 1 and not s.actions.history
    finally:
        await service.close()
        os.close(panel.fd)
