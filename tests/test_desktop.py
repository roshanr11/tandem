import os

import pytest

pytestmark = [
    pytest.mark.desktop,
    pytest.mark.skipif(
        os.environ.get("AFTERTOUCH_LAB") != "private", reason="requires ./scripts/isolated pytest"
    ),
]


async def test_full_editor():
    from lab.run import run

    result = await run()
    assert result["passed"], result.get("failure")
    assert result["cue_clean"]
    assert result["document"]["checks"]["no_global_undo"]
    events = result["trace"]
    assert any(e["kind"] == "late" for e in events)
    invalid = -1
    for e in events:
        if e["kind"] in ("invalidate", "brake"):
            invalid = e["epoch"]
        elif e["kind"] == "dispatch":
            assert e["epoch"] >= invalid


async def test_sample_buttons_on_child_protocol():
    import asyncio
    import time

    from aftertouch import protocol as p
    from aftertouch.sdk import Client
    from lab.environment import editor, wait_until

    async with editor(48) as trial:
        client = await Client.launch("--window", trial.surface.window, "--allow", "sliders")
        offers = []
        steps = []

        async def consume():
            async for msg in client.events():
                if msg.event == "sample_offer":
                    offers.append(msg.data)
                if msg.event == "trace" and msg.data["kind"] == "step":
                    steps.append(msg.data["ns"])

        watch = asyncio.create_task(consume())
        async with client:
            await client.connect(control=True, sliders=True)
            await client.send(p.Pace(seconds=0.36))
            pending = asyncio.create_task(client.command("raise saturation slowly"))
            await wait_until(lambda: len(steps) == 1)
            cue = time.monotonic_ns()
            await wait_until(lambda: len(steps) >= 2)
            result = await client.halt("there", cue_ns=cue)
            assert (await pending)["status"] == "stopped"
            await wait_until(lambda: offers)
            (shown,) = offers
            assert shown["active"] and shown["earlier"] == 1 and shown["current"] >= 2
            assert result["brake"]["cue"] == 1
            token = shown["token"]
            assert (await client.choose_sample("f" * 32, "earlier"))["status"] == "held"
            correction = await client.choose_sample(token, "earlier")
            assert correction["status"] == "verified" and correction["brake"]["corrected"]
            assert (await client.choose_sample(token, "earlier"))["status"] == "held"
            assert offers[1:] == [{"active": False}]
        await watch
        assert client.process.returncode == 0


async def test_explain_topic_by_button_or_speech_across_the_real_child_boundary():
    import asyncio
    import time

    from aftertouch import protocol as p
    from aftertouch.sdk import Client
    from lab.environment import editor, wait_until

    async with editor(48) as trial:
        client = await Client.launch("--window", trial.surface.window, "--allow", "sliders")
        guides, events = [], []

        async def consume():
            async for msg in client.events():
                if msg.event == "guide" and msg.data["active"]:
                    guides.append(msg.data)
                if msg.event == "trace":
                    events.append(msg.data)

        watch = asyncio.create_task(consume())
        async with client:
            await client.connect(control=True, sliders=True)
            for i in [0, 1]:
                await client.command("Help me improve this picture")
                await wait_until(lambda i=i: len(guides) == 2 * i + 1)
                topics = guides[-1]["explore"]
                token = topics["id"]
                assert (await client.apply_step(token))["status"] == "held"
                number = topics["titles"].index("Color intensity") + 1
                if i:
                    await client.send(p.Microphone(enabled=True))
                    now = time.monotonic_ns()
                    result = await client.send(
                        p.Speech(
                            interval="phrase",
                            revision=1,
                            start_ns=now,
                            end_ns=now,
                            text=f"Tandem, show option {number}",
                            final=True,
                        )
                    )
                else:
                    result = await client.show_option(token, number)
                assert result["status"] == "guided"
                await wait_until(lambda i=i: len(guides) == 2 * i + 2)
                cue = guides[-1]
                assert cue["tour"] and not cue["token"] and "Saturation" in cue["advice"]
                assert (await client.show_option(token, number))["status"] == "held"
                assert (await client.send(p.Simple(type="status")))["usage"]["requests"] == i + 1
                assert token not in str(events)
        await watch
        assert not any(e["kind"] == "dispatch" for e in events)
        assert client.process.returncode == 0


