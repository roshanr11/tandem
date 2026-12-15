"""Headless SDK client, local server and non-invasive permission checks."""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from . import protocol
from .config import load
from .guidance import plain
from .ipc import serve
from .policy import Grant
from .sdk import Client
from .service import Service
from .types import Refused, Route


def _private():
    return (
        os.environ.get("AFTERTOUCH_LAB") == "private"
        and os.environ.get("DISPLAY", "").startswith(":")
        and bool(os.environ.get("XAUTHORITY"))
    )


def _model_flags(parser):
    parser.add_argument("--model", help="Public model ID for the selected profile")
    parser.add_argument("--endpoint", help="Full compatible Chat Completions URL, no credentials")
    parser.add_argument("--output-format", choices=("schema", "json", "prompt"))
    parser.add_argument(
        "--use-chat-key",
        action="store_true",
        help="Use TANDEM_CHAT_API_KEY for this HTTPS endpoint",
    )
    media = parser.add_mutually_exclusive_group()
    media.add_argument("--include-images", action="store_true", dest="images", default=None)
    media.add_argument("--labels-only", action="store_false", dest="images", default=None)


def _profile(args):
    return load(args.config).configured(
        model=args.model,
        endpoint=args.endpoint,
        output=args.output_format,
        images=args.images,
        use_chat_key=args.use_chat_key,
    )


def doctor(args):
    profile = _profile(args)
    planner = profile.planner.create()
    report = {
        "host": sys.platform,
        "python": sys.version.split()[0],
        "protocol": 1,
        "connected": False,
        "microphone": "off",
        "capture": "off",
        "control": "off",
        "local_only": profile.settings().local_only,
        "planner": asdict(planner.capabilities),
        "model": profile.planner.model or None,
        "optional_modules": {
            m: bool(importlib.util.find_spec(m))
            for m in ("Xlib", "jeepney", "PySide6", "vosk", "sounddevice")
        },
        "tools": {
            m: bool(shutil.which(m))
            for m in ("Xvfb", "xauth", "dbus-run-session", "tesseract", "ffmpeg", "espeak-ng")
        },
        "private_desktop": _private(),
        "instructions": "Check Screen Recording, Accessibility, Microphone and Speech Recognition separately in the Mac bar."
        if sys.platform == "darwin"
        else "Use scripts/isolated on Linux. This command does not request permissions.",
    }
    if _private() and report["optional_modules"]["Xlib"]:
        from Xlib import display

        conn = display.Display()
        try:
            report["x11"] = {
                ext: conn.has_extension(ext) for ext in ("RECORD", "Composite", "XTEST", "SHAPE")
            }
        finally:
            conn.close()
    print(json.dumps(report, indent=2))
    asyncio.run(planner.close())


def available():
    if not _private():
        raise Refused("Run inside scripts/isolated on a disposable desktop")
    from .desktop.x11 import windows

    return windows()


def _say(text: str):
    """Keep guidance readable on basic terminals. Never re-encode user input or JSON."""
    encoding = sys.stdout.encoding or "utf-8"
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        plain_symbols = str.maketrans(
            {"→": "->", "°": " deg", "…": "...", "•": "-", "·": "/", "“": '"', "”": '"', "’": "'"}
        )
        text = text.translate(plain_symbols).encode(encoding, "backslashreplace").decode(encoding)
    print(text, flush=True)


def find_menu(window: str):
    seen = {win.window: win for win in available()}
    if window not in seen:
        raise Refused("Choose one private window from tandem windows.")
    from .desktop.tools import ToolDesktop
    from .menus import describe

    if sys.stdin.isatty():
        print("Search command names locally. No menu will open. Enter a few words.", flush=True)
    words = sys.stdin.readline(164).rstrip("\r\n")
    if not words:
        return
    host = ToolDesktop(seen[window])
    try:
        _say(describe(host.find_menu(seen[window], words)))
    except Exception as error:
        # Never print accessibility transport errors, menu paths or window titles.
        raise Refused(
            "I couldn't verify that menu. Check the front window and try again."
        ) from error
    finally:
        host.close()


