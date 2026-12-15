"""Make an uncut, real-time recording of the private synthetic speech regression."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from decimal import Decimal
from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer

from aftertouch.config import load
from aftertouch.speech import RATE
from aftertouch.timing import SECOND

from . import audio
from .environment import Driver, require_isolated, wait_until
from .studio import Desk, application


def timecode(samples):
    ms = round(1000 * samples / RATE)
    minutes, seconds = divmod(ms // 1000, 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}:{seconds:02d}.{ms % 1000:03d}"


def write_audio(folder, start_ns, clips):
    """Place the very PCM fed to Vosk at each measured monotonic time."""
    timeline = bytearray()
    titles = ["WEBVTT", ""]
    for ns, pcm, text in clips:
        sample = round((ns - start_ns) * RATE / SECOND)
        if sample < len(timeline) // 2:
            raise ValueError("Overlapping commands or recording activated late")
        timeline.extend(bytes(2 * sample - len(timeline)))
        timeline.extend(pcm)
        titles.extend([f"{timecode(sample)} --> {timecode(len(timeline) // 2)}", text, ""])
    (folder / "speech.raw").write_bytes(timeline)
    (folder / "spoken.vtt").write_text("\n".join(titles) + "\n")


def mux(folder, output, start, clips, app="Cove"):
    write_audio(folder, start, clips)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            str(folder / "desktop.mkv"),
            "-f",
            "s16le",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-i",
            str(folder / "speech.raw"),
            "-i",
            str(folder / "spoken.vtt"),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:s",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-af",
            "apad=pad_dur=1",
            "-c:s",
            "mov_text",
            "-metadata:s:s:0",
            "language=eng",
            "-metadata",
            f"title=Tandem  ·  Synthetic voice in {app}  ·  Uncut",
            "-movflags",
            "+faststart",
            str(output),
        ],
        check=True,
    )
    output.with_suffix(".vtt").write_bytes((folder / "spoken.vtt").read_bytes())
    details = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-of",
            "json",
            "-show_entries",
            "stream=index,codec_name,codec_type,width,height,nb_frames,duration",
            str(output),
        ]
    )
    return {
        "capture": "private X11, real time, one take, no cuts",
        "speech": "eSpeak-ng PCM submitted to Vosk at real time, muxed by timestamp",
        "clock": "x11grab start time minus observed wall to monotonic offset",
        "checksum_sha256": hashlib.file_digest(output.open("rb"), "sha256").hexdigest(),
        **json.loads(details),
    }


class Take(Desk):
    def __init__(self, app, folder):
        super().__init__(app, synthetic=True)
        self.folder = folder
        self.process = None
        self.clips = []
        self.origin_ns = None

    async def open(self, session):
        await super().open(session)
        if (self.backdrop.width(), self.backdrop.height()) != (1440, 900):
            raise RuntimeError("Use scripts/film to create a new private desktop")
        driver = Driver()
        try:
            driver.move(1362, 678)
        finally:
            driver.close()
        self.meter = QTimer(self.panel)
        self.meter.timeout.connect(self.level)
        self.meter.start(38)
        self.panel.message(
            "Cove practice session    ·    Synthetic speech    ·    Local processing"
        )
        self.panel.hint.setText("Uncut   ·   1×")
        await asyncio.sleep(0.18)
        await self.start_capture()

    async def open_video(self, suite, session):
        self.video = True
        await super().open(session)
        if (self.backdrop.width(), self.backdrop.height()) != (
            1440,
            900,
        ) or self.panel.y() <= suite.surface.bounds.y + suite.surface.bounds.h:
            raise RuntimeError("Need a clear view of the Kdenlive practice window")
        self.panel.message(
            "Kdenlive practice cut    ·    Synthetic speech    ·    Local processing"
        )
        self.panel.hint.setText("Uncut   ·   1×")
        await asyncio.sleep(0.24)
        await self.start_capture()

    async def saving_video(self):
        self.panel.hint.setText("Test runner    ·    Ctrl + S")
        self.panel.message("Disconnected. The test runner will save the edit in Kdenlive.")
        await asyncio.sleep(1.14)

    async def video_saved(self):
        self.panel.hint.setText("Uncut   ·   1×")
        self.panel.message(
            "Saved. After recording, the test will reopen this cut and compare all 300 frames."
        )
        await asyncio.sleep(2.35)
        await self.stop_capture()

    async def start_capture(self):
        log = self.folder / "capture.log"
        offset = time.time_ns() - time.monotonic_ns()
        with log.open("wb") as out:
            self.process = await asyncio.create_subprocess_exec(
                "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-n",
                "-f",
                "x11grab",
                "-video_size",
                "1440x900",
                "-draw_mouse",
                "1",
                "-framerate",
                "30",
                "-i",
                os.environ["DISPLAY"],
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "ultrafast",
                "-crf",
                "13",
                "-pix_fmt",
                "yuv420p",
                "-fps_mode",
                "vfr",
                str(self.folder / "desktop.mkv"),
                stdin=asyncio.subprocess.PIPE,
                stderr=out,
            )
        await wait_until(
            lambda: "Output #0" in log.read_text() or self.process.returncode is not None, 6
        )
        match = re.search(r"Duration: N/A, start: (\d+\.\d+)", log.read_text())
        if self.process.returncode is not None or not match:
            raise RuntimeError("Capture failed. " + log.read_text()[-500:])
        self.origin_ns = int(Decimal(match[1]) * SECOND) - offset
        if abs(time.monotonic_ns() - self.origin_ns) > 3 * SECOND:
            raise RuntimeError("Unexpected capture timebase")
        await asyncio.sleep(1.15)

    def audio(self, start_ns, pcm, text):
        # No mock transcript. Only the recognizer writes into the bar.
        self.clips.append((start_ns, pcm, text))

    def level(self):
        current = 0.0
        if self.clips:
            ns, pcm, _ = self.clips[-1]
            sample = max(0, (time.monotonic_ns() - ns) * RATE // SECOND)
            chunk = np.frombuffer(pcm[max(0, sample - 570) * 2 : sample * 2], dtype="<i2")
            if len(chunk):
                current = min(1.0, float(np.abs(chunk.astype(np.float32)).mean()) / 3100)
        mic = self.panel.mic
        if mic.amplitude != current:
            mic.amplitude = current
            mic.update()

    async def listening(self):
        self.panel.hint.setText("F2  Type     ·     Esc twice  Stop")
        await asyncio.sleep(0.25)

    async def before_utterance(self):
        await asyncio.sleep(0.07 if self.session.actions.continuous else 0.47)

    async def after_cue(self):
        await asyncio.sleep(0.85)

    async def before_there(self):
        self.panel.message("Continuing briefly. Say “there” to hold the value.")
        await asyncio.sleep(1.19)

    async def exposed(self):
        await asyncio.sleep(0.94)

    async def participant(self):
        self.panel.hint.setText("Test input   ·   Mouse")
        self.panel.message("A separate mouse input will adjust Warmth.")
        await asyncio.sleep(0.88)

    async def handoff(self):
        await asyncio.sleep(1.6)

    async def saving(self):
        self.panel.hint.setText("Test runner    ·    Ctrl + S")
        self.panel.message("Control is off. The test runner will save the document.")
        await asyncio.sleep(0.75)

    async def saved(self):
        self.panel.hint.setText("Test runner    ·    Ctrl + Z")
        self.panel.message(
            "Saved. The test runner will undo one step to check that reopening restores it."
        )
        await asyncio.sleep(1.15)

    async def undone(self):
        self.panel.hint.setText("Test runner    ·    F5")
        self.panel.message("Reopening the saved file and checking the pixels.")
        await asyncio.sleep(0.9)

    async def finish(self, result):
        self.panel.hint.setText("Uncut   ·   1×")
        if result["passed"]:
            doc = result["document"]
            settings = doc["settings"]
            self.panel.message(
                "Reopened and verified    ·    Saturation {Saturation}    ·    Exposure {Exposure}    ·    Warmth {Warmth}".format(
                    **settings
                )
            )
        else:
            self.panel.message("Check failed. " + result.get("failure", "Inspect the document."))
        await asyncio.sleep(2.3)
        await self.stop_capture()

    async def stop_capture(self):
        if self.process is not None and self.process.returncode is None:
            try:
                await asyncio.wait_for(self.process.communicate(b"q\n"), 8)
            except TimeoutError:
                self.process.terminate()
                await self.process.wait()
                raise
            if self.process.returncode:
                raise RuntimeError("Video capture failed")


async def record(args):
    require_isolated()
    if not os.getenv("AFTERTOUCH_IP_BLOCKED") or not os.getenv("AFTERTOUCH_FILM"):
        raise SystemExit("Use scripts/film to create an empty, network-disabled desktop")
    output = args.output.absolute()
    if output.suffix != ".mp4" or any(
        output.with_suffix(s).exists() for s in (".mp4", ".vtt", ".json")
    ):
        raise SystemExit("Choose a new .mp4 path with no existing video, captions or data")
    output.parent.mkdir(exist_ok=True, parents=True)
    app = application()
    with tempfile.TemporaryDirectory(prefix="aftertouch-film-") as folder:
        take = Take(app, Path(folder))
        try:
            if args.video:
                from benchmarks import grade

                if args.config:
                    raise SystemExit("The video recording uses the local rules planner.")
                result = await grade.run(
                    app,
                    args.seed if args.seed is not None else 6301,
                    "speech",
                    args.model,
                    voice=args.voice,
                    take=take,
                )
            elif args.inkscape:
                from . import printvoice

                if args.config:
                    raise SystemExit("The Inkscape recording uses the local rules planner.")
                result = await printvoice.run(
                    args.model,
                    voice=args.voice,
                    seed=args.seed if args.seed is not None else 151,
                    take=take,
                )
            else:
                result = await audio.run(
                    args.model,
                    profile=load(args.config) if args.config else None,
                    seed=args.seed if args.seed is not None else 48,
                    voice=args.voice,
                    presenter=take,
                )
        finally:
            await take.stop_capture()
            if take.pump:
                await take.close()
        if not take.clips or take.origin_ns is None:
            raise RuntimeError("Missing audio")
        result["recording"] = await asyncio.to_thread(
            mux,
            take.folder,
            output,
            take.origin_ns,
            take.clips,
            "Kdenlive" if args.video else "Inkscape" if args.inkscape else "Cove",
        )
        output.with_suffix(".json").write_text(json.dumps(result, indent=2) + "\n")
        passed = result.get("exact", result["passed"]) if args.video else result["passed"]
        print("PASS" if passed else "FAIL", output)
        return passed


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("model", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--voice", default="en-us")
    ap.add_argument("--seed", type=int)
    which = ap.add_mutually_exclusive_group()
    which.add_argument(
        "--video",
        action="store_true",
        help="Continuous synthetic speech in an unmodified Kdenlive",
    )
    which.add_argument(
        "--inkscape",
        action="store_true",
        help="Continuous synthetic speech in an unmodified Inkscape",
    )
    raise SystemExit(0 if asyncio.run(record(ap.parse_args())) else 1)