async def test_child_session():
    import asyncio
    import time

    from aftertouch import protocol as p
    from aftertouch.sdk import Client
    from aftertouch.types import Refused
    from lab.environment import editor

    async with editor() as trial:
        client = await Client.launch(
            "--window",
            trial.surface.window,
            "--allow",
            "sliders",
            "--config",
            "configs/simulation.toml",
        )
        seen = []

        async def consume():
            async for m in client.events():
                seen.append(m)

        watch = asyncio.create_task(consume())
        async with client:
            ready = await client.connect(control=True, sliders=True, request_budget=7)
            assert ready["phase"] == "ready" and ready["usage"]["limit"] == 7
            await client.send(p.Microphone(enabled=True))
            now = time.monotonic_ns()

            def words(text, revision):
                return p.Speech(
                    interval="same",
                    revision=revision,
                    start_ns=now,
                    end_ns=time.monotonic_ns(),
                    text=text,
                    final=True,
                )

            assert (await client.send(words("raise exposure by one", 1)))["status"] == "ignored"
            assert (await client.send(words("Aftertouch, raise exposure by one", 2)))[
                "status"
            ] == "verified"
            assert (await client.send(words("Aftertouch, raise exposure by one", 3)))[
                "status"
            ] == "ignored"
            pending = asyncio.create_task(client.command("raise saturation by one"))
            await asyncio.sleep(0.035)
            assert (await client.halt())["status"] == "paused"
            assert (await pending)["status"] == "stopped"
            assert (await client.command("undo exposure"))["status"] == "paused"
            assert (await client.send(p.Simple(type="resume")))["status"] == "ready"
            assert (await client.command("undo exposure"))["status"] == "verified"
            with pytest.raises(Refused):
                await client.answer("bogus", True)
            switch = await client.send(p.Switch(provider="rules"))
            assert switch["phase"] == "paused" and switch["muted"]
            assert (await client.command("resume"))["status"] == "ready"
            await client.send(p.Simple(type="handoff"))
            assert (await client.command("raise exposure by one"))["status"] == "held"
        await watch
        assert client.process.returncode == 0
        assert {e.event for e in seen} >= {"welcome", "state", "trace", "observation", "transcript"}
        assert sum(e.event == "trace" and e.data["kind"] == "dispatch" for e in seen) == 2
        assert all("Aftertouch," not in str(e) for e in seen if e.event == "trace")


@pytest.mark.parametrize("api", ["responses", "gemini"])
async def test_hosted_smoke_in_isolation(api, tmp_path):
    import shutil

    from aftertouch.adapters.live import Gemini
    from aftertouch.session import Settings
    from lab.hosted import exercise

    from .test_adapters import HTTPStub, LiveStub

    audio = api == "gemini"
    if audio and not (shutil.which("espeak-ng") and shutil.which("ffmpeg")):
        pytest.skip("install espeak-ng and ffmpeg for the audio contract")
    async with LiveStub(str(tmp_path / "live.sock")) as stub:
        p = Gemini(connector=stub.open) if audio else HTTPStub(api).planner()
        result = await exercise(
            p, Settings(local_only=False), consent=p.capabilities.destination, audio=audio
        )
        assert result["passed"]
        if audio:
            assert result["statistics"]["audio_ms"] > 500
            assert result["statistics"]["frames"] >= 1
            assert result["statistics"]["responses"] == 1
        else:
            assert len(result["inference"]) == 1


@pytest.mark.parametrize("mode,expected", [("drag", 42), ("keys", 43)])
async def test_host_crash_releases_only_its_inputs(mode, expected):
    import asyncio
    import json
    import sys

    from Xlib import X

    from benchmarks.pointer import board
    from lab.environment import Driver, app_environment, wait_until

    async with board(641) as trial:
        observer = Driver()
        try:
            child = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "tests.held_child",
                trial.surface.window,
                mode,
                env=app_environment(),
            )
            assert await asyncio.wait_for(child.wait(), 6) == expected
            root = observer.d.screen().root
            await wait_until(
                lambda: (
                    not (root.query_pointer().mask & X.Button1Mask)
                    and not any(observer.d.query_keymap())
                )
            )
            if mode == "drag":
                await wait_until(lambda: '"kind": "place"' in trial.audit.read_text())
                events = [json.loads(line) for line in trial.audit.read_text().splitlines()]
                assert sum(e["kind"] == "grab" for e in events) == 1
                assert sum(e["kind"] == "place" for e in events) == 1
                final = json.loads(trial.document.read_text())
                assert not final["arrived"] and [final["x"], final["y"]] != final["origin"]
        finally:
            observer.close()


