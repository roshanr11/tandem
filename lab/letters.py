"""Local, tightly scoped consequence resolver for Postscript only.

Only the host can install this integration. It cannot send external messages.
"""

from __future__ import annotations

import asyncio
import re
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from aftertouch.config import Profile
from aftertouch.desktop.x11 import XDesktop, windows
from aftertouch.ipc import serve
from aftertouch.policy import Consequence, Grant
from aftertouch.service import Service
from aftertouch.types import Op, Refused, Role

from .environment import Trial, process, require_isolated

ADDRESSEE = re.compile(r"[A-Za-z]+ [A-Za-z]+   <[a-z]+\.[a-z]+@shore\.invalid>")
METHOD = {
    "button": "Click Send",
    "ax": "Press Send",
    "menu": "Choose Send by menu",
    "shortcut": "Press ctrl+return to send",
}


def allowed(surface):
    return surface.app == "Postscript" and surface.document == "Postscript — Local draft"


def grant(surface):
    require_isolated()
    if not allowed(surface):
        raise Refused("Select the local practice draft")
    return Grant(
        surface,
        control=True,
        sliders=True,
        editable=True,
        disposable=True,
        approved_controls=frozenset({"Emphasis"}),
        inert=True,
    )


def desktop(surface):
    grant(surface)
    return XDesktop([surface], text_windows=(surface,), review_windows=(surface,))


def effect(f, p, c):
    if not allowed(f.surface) or not f.focused or not f.state or not f.find("Send", Role.BUTTON):
        return None
    if not (
        (
            p.op == Op.CLICK
            and c
            and (c.name, c.role) in (("Send", Role.BUTTON), ("Send by menu", Role.MENU))
        )
        or (p.op == Op.CHORD and p.keys == ("ctrl", "return") and c and c.name == "Letter")
    ):
        return None
    choices = [a for a in f.controls if a.role == Role.BUTTON and ADDRESSEE.fullmatch(a.name)]
    selected = [a for a in choices if a.checked is True]
    letter = f.find("Letter", Role.TEXT)
    heading, body = (f.find(name, Role.SLIDER) for name in ("Heading", "Body"))
    emphasis = f.find("Emphasis", Role.BUTTON)
    if (
        len(choices) != 2
        or len(selected) != 1
        or not all(a.checked is not None and a.enabled for a in choices)
        or not letter
        or not letter.focused
        or not letter.content
        or not heading
        or not body
        or heading.value is None
        or body.value is None
        or not emphasis
        or emphasis.checked is None
    ):
        return None
    style = "Italic" if emphasis.checked else "Upright"
    payload = (
        f"Heading {heading.value:g} pt bold  ·  Body {body.value:g} pt  ·  {style}\n\n"
        + letter.content
    )
    return Consequence("Send", selected[0].name, payload, f.state)


def expectation(f, p, c):
    if effect(f, p, c):
        return lambda current: bool(
            current.find("Saved locally", Role.BUTTON) and not current.find("Send")
        )
    if p.op == Op.CLICK and c and c.name == "Emphasis" and c.checked is not None:
        return lambda current: bool(
            (new := current.find("Emphasis", Role.BUTTON))
            and new.checked is (not c.checked)
            and current.digest != f.digest
        )
    return None


@asynccontextmanager
async def draft(seed=282, *, change_ms=None, revert=False):
    with tempfile.TemporaryDirectory(prefix="postscript-") as folder:
        doc, audit = Path(folder) / "draft.json", Path(folder) / "inputs.jsonl"
        async with process(
            sys.executable,
            "-m",
            "lab.draft",
            str(doc),
            str(audit),
            "--seed",
            str(seed),
            *(["--change-ms", str(change_ms)] if change_ms else []),
            *(["--revert"] if revert else []),
        ) as surface:
            yield Trial(doc, audit, surface, seed)


if __name__ == "__main__":
    # Child for the SDK example. Only an explicit private fixture can use this
    # host. The ordinary CLI has no flag for enabling consequential actions.
    require_isolated()
    matches = [w for w in windows() if allowed(w) and w.window == sys.argv[1]]
    if len(matches) != 1:
        raise SystemExit("Select exactly one local practice draft")
    surface = matches[0]

    def factory(send):
        return Service(
            send,
            Profile(),
            desktop=desktop(surface),
            grants=(grant(surface),),
            consequence=effect,
            expectation=expectation,
        )

    asyncio.run(serve(factory))
