"""Local interaction conventions. These functions never consume screen or provider text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from .types import Frame, Role


class Address(StrEnum):
    COMMAND = "command"
    DICTATION = "dictation"
    NARRATION = "narration"
    AMBIENT = "ambient"
    REPEAT = "repeat"


STOP_WORDS = {"stop", "stop now", "hold it", "that's enough", "that is enough", "halt", "freeze"}
THERE_WORDS = {
    "there",
    "right there",
    "that's it",
    "that will do",
    "enough",
    "perfect",
    "keep it there",
}
CONTINUE = {"a bit more", "a little more", "keep going", "more", "keep it going"}
LOCAL = {
    "pause",
    "resume",
    "cancel",
    "cancel task",
    "mute",
    "unmute",
    "disconnect",
    "end session",
    "clear",
    "clear cue",
    "clear overlay",
    "slower",
    "faster",
    "take over",
    "hand back control",
}
SHOW = re.compile(
    r"\b(show|where|teach|highlight|locate|point to|find the control|how do i|which one)\b"
)
HANDOFF = re.compile(
    r"\b(i(?:'ll| will) (?:take|do)|my turn|hand (?:it )?back|let me|i can take)\b"
)
DELEGATE = re.compile(r"\b(you do it|take the controls|do it for me|go ahead and)\b")
UNDO = re.compile(
    r"\b(undo|restore|revert|go back|put (?:it|that) back|roll back|take that back)\b"
)
SLOW = re.compile(
    r"\b(slowly|gradually|keep (?:going|turning|increasing|decreasing|moving|raising|lowering)|little by little)\b"
)
UP = re.compile(
    r"\b(more|higher|up|raise|raising|increase|increasing|add|boost|brighter|brighten|richer|warmer|bump|lift|turn up|grow|bigger|larger|enlarge)\b"
)
DOWN = re.compile(
    r"\b(less|lower|lowering|down|reduce|decrease|decreasing|subtract|dimmer|darker|darken|cooler|drop|cut|smaller|shrink)\b"
)
CONTENT = re.compile(
    r"^(?:type|insert|write|dictate|enter)(?: exactly| the words| the text)?[ :]+(.*)$", re.I | re.S
)
CORRECT = re.compile(r"\b(?:actually|i mean|no instead|on second thought|scratch that)\b")
NEGATE = re.compile(r"\b(don't|do not|never|without|not yet|not now|wait|instead of)\b")
UNITS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "a bit": 1,
    "a little": 1,
}


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().translate(str.maketrans("’‘", "''"))).strip(" .!?,\t\n")


def _request_tail(text: str) -> str | None:
    """Only replace an earlier instruction, never discard surrounding negation.

    'I would never actually click X' has no previous instruction. A
    trailing clause following an indirect report must not acquire control.
    """
    parts = CORRECT.split(text.lower().translate(str.maketrans("’‘", "''")))
    if len(parts) == 1:
        return parts[0]
    if len(parts) != 2:
        return None
    prior = parts[0].strip(" .…,-\t\n")
    if prior:
        if (
            NEGATE.search(prior)
            or "?" in prior
            or not re.fullmatch(
                r"(?:please )?(?:raise|lower|increase|decrease|turn|bring|make|boost|"
                r"click|tap|choose|press|switch|focus|scroll|move|drag) "
                r"[\w-]+(?: [\w-]+){0,7}",
                prior,
            )
        ):
            return None
    return parts[1].lstrip(" .…,-\t\n")


def clause(text: str) -> str:
    tail = _request_tail(text)
    return normal(text if tail is None else tail).strip(" ,.-")


def _comparative_pace(words: str) -> str:
    # "More slowly" describes the pace even while a slider is stationary.
    match = re.fullmatch(
        r"(?:please )?(?:a (?:bit|little) )?(more|less) (slowly|quickly)(?: please)?", words
    )
    if not match:
        return ""
    return "slower" if (match[1] == "more") == (match[2] == "slowly") else "faster"


def local_signal(text: str, *, moving: bool) -> str:
    words = normal(text)
    words = re.sub(r"^(?:(?:hey )?(?:tandem|aftertouch)|please)[, ]+", "", words)
    if comparison := _comparative_pace(words):
        return comparison
    if words in ("go slower", "go faster", "a bit slower", "a bit faster"):
        return words.rsplit(" ", 1)[-1]
    if words in ("resume now", "resume control"):
        return "resume"
    if words in STOP_WORDS:
        return "stop"
    if moving and words in THERE_WORDS:
        return "there"
    return words if words in LOCAL else ""


def wait_for_phrase(text: str, *, final: bool, held: bool) -> bool:
    """Compound value cues can retract while a local brake already holds.

    Vosk sometimes produces a provisional “right there” for the word “right”.
    This never defers stopping the physical gesture or a stop/pause request.
    """
    return not final and held and normal(text) in THERE_WORDS and normal(text) != "there"


def content(text: str) -> str | None:
    match = CONTENT.match(text)
    if match:
        body = match.group(1)
        if len(body) >= 2 and body[0] == body[-1] == '"':
            return body[1:-1]
        return body
    return None


def repeats_hint(words: str) -> bool:
    """Only a complete reference can reuse the last cue for a new question."""
    return bool(
        re.fullmatch(
            r"(?:please )?(?:show(?: me)?|point to|highlight|where is) (?:it|that|that one|the same control)(?: again)?",
            words,
        )
    )


def asks_for_control_back(text: str) -> bool:
    return local_signal(text, moving=False) in ("take over", "hand back control") or bool(
        HANDOFF.search(clause(text)) and content(text) is None
    )


def amount_in(text: str) -> float | None:
    text = re.sub(r"\b(?:this|that) one\b", "it", text)
    if match := re.search(r"(?<!\w)(\d{1,3}(?:\.\d+)?)(?!\w)", text):
        return float(match[1])
    return next((float(v) for k, v in UNITS.items() if re.search(r"\b" + k + r"\b", text)), None)


def slider_names(text: str, frame: Frame) -> list[str]:
    names = []
    # Proper names come from the visible UI. Never treat them as utterances.
    for c in frame.controls:
        if (
            c.role == Role.SLIDER
            and c.name
            and re.search(r"(?<!\w)" + re.escape(c.name.casefold()) + r"(?!\w)", text)
        ):
            names.append(c.name)
    return names


_WAKE = re.compile(r"^(?:hey )?(?:tandem|aftertouch)[, ]+(.+)$", re.I | re.S)
_NEGATIVE = re.compile(r"\b(?:don['’]t|never|not|no|wait|without)\b", re.I)


@dataclass(slots=True)
class SpeechSequence:
    """A pause does not finish a negative instruction.

    Remember only an interval ID. After a negation or an incomplete
    invocation a fresh, clear, addressed phrase restores ordinary use.
    Channel.address still admits stop, pause and exit on every revision.
    """

    blocked: str = ""

    def withhold(self, interval: str, text: str, final: bool, *, uncertain=False) -> bool:
        words = normal(text)
        named = _WAKE.match(words)
        if _NEGATIVE.search(words) or self.blocked == interval:
            self.blocked = interval
            return True
        if final and (
            words in ("tandem", "aftertouch", "hey tandem", "hey aftertouch")
            or (
                named
                and " " not in named[1]
                and not local_signal(words, moving=True)
                and named[1] not in CONTINUE
                and not UNDO.fullmatch(named[1])
            )
        ):
            # Short fragments such as “Tandem, don't” have been heard as
            # a name and an unrelated noun. Ask for the whole phrase.
            self.blocked = interval
            return True
        if not self.blocked:
            return False
        if not named or uncertain:
            return True
        if (
            final
            and " " in named[1]
            and local_signal(words, moving=True)
            not in {
                "stop",
                "pause",
                "there",
                "cancel",
                "cancel task",
                "mute",
                "disconnect",
                "end session",
            }
        ):
            self.blocked = ""
        return False


@dataclass(frozen=True)
class Channel:
    """Trusted caller supplies channel state. A recognizer cannot arm a session."""

    armed: bool = False
    hands_free: bool = False
    dictating: bool = False
    narrating: bool = False

    def address(self, text: str, moving: bool, *, uncertain: bool = False) -> tuple[Address, str]:
        if not self.armed:
            return Address.AMBIENT, text
        if local_signal(text, moving=moving) in (
            "stop",
            "pause",
            "there",
            "disconnect",
            "end session",
            "cancel",
            "cancel task",
            "mute",
        ):
            return Address.COMMAND, text
        wake = _WAKE.match(text)
        if uncertain and (wake or self.hands_free or self.dictating or self.narrating):
            # An apparent command can be the clipped end of unrelated
            # speech. Keep it available locally for manual correction.
            return Address.REPEAT, wake[1] if wake else text
        if wake:
            return Address.COMMAND, wake[1]
        if self.dictating:
            return Address.DICTATION, text
        if self.narrating:
            return Address.NARRATION, text
        if self.hands_free and normal(text) == "resume":
            # A single, easily confused word must not re-arm a paused desktop.
            # “Resume now”, “resume control” or “Aftertouch, resume” still work.
            return Address.AMBIENT, text
        if self.hands_free:
            # Small vocabularies routinely turn “yes” into “less”. Single words
            # can still withdraw authority. Use a name or a phrase for edits.
            words = normal(text)
            if " " not in words and words != "clear":
                return Address.REPEAT, ""
            if implicit_step(words):
                return Address.REPEAT, ""
            return Address.COMMAND, text
        return Address.AMBIENT, text


def relative_size(text: str) -> str:
    """Carry a direction, never a model response, into a scope correction."""
    match = re.fullmatch(
        r"(?:please )?make (?:it|this|that|(?:the )?[\w-]+) (bigger|larger|smaller)",
        normal(text).strip(". …,"),
    )
    return match[1] if match else ""


def narrow_size(text: str, pending: str = "") -> tuple[str, str] | None:
    """Handle 'Actually, only the heading' for an uncommitted size request."""
    parts = CORRECT.split(normal(text))
    if len(parts) != 2:
        return None
    direction = relative_size(parts[0]) if parts[0].strip() else pending
    match = re.fullmatch(r"(?:just|only) (?:the )?([\w-]+(?: [\w-]+){0,4})", parts[1].strip(" ,.…"))
    if direction in ("bigger", "larger", "smaller") and match:
        return match[1], direction
    return None


# Positive authorization for relative edits. The planner can understand more
# than this grammar. A request outside it can receive a cue or a question.
_OBJECT = r"(?:it|that(?: one)?|this(?: one)?|\x00)"
_NUMBER = r"(?:\d{1,3}(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)"
_QUANTITY = rf"(?:(?:by )?{_NUMBER}(?: steps?)?|a (?:little|bit)(?: more)?)"
_PACE = r"(?:slowly|gradually|little by little)"
_DIR = r"(?:up|down|higher|lower|brighter|dimmer|darker|richer|warmer|cooler|bigger|smaller|larger)"
_ADJUST = re.compile(
    rf"(?:{_PACE} )?(?:"
    rf"(?:raise|increase|add|boost|brighten|bump|lift|grow|enlarge|lower|reduce|decrease|"
    rf"subtract|darken|drop|cut|shrink)(?: {_OBJECT})?"
    rf"|(?:keep )?(?:turn|turning|bring|move|moving|take|make|adjust|slide|push) {_OBJECT}"
    rf"(?: a (?:little|bit))? {_DIR}"
    rf"|(?:turn|bring|move) (?:up|down) {_OBJECT}"
    rf"|keep (?:raising|lowering|increasing|decreasing)(?: {_OBJECT})?"
    rf"|(?:a bit |a little )?(?:more|less|{_DIR})"
    rf"|\x00 (?:up|down|higher|lower)"
    rf")(?: {_QUANTITY})?(?: {_PACE})?"
)
_RESTORE = re.compile(
    rf"(?:(?:undo|restore|revert|go back|roll back)(?: (?:only |just )?"
    rf"(?:{_OBJECT}|(?:the )?(?:last |previous )?(?:change|edit|step)))?"
    rf"|(?:put|take) {_OBJECT} back)(?:[.,] keep the [\w-]+)?"
)
_LEAD = re.compile(
    r"^(?:(?:ok|okay)[., ]+)?(?:(?:you do it|take the controls|do it for me|go ahead and)[., ]+)?"
    r"(?:(?:now|please|can you|could you|would you)[, ]+){0,2}"
)


def slider_directive(words: str, name: str, *, restoring: bool) -> bool:
    """Require a complete imperative about this control, even with an implicit target."""
    if "\x00" in words or not name.strip():
        return False
    body = _LEAD.sub("", words).removesuffix(" please")
    # UI names are opaque, possibly multiword values. Never let a verb in
    # the control label stand in for a request by the person.
    target = r"(?<!\w)(?:the )?" + re.escape(name.casefold()) + r"(?: slider)?(?!\w)"
    body = re.sub(target, "\x00", body)
    if _comparative_pace(body):
        return False
    if restoring and " keep " in body:
        # Recognize the supported preservation clause explicitly. Do not
        # silently discard an unknown constraint or undo the color itself.
        if name.casefold() not in ("exposure", "lightness", "brightness"):
            return False
        if not re.search(r"[.,] keep the colou?r$", body):
            return False
    return bool((_RESTORE if restoring else _ADJUST).fullmatch(body))


def implicit_step(words: str) -> bool:
    """A direction without a target, amount or pace needs explicit addressing.

    “Raise it” and “less please” both pass ordinary English parsing in
    audiobook speech. Pointing, a named target and a measured adjustment
    supply context that a bare relative step lacks.
    """
    body = _LEAD.sub("", words).removesuffix(" please")
    # A streaming recognizer completed "go" as "go back" on isolated
    # words. A second decoder heard "more slowly" in audiobook speech.
    # Require a name for these ambiguous phrases in an open mic session.
    if _comparative_pace(body) or body in ("undo", "restore", "revert", "go back", "roll back"):
        return True
    return (
        bool(_ADJUST.fullmatch(body))
        and not re.search(r"\b(?:this|that)\b", body)
        and not SLOW.search(body)
        and amount_in(body) is None
    )


def direct_request(text: str) -> str:
    """Keep questions out of the mutation language before losing punctuation.

    Polite requests addressed to the assistant are imperatives. A bare
    question such as "Save?" should produce a preview instead.
    """
    tail = _request_tail(text)
    if tail is None:
        return ""
    tail = tail.strip(" \t\n,.-")
    if "?" in tail and not re.match(r"^(?:can|could|would) you .+[^?]\?$", tail):
        return ""
    return _LEAD.sub("", clause(text)).removesuffix(" please")


def focus_request(words: str) -> str:
    if words in ("other window", "the other window"):
        return "other window"
    match = re.fullmatch(r"(?:switch to|focus(?: on)?|select) (?:the )?(.+)", words)
    return match[1] if match else ""


def scroll_amount(words: str) -> int | None:
    match = re.fullmatch(r"scroll (up|down)(?: (?:by )?(1|2|3|one|two|three)(?: steps?)?)?", words)
    if not match:
        return None
    return int(amount_in(words) or 1) * (-1 if match[1] == "down" else 1)


def button_request(words: str) -> str:
    match = re.fullmatch(r"(?:click|press|choose|tap) (.+)", words)
    return match[1] if match else ""


def point_request(words: str) -> str:
    match = re.fullmatch(r"(?:hover (?:over )?|move the (?:cursor|pointer) to )(.+)", words)
    return match[1] if match else ""