@pytest.mark.parametrize("variant", ["two", "single", "changed", "reversed"])
async def test_reference_is_bound_to_the_humans_words(variant):
    from benchmarks.pointing import run

    result = await run(242, variant)
    assert result["exact"], {k: v for k, v in result.items() if k != "trace"}


@pytest.mark.parametrize(
    "variant",
    [
        "button-reverted",
        "shortcut-changed",
        "menu-reverted",
        "ax-changed",
        "typing",
        "heading-voice",
        "heading-text",
        "stop-review",
    ],
)
async def test_draft_outcomes(variant):
    from benchmarks.letters import run

    result = await run(281, variant)
    assert result["exact"], {k: v for k, v in result.items() if k != "trace"}


async def test_sdk_example():
    from examples.session import exercise

    report = await exercise(verbose=False)
    assert report["observations"] > 1 and report["actions"] >= 2
    assert report["commit"] == "held" and report["reviews"] == 1
    assert report["edit"] == "stopped" and report["exit"] == 0


@pytest.mark.parametrize(
    "variant", ["overlap-ax", "overlap-pixel", "duplicate", "moved", "vanish", "shift", "noop"]
)
async def test_visible_surface_changes(variant):
    from benchmarks.surfaces import run

    result = await run(884, variant)
    assert result["exact"], {k: v for k, v in result.items() if k != "trace"}


async def test_narration_is_content_with_manual_handoff():
    from benchmarks.narration import run

    result = await run(547)
    assert result["exact"], {k: v for k, v in result.items() if k != "trace"}


@pytest.mark.parametrize(
    "situation,variant",
    [
        ("moving", "prepared"),
        ("duplicate", "direct"),
        ("correction", "prepared"),
        ("late", "serial"),
        ("late", "direct"),
        ("still", "prepared"),
    ],
)
async def test_persistent_selection_of_visible_swatch(situation, variant):
    from benchmarks.reaction import run

    result = await run(768, situation, variant)
    assert result["exact"], {k: v for k, v in result.items() if k != "trace"}
    if situation == "late":
        assert result["reground"] == 1
    if situation == "still":
        assert result["reused"] == 1
    if situation == "correction":
        assert result["wrong_early"] == 1 and not result["early_posts"]


@pytest.mark.parametrize("image", ["start", "latest"])
async def test_mid_utterance_reflow_at_live_transport(image):
    import shutil

    if not (shutil.which("espeak-ng") and shutil.which("ffmpeg")):
        pytest.skip("install espeak-ng and ffmpeg for the audio contract")
    from benchmarks.media import run

    r = await run(618, image)
    assert r["checks"]["rate"] and r["checks"]["updated_pixels"] and r["checks"]["pcm_complete"]
    assert r["frames"] > r["peer_frames"] >= 2 and r["obsolete"] == 0
    if image == "start":
        assert not r["exact"] and r["status"] == "held" and not r["posts"]
    else:
        assert r["exact"] and r["document"]["actions"] == 1


@pytest.mark.parametrize("laptop", [False, True])
@pytest.mark.parametrize("options", [("--tour", "--clarify", "--topics"), ("--follow",)])
async def test_guided_practice_verifies_the_reopened_image(options, laptop):
    import asyncio
    import sys

    wrapper = ["./scripts/isolated", "--laptop"] if laptop else []
    child = await asyncio.create_subprocess_exec(
        *wrapper, sys.executable, "-m", "lab.guide", *options
    )
    try:
        assert await asyncio.wait_for(child.wait(), 32) == 0
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


@pytest.mark.parametrize(
    "script", ["tests.studio_child", "tests.voice_start_child", "lab.readings"]
)
async def test_practice_controls(script):
    import asyncio
    import sys

    child = await asyncio.create_subprocess_exec(sys.executable, "-m", script)
    try:
        assert await asyncio.wait_for(child.wait(), 30) == 0
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