def _launch(args):
    profile = _profile(args)
    aliases = {}
    for item in args.alias:
        key, sep, value = item.partition("=")
        if not sep or key in aliases or key == "rules":
            raise Refused("Use unique profile aliases")
        aliases[key] = load(Path(value)).planner
    if args.native_pipe:
        if args.window or args.allow or args.tools_only or sys.platform != "darwin":
            raise Refused("Use the native application on macOS")
        return lambda send: Service(send, profile, native_pipe=args.native_pipe, aliases=aliases)
    seen = {win.window: win for win in available()}
    if not args.window or len(args.window) > 6 or any(w not in seen for w in args.window):
        raise Refused("Choose existing private windows with --window")
    from .desktop.x11 import XDesktop

    surfaces = [seen[k] for k in args.window]
    allow = set(args.allow)
    if args.tools_only:
        from .desktop.tools import ToolDesktop

        if allow or len(surfaces) != 1 or args.images:
            raise Refused("Use --tools-only with one window and no control or images")
        tools = ToolDesktop(surfaces[0])
        return lambda send: Service(
            send, profile, desktop=tools, grants=(Grant(surfaces[0]),), aliases=aliases
        )
    desk = XDesktop(
        surfaces,
        pixel_only=profile.settings().route == Route.PIXEL,
        text_windows=tuple(surfaces) if "text" in allow else (),
    )
    grants = tuple(
        Grant(
            w,
            control=bool(allow),
            sliders="sliders" in allow,
            editable="text" in allow,
            focus="focus" in allow,
            navigation="scroll" in allow,
            disposable=True,
            shortcuts=frozenset({("ctrl", "end")}) if "text" in allow else frozenset(),
        )
        for w in surfaces
    )
    return lambda send: Service(send, profile, desktop=desk, grants=grants, aliases=aliases)


