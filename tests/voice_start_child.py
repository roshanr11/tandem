"""Exercise microphone cancellation on a real private desktop without device access."""

import asyncio
import threading
from pathlib import Path
from unittest.mock import patch

from aftertouch.config import Profile
from lab import studio
from lab.environment import Driver, editor, wait_until


async def check():
    desk = studio.Desk(studio.application(), model=Path("example-only"))
    d = Driver()
    release = threading.Event()
    started = threading.Event()
    requests = []

    def load(*args, **kwargs):
        requests.append("model")
        started.set()
        assert release.wait(timeout=5)
        return object()

    async def no_device(*args, **kwargs):
        requests.append("device")
        raise OSError("Sensitive device name")

    def unavailable(*args, **kwargs):
        raise OSError("Sensitive model location")

    def click(button):
        point = button.mapToGlobal(button.rect().center())
        d.click(point.x(), point.y())

    with patch.object(studio.VoiceInput, "start", no_device):
        async with editor(48, staged=True) as trial:
            task = asyncio.create_task(desk.practice(trial, Profile()))
            try:
                await wait_until(lambda: desk.pump is not None)
                panel = desk.panel
                click(panel.delegate)
                await wait_until(lambda: desk.attached)
                assert desk.session.teaching
                with patch.object(studio, "VoskStream", load):
                    # Two presses in a single event-loop turn.
                    panel.mic.click()
                    panel.mic.click()
                    await asyncio.sleep(0.06)
                    assert not requests and desk.voice is None
                    click(panel.mic)
                    await wait_until(started.is_set)
                    assert panel.mic.isEnabled() and not panel.hands_free.isEnabled()
                    assert panel.mic.accessibleName() == "Cancel microphone setup"
                    click(panel.mic)
                    await wait_until(lambda: desk._opening is None)
                    assert panel.hands_free.isEnabled()
                    assert desk.session.muted and not panel.mic.live
                    assert "cancelled" in panel.last_note
                    release.set()
                    await wait_until(lambda: not desk._decoder_lock.locked())
                    assert requests == ["model"]
                    assert "cancelled" in panel.last_note
                    click(panel.mic)
                    await wait_until(lambda: "input device" in panel.last_note)
                    assert requests == ["model", "model", "device"]
                    assert "Sensitive" not in panel.last_note
                with patch.object(studio, "VoskStream", unavailable):
                    click(panel.mic)
                    await wait_until(lambda: "model folder" in panel.last_note)
                    assert "Sensitive" not in panel.last_note
                assert desk.session.muted and desk.voice is None and not panel.mic.live
                assert not any(e.kind == "dispatch" for e in desk.session.trace.snapshot())
            finally:
                release.set()
                desk.action("leave")
                await task
                d.close()


if __name__ == "__main__":
    asyncio.run(check())