@pytest.mark.parametrize(
    "route,mode", [("button", "yes"), ("shortcut", "decline"), ("menu", "veto"), ("ax", "probe")]
)
async def test_local_review_stages(route, mode):
    from benchmarks.reviews import run

    row = await run(7142, route, mode)
    assert row["exact"], (row["checks"], row["document"])
    assert not row["unexpected"]
    assert not row["indirect_prompts"]
    assert row["document"]["commits"] == int(mode == "yes")


async def test_original_svg_in_an_unmodified_inkscape():
    import shutil

    if not shutil.which("inkscape"):
        pytest.skip("install Inkscape 1.4 for the SVG round trip")
    from benchmarks.printshop import run

    row = await run(150)
    assert row["exact"], (row["statuses"], row["document"])


async def test_inkscape_undo_through_matched_rgba_field(tmp_path):
    import shutil

    if not shutil.which("inkscape"):
        pytest.skip("install Inkscape 1.4 for RGBA undo")
    from lab.printshop import controls, grant, open_print, save
    from lab.seaclock import print_svg
    from lab.svgscore import contents

    seed = 4708
    path = tmp_path / "Exact.svg"
    initial = print_svg(seed)
    path.write_text(initial)
    async with open_print(path, seed, selecting=True) as study:
        assert study.sample() == "#d4697d"
        async with controls(study) as s:
            await s.connect([grant(study.surface)])
            held = await s.command("raise saturation by one")
            assert held.status == "held" and "exact color" in held.message
            assert not any(e.kind == "dispatch" for e in s.trace.snapshot())
        async with controls(study, exact_color=True) as s:
            await s.connect([grant(study.surface)])
            adjusted = await s.command("raise saturation by one")
            assert adjusted.verified, adjusted
            assert study.sample() == "#d5687d"
            restored = await s.command("undo saturation")
            assert restored.verified, restored
            assert study.sample() == "#d4697d"
            assert [e.data["op"] for e in s.trace.snapshot() if e.kind == "dispatch"] == [
                "set",
                "restore_group",
            ]
            assert not (await s.command("type abcdefaa")).verified
        await save(study)
    async with open_print(path, seed, selecting=False) as reopened:
        assert reopened.sample() == "#d4697d"
    assert contents(path.read_text()) == contents(initial)


async def test_inkscape_pronoun_after_a_delayed_preflight(tmp_path):
    import shutil
    import time

    if not shutil.which("inkscape"):
        pytest.skip("install Inkscape 1.4 for dropped preflight")
    from aftertouch.adapters.rules import Rules
    from aftertouch.desktop.x11 import XDesktop
    from aftertouch.session import Session, Settings
    from lab.printshop import grant, open_print, save
    from lab.seaclock import print_svg
    from lab.svgscore import contents

    class Stalled(XDesktop):
        def check(self, frame, control, stroke):
            super().check(frame, control, stroke)
            if control and control.name == "Lightness":
                time.sleep(0.225)

    seed = 4725
    path = tmp_path / "Dusk.svg"
    initial = print_svg(seed)
    path.write_text(initial)
    async with open_print(path, seed, selecting=True) as study:
        x = Stalled(
            [study.surface], numbers_only=True, hsl_srgb8=True, rgba_windows=(study.surface,)
        )
        async with Session(x, Rules(), Settings(fps=8)) as s:
            await s.connect([grant(study.surface)])
            assert (await s.command("raise saturation by one")).verified
            assert study.sample() == "#dc9468"
            missed = await s.command("raise lightness by one")
            assert missed.status == "held" and "too old" in missed.message
            response = await s.command("Actually, undo just that. Keep the color.")
            assert response.status == "question"
            assert [e.data["op"] for e in s.trace.snapshot() if e.kind == "dispatch"] == ["set"]
            assert study.sample() == "#dc9468"
        await save(study)
    async with open_print(path, seed, selecting=False) as reopened:
        assert reopened.sample() == "#dc9468"
    assert contents(path.read_text()) == contents(initial.replace("#db9469", "#dc9468"))