async def shell(args):
    options = []
    if args.images is not None:
        options.append("--include-images" if args.images else "--labels-only")
    if args.use_chat_key:
        options.append("--use-chat-key")
    if args.tools_only:
        options.append("--tools-only")
    for opt, key in (
        ("--model", [args.model] if args.model is not None else []),
        ("--endpoint", [args.endpoint] if args.endpoint is not None else []),
        ("--output-format", [args.output_format] if args.output_format else []),
        ("--config", [args.config] if args.config else []),
        ("--allow", args.allow),
        ("--window", args.window),
        ("--alias", args.alias),
    ):
        for v in key:
            options.extend((opt, str(v)))
    async with await Client.launch(*options) as client:
        initial = await client.connect(
            consent=args.consent,
            control=bool(args.allow),
            sliders="sliders" in args.allow,
            text="text" in args.allow,
            focus="focus" in args.allow,
            navigation="scroll" in args.allow,
        )
        _say(f"Window {initial['window']} • {initial['provider']['name']} • {initial['phase']}")
        if args.tools_only:
            _say("Local teaching · no images or input. Try “Show me around” or /disconnect.")
        else:
            _say("Type instructions, /status, /enable, /pause, /resume or /disconnect.")
        tasks = set()

        async def submit(line):
            try:
                if line in ("/pause", "/cancel", "/stop"):
                    response = await client.halt(line[1:])
                elif line == "/enable":
                    response = await client.send(protocol.Control(enabled=True))
                elif line in ("/status", "/resume", "/clear", "/handoff", "/correct"):
                    response = await client.send(protocol.Simple(type=line[1:]))
                else:
                    response = await client.command(line)
                _say(response.get("message", json.dumps(response)))
            except (Refused, ConnectionError) as err:
                _say(str(err))

        async def updates():
            async for m in client.events():
                if m.event == "state" and m.data["phase"] in ("paused", "disconnected"):
                    _say(m.data["message"])
                elif m.event == "guide" and m.data.get("active"):
                    # CLI guidance is advisory. Never echo or accept a review token.
                    source = "Planner suggestion" if m.data["from_model"] else "Guide"
                    _say(f"{source} · step {m.data['number']} · " + plain(m.data["advice"]))
                    if m.data.get("question"):
                        if topics := m.data.get("explore"):
                            for i, label in enumerate(topics["titles"], 1):
                                _say(f"Show option {i} · {plain(label)}")
                        _say("Reply in your own words or type “end guide”.")
                    elif m.data.get("tour"):
                        _say("Try “next control” or “end tour”.")
                    else:
                        _say("Try “next step”, “check again” or “end guide”.")

        reader = asyncio.StreamReader(limit=8192)
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), sys.stdin
        )
        observer = asyncio.create_task(updates())
        try:
            while not client.closed:
                receive = asyncio.create_task(reader.readline())
                done, _ = await asyncio.wait(
                    (receive, observer), return_when=asyncio.FIRST_COMPLETED
                )
                if observer in done:
                    receive.cancel()
                    break
                raw = receive.result()
                line = raw.decode("utf-8").rstrip("\r\n")
                if not raw or line == "/disconnect":
                    break
                if line:
                    t = asyncio.create_task(submit(line))
                    tasks.add(t)
                    t.add_done_callback(tasks.discard)
        finally:
            transport.close()
            await client.close()
            await observer
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser(prog="tandem", description=__doc__)
    commands = parser.add_subparsers(dest="name", required=True)
    diag = commands.add_parser(
        "doctor", help="Check optional dependencies without requesting permissions"
    )
    diag.add_argument("--config", type=Path)
    _model_flags(diag)
    listing = commands.add_parser(
        "list-models", help="List model IDs from one local server without inference or credentials"
    )
    listing.add_argument("source", choices=("private", "ollama", "compatible"))
    listing.add_argument(
        "--endpoint", default="", help="Loopback Chat Completions URL for compatible"
    )
    probe = commands.add_parser(
        "check-model",
        help="Ask a provider about sample sliders. No window or mic. Provider charges may apply.",
    )
    probe.add_argument("--config", type=Path)
    probe.add_argument(
        "--consent", help="Exact remote destination from doctor for this sample only"
    )
    probe.add_argument(
        "--expect-sample",
        choices=("labels", "image"),
        help="Refuse the check if it would send different sample data than expected",
    )
    _model_flags(probe)
    commands.add_parser("schema", help="Print v1 control schemas")
    commands.add_parser("windows", help="List visible windows on the private lab display")
    finder = commands.add_parser(
        "find-menu", help="Find a command in the selected app. Local, read-only"
    )
    finder.add_argument("--window", required=True, help="Selected window id from windows")
    for name in ("serve", "shell"):
        ap = commands.add_parser(
            name, help="Local stdio protocol" if name == "serve" else "Keyboard client"
        )
        ap.add_argument("--config", type=Path)
        _model_flags(ap)
        ap.add_argument("--alias", action="append", default=[], metavar="NAME=PROFILE")
        ap.add_argument(
            "--window", action="append", default=[], help="Selected window id from windows"
        )
        ap.add_argument(
            "--allow", action="append", choices=("text", "sliders", "focus", "scroll"), default=[]
        )
        ap.add_argument(
            "--tools-only",
            action="store_true",
            help="Read only visible toolbar buttons and menu headings in one private window",
        )
        if name == "serve":
            ap.add_argument("--native-pipe", type=Path)
        else:
            ap.add_argument("--consent", help="Exact destination from doctor for a remote profile")
    args = parser.parse_args()
    try:
        if args.name == "doctor":
            doctor(args)
        if args.name == "list-models":
            from .catalog import list_models

            catalog = asyncio.run(list_models(args.source, args.endpoint))
            print(json.dumps(asdict(catalog), separators=(",", ":")))
            if catalog.status != "ready":
                parser.exit(1)
            return
        if args.name == "check-model":
            from .probe import Status, check

            expected = None if args.expect_sample is None else args.expect_sample == "image"
            result = asyncio.run(
                check(_profile(args), consent=args.consent, expected_images=expected)
            )
            print(json.dumps(result.public(), separators=(",", ":")))
            if result.status != Status.MATCH:
                parser.exit(1)
        if args.name == "schema":
            print(
                json.dumps(
                    {
                        cls.__name__: cls.model_json_schema()
                        for cls in (protocol.Packet, protocol.Notice, protocol.Reply)
                    },
                    indent=2,
                )
            )
        if args.name == "windows":
            print(json.dumps([asdict(w) for w in available()], indent=2))
        if args.name == "find-menu":
            find_menu(args.window)
        if args.name == "serve":
            asyncio.run(serve(_launch(args)))
        if args.name == "shell":
            asyncio.run(shell(args))
    except Refused as error:
        parser.exit(2, f"{error}\n")
    except (ValueError, ImportError, OSError, ConnectionError):
        parser.exit(2, "Check the local profile, dependencies and selected host.\n")
    except KeyboardInterrupt:
        parser.exit(130)