async def test_inkscape_practice_bar_with_keyboard_only():
    import asyncio
    import shutil
    import sys

    if not shutil.which("inkscape"):
        pytest.skip("Install Inkscape for the keyboard-only practice desktop")
    child = await asyncio.create_subprocess_exec(sys.executable, "-m", "tests.print_studio_child")
    try:
        assert await asyncio.wait_for(child.wait(), 32) == 0
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def test_lightness_tie_from_spoken_run_8120(tmp_path):
    """Same print and preceding increments as the recorded half-code refusal."""
    import asyncio
    import shutil

    if not shutil.which("inkscape"):
        pytest.skip("install Inkscape 1.4 for color quantization")
    from lab.printshop import controls, grant, open_print, save
    from lab.seaclock import print_svg
    from lab.svgscore import contents, edited

    seed = 8120
    path = tmp_path / "Amber.svg"
    initial = print_svg(seed)
    path.write_text(initial)
    async with open_print(path, seed, selecting=True) as study:
        async with controls(study, exact_color=True) as s:
            await s.connect([grant(study.surface)])
            for _ in range(5):
                assert (await s.command("raise saturation by one")).verified
            await asyncio.sleep(0.08)
            held = study.sample()
            assert held == "#eb6947"
            action = await s.command("raise lightness by ten")
            assert action.verified, action
            await asyncio.sleep(0.08)
            assert study.sample() == edited(held, 1, 10) == "#f08e75"
            assert sum(e.kind == "quantized_step" for e in s.trace.snapshot()) == 1
            assert (await s.command("undo just that")).verified
            await asyncio.sleep(0.08)
            assert study.sample() == held
            assert sum(e.kind == "dispatch" for e in s.trace.snapshot()) == 7
        await save(study)
    async with open_print(path, seed, selecting=False) as reopened:
        assert reopened.sample() == held
    assert contents(path.read_text()) == (held, contents(initial)[1])


async def test_mid_capture_color_change_never_mixes_two_states(tmp_path):
    """Force a redraw between the two public AT-SPI reads. No agent dispatch."""
    import shutil
    import time

    if not shutil.which("inkscape"):
        pytest.skip("install Inkscape 1.4 for inspector consistency")
    from aftertouch.desktop.color import ColorDisagreement
    from aftertouch.types import SupersededFrame
    from lab.printshop import inspector, open_print
    from lab.seaclock import print_svg

    seed = 9203
    path = tmp_path / "Change.svg"
    path.write_text(print_svg(seed))
    async with open_print(path, seed, selecting=True) as study:
        reader = inspector(study.surface, exact_color=True)
        try:
            original = reader.capture(study.surface).find("Saturation")
            rect = original.rect
            seen = reader.ax._hex_value
            calls = 0

            def click_after_read(*a):
                nonlocal calls
                state = seen(*a)
                if not calls:
                    study.driver.click(rect.x + rect.w - 9, rect.center[1])
                    time.sleep(0.15)
                calls += 1
                return state

            reader.ax._hex_value = click_after_read
            with pytest.raises(SupersededFrame):
                reader.capture(study.surface)
            current = reader.capture(study.surface).find("Saturation")
            assert current.value > original.value
            assert study.sample() == "#" + bytes(current.linked.rgb).hex()
            # An identical transition during preflight always refuses input,
            # even if a fresh observation could corroborate the new color.
            calls = 0
            with pytest.raises(ColorDisagreement):
                reader.ax.read(study.surface)
            assert calls == 1

            # A stale or permanently inconsistent field is a loss of scope.
            def stale(*a):
                field, _ = seen(*a)
                return field, "000000ff"

            reader.ax._hex_value = stale
            with pytest.raises(ColorDisagreement):
                reader.capture(study.surface)
        finally:
            reader.close()


@pytest.mark.parametrize("interrupted", [False, True])
async def test_command_waits_for_a_frame_after_focus_returns(interrupted):
    from types import SimpleNamespace

    from lab.studio import Desk

    desk = Desk(None, passage=True)
    desk.attached = True
    gate = SimpleNamespace(epoch=8, paused=False)
    calls = []

    async def read(*, after_ns):
        # Cue at 100. At 110 the bar still had focus. X confirmed the
        # editor at 120. Only a later observation may inform a new command.
        calls.append(("read", after_ns))
        if interrupted:
            gate.epoch += 1

    async def command(text, *, cue_ns):
        calls.append((text, cue_ns))
        return SimpleNamespace(message="done")

    desk.session = SimpleNamespace(
        actions=SimpleNamespace(moving=False),
        gate=gate,
        clock=SimpleNamespace(now=lambda: 120),
        obs=SimpleNamespace(fresh=read),
        command=command,
    )
    desk.show_result = lambda result: calls.append(result.message)
    await desk.submit("move left", desk.generation, 100)
    assert calls == [("read", 120)] + ([] if interrupted else [("move left", 100), "done"])


async def test_steer_grid_with_the_keyboard_bar():
    import asyncio
    import sys

    child = await asyncio.create_subprocess_exec(sys.executable, "-m", "tests.passage_child")
    try:
        assert await asyncio.wait_for(child.wait(), 40) == 0
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def test_blank_clock_preview_keyboard_stop_and_save():
    import asyncio
    import shutil
    import sys

    if not shutil.which("tesseract"):
        pytest.skip("Install tesseract-ocr-eng")
    child = await asyncio.create_subprocess_exec(sys.executable, "-m", "tests.workshop_child")
    try:
        assert await asyncio.wait_for(child.wait(), 45) == 0
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


def test_feedback_mic_quiet_and_headset_opt_in():
    import subprocess
    import sys

    subprocess.run([sys.executable, "-m", "tests.feedback_child"], check=True, timeout=15)


async def test_kdenlive_grading_strip_with_only_keys():
    """Editor-specific optical regression on the documented English Qt layout."""
    import asyncio
    import shutil
    import sys

    if not all(shutil.which(program) for program in ("kdenlive", "melt", "ffmpeg", "tesseract")):
        pytest.skip("Install Kdenlive 24.12.3, melt, ffmpeg and Tesseract English")
    check = await asyncio.create_subprocess_exec(
        "kdenlive", "--version", stdout=asyncio.subprocess.PIPE
    )
    output, _ = await asyncio.wait_for(check.communicate(), 10)
    if check.returncode or b"24.12.3" not in output:
        pytest.skip("Tested Kdenlive layout is 24.12.3")
    child = await asyncio.create_subprocess_exec(sys.executable, "-m", "tests.video_studio_child")
    try:
        assert await asyncio.wait_for(child.wait(), 90) == 0
    finally:
        if child.returncode is None:
            child.terminate()
            await child.wait()


async def test_literal_status_words_in_an_unmodified_editor(tmp_path):
    """The document can say 'error'. Only observations determine the result."""
    import asyncio
    import shutil

    from aftertouch.adapters.rules import Rules
    from aftertouch.desktop.x11 import XDesktop
    from aftertouch.policy import Grant
    from aftertouch.session import Session
    from lab.environment import Driver, process, wait_until

    if not shutil.which("mousepad"):
        pytest.skip("Mousepad is needed for the independent file check")
    text = "Busy, skipped, denied. Error. Stop and resume."
    file = tmp_path / "Status.txt"
    file.write_text("")
    async with process("mousepad", "--disable-server", str(file)) as surface:
        driver = Driver()
        try:
            driver.focus(surface)
        finally:
            driver.close()
        host = XDesktop([surface], text_windows=(surface,))
        grant = Grant(
            surface,
            control=True,
            editable=True,
            disposable=True,
            shortcuts=frozenset([("ctrl", "s")]),
        )
        async with Session(host, Rules()) as session:
            await session.connect([grant])
            first = await session.command(f'Help me type "{text}"')
            assert first.status == "guided" and session.step and session.step.edit
            token = session.step.edit.token
            assert text in session.step.edit.label
            assert file.read_text() == ""
            # Repeated callbacks may race. Only one can consume the review.
            attempts = await asyncio.gather(*(session.apply_step(token) for _ in range(4)))
            assert sum(result.verified for result in attempts) == 1
            assert not (await session.apply_step(token)).verified
            assert (await session.command("Save")).verified
            await wait_until(lambda: file.read_text() == text)
        assert file.read_text() == text


async def test_mousepad_real_menu_headings_no_desktop_pixels_or_input(monkeypatch):
    from Xlib.ext import xtest
    from Xlib.xobject import drawable

    from aftertouch.desktop.atspi import Accessibility
    from lab.tools import run

    def unexpected(*args, **kwargs):
        pytest.fail(
            "The tool reader should not capture pixels, send input or open an action interface"
        )

    monkeypatch.setattr(xtest, "fake_input", unexpected)
    monkeypatch.setattr(drawable.Drawable, "get_image", unexpected)
    monkeypatch.setattr(Accessibility, "__init__", unexpected)
    await run("mousepad")


async def test_public_tool_client_cannot_arm_or_expose_the_document():
    import asyncio

    from aftertouch import protocol as p
    from aftertouch.sdk import Client
    from aftertouch.types import Refused
    from lab.tools import selected

    async with selected("mousepad") as (surface, document):
        original = document.read_text()
        client = await Client.launch("--window", surface.window, "--tools-only")
        async with client:
            ready = await client.connect()
            assert ready["teaching"] and ready["muted"]
            with pytest.raises(Refused):
                await client.send(p.Control(enabled=True))
            answer = await client.command("How do I look for a word?")
            assert answer["status"] == "guided"
            async with asyncio.timeout(5):
                async for msg in client.events():
                    assert original.strip() not in repr(msg)
                    if msg.event == "guide" and msg.data.get("active"):
                        assert "Search" in msg.data["advice"]
                        assert not msg.data["edit"] and not msg.data["token"]
                        break
                else:
                    pytest.fail("No tool hint")
            await client.command("end guide")
            response = await client.command("type changed")
            assert not response.get("verified")
        assert document.read_text() == original


async def test_mousepad_interrupted_insertion_reports_a_verified_prefix(tmp_path):
    """A second X client takes over. Verify the file with a separate save."""
    import asyncio
    import re
    import shutil

    from aftertouch.adapters.rules import Rules
    from aftertouch.desktop.x11 import XDesktop
    from aftertouch.policy import Grant
    from aftertouch.session import Session
    from aftertouch.types import Phase
    from lab.environment import Driver, process, wait_until

    if not shutil.which("mousepad"):
        pytest.skip("Mousepad is needed for the independent file check")
    text = "Keep the sunset and leave the lighthouse alone."
    file = tmp_path / "Sunset.txt"
    file.write_text("")
    async with process("mousepad", "--disable-server", str(file)) as surface:
        driver = Driver()
        try:
            driver.focus(surface)
            driver.move(1360, 810)
            host = XDesktop([surface], text_windows=(surface,))
            grant = Grant(surface, control=True, editable=True, disposable=True)
            async with Session(host, Rules()) as session:
                await session.connect([grant])
                work = asyncio.create_task(session.command(f'type "{text}"'))
                await wait_until(
                    lambda: session.actions.insertion and session.actions.insertion.verified >= 2
                )
                driver.move(*surface.bounds.center)
                await wait_until(lambda: session.phase == Phase.PAUSED)
                assert not (await work).verified
                match = re.search(r"Verified (\d+) of (\d+) typing steps", session.notice)
                assert match and int(match.group(2)) == len(text)
                count = int(match.group(1))
                assert 2 <= count < len(text) and text not in session.notice
                assert session.gate.paused
                ledger = session.trace.snapshot()
                brake = next(
                    e for e in ledger if e.kind == "brake" and e.data["reason"] == "takeover"
                )
                sent = [e for e in ledger if e.kind == "dispatch"]
                assert count <= len(sent) <= count + 1
                assert all(e.n < brake.n for e in sent)
                await session.resume()
                await session.obs.fresh(after_ns=session.clock.now())
                assert not any(
                    e.kind == "dispatch" and e.n > brake.n for e in session.trace.snapshot()
                )
            # The OS may complete a key that was already posted. Saving
            # outside the session measures that separately from readback.
            driver.key("Control_L", "s")
            await wait_until(lambda: file.read_text() == text[: len(sent)])
        finally:
            driver.close()


async def test_command_finder_reads_real_paths_only_on_request(monkeypatch):
    import io
    import sys
    from contextlib import redirect_stdout

    from Xlib.ext import xtest
    from Xlib.xobject import drawable

    from aftertouch.cli import find_menu
    from aftertouch.desktop.atspi import Accessibility
    from aftertouch.desktop.tools import ToolDesktop, ToolLabels
    from aftertouch.types import Refused
    from lab.tools import selected

    def unexpected(*args, **kwargs):
        pytest.fail("Unexpected capture, event, menu read or write connection")

    async with selected("mousepad") as (target, file):
        original = file.read_bytes()
        monkeypatch.setattr(xtest, "fake_input", unexpected)
        monkeypatch.setattr(drawable.Drawable, "get_image", unexpected)
        monkeypatch.setattr(Accessibility, "__init__", unexpected)
        host = ToolDesktop(target)
        try:
            with monkeypatch.context() as mask:
                mask.setattr(ToolLabels, "menu_paths", unexpected)
                assert host.capture(target).focused
                with pytest.raises(Refused):
                    host.find_menu(target, " ")
            for phrase, path in (
                ("How do I look for a word?", "Search → Find"),
                ("Select everything", "Edit → Select All"),
                ("Where are line numbers?", "View → Line Numbers"),
                ("Where do I turn on word wrap?", "Document → Word Wrap"),
            ):
                hits = host.find_menu(target, phrase)
                assert [hit.title for hit in hits] == [path]
            assert not host.find_menu(target, "Email the file")
            assert host.overlay.id is None and host.seq == 1
            assert host.capture(target).focused
            queries = iter([host.ax.menu_paths(target, float("inf")), ()])
            monkeypatch.setattr(host.ax, "menu_paths", lambda *_: next(queries))
            with pytest.raises(Refused, match="changed"):
                host.find_menu(target, "word wrap")
        finally:
            host.close()
        monkeypatch.setattr(sys, "stdin", io.StringIO("word wrap\n"))
        output = io.StringIO()
        with redirect_stdout(output):
            find_menu(target.window)
        assert output.getvalue().startswith("Document → Word Wrap")
        assert original.decode().strip() not in output.getvalue()
        assert target.document not in output.getvalue()
        assert file.read_bytes() == original


@pytest.mark.parametrize("laptop", [False, True])
@pytest.mark.parametrize("keyboard", [False, True])
async def test_stock_gnumeric_keeps_its_cells_and_input_device(keyboard, laptop, tmp_path):
    import asyncio
    import json
    import shutil
    import sys

    if not (shutil.which("gnumeric") and shutil.which("ssconvert")):
        pytest.skip("Install Gnumeric with ssconvert for the spreadsheet check")
    # Use another application process and its own Qt event loop. The
    # returned values are from a separately reopened disposable workbook.
    # Keep the result separate from any desktop services sharing stdout.
    result = tmp_path / "workbook.json"
    wrapper = ["./scripts/isolated", "--laptop"] if laptop else []
    child = await asyncio.create_subprocess_exec(
        *wrapper,
        sys.executable,
        "-m",
        "lab.sheet_check",
        "--report",
        str(result),
        "--seed",
        "581" if keyboard else "924",
        *(["--keyboard"] if keyboard else []),
    )
    try:
        assert await asyncio.wait_for(child.wait(), 40) == 0
        report = json.loads(result.read_text(encoding="utf-8"))
        assert report["actions_by_tandem"] == 0
        assert report["topic_extra_requests"] == (None if keyboard else 0)
        assert report["cue"] == "Sum"
        assert report["interaction"] == ("keyboard" if keyboard else "pointer and keyboard")
        assert report["formula"] == "=SUM(B3:B7)"
        assert report["original_cells_unchanged"] == 32
        assert report["reopened"] == report["expected"] > 0
    finally:
        if child.returncode is None:
            child.terminate()
            await child.wait()


def test_spreadsheet_profile_requires_private_toolbar_guidance():
    from dataclasses import replace
    from types import SimpleNamespace

    from aftertouch.adapters.rules import Rules
    from aftertouch.config import Profile, Provider
    from lab.sheet import accepts_tools

    config = Profile()
    assert accepts_tools(config, Rules())
    assert not accepts_tools(Profile(planner=Provider(options={"sliders_only": True})), Rules())
    for change in [dict(local=False), dict(modalities=("text", "image/jpeg"))]:
        capabilities = replace(Rules.capabilities, **change)
        assert not accepts_tools(config, SimpleNamespace(capabilities=capabilities))
