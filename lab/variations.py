"""New surface words, withheld synonyms and signed values for the Cove task.

These are synthetic participant utterances. Only the editor sees the names
before launch. A real planner has to learn them from the current window.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

COLOR = ("Chroma", "Color strength", "Vividness", "Vibrance", "Color intensity", "Saturation")
LIGHT = ("Exposure", "Brightness", "Lightness", "Exposure offset", "Illumination")
TONE = ("Temperature", "Warmth", "Color temperature", "White balance")


@dataclass(frozen=True)
class Variation:
    labels: tuple[str, str, str]
    direction: int
    exposure: int
    indirect: bool
    words: dict[str, str]


def variation(seed: int) -> Variation:
    rng = random.Random(seed * 11939 + 17)
    names = (rng.choice(COLOR), rng.choice(LIGHT), rng.choice(TONE))
    color, light, _ = names
    up = seed % 2 == 1
    indirect = seed % 4 >= 2
    delta = (-2, 2, -1, 1, -3, 3)[(seed // 2) % 6]
    show = rng.choice(
        (
            "How do I make the colors more vivid?",
            "Where do I change how intense the colors are?",
            "Show me what affects how colorful the photo is.",
            "Which one controls color saturation?",
        )
        if indirect
        else (
            f"Where is the {color} control?",
            f"Can you highlight {color}?",
            f"Show me {color}.",
        )
    )
    words = {
        "show": show,
        "move": rng.choice(
            (
                "Slowly turn it up.",
                "Keep raising it.",
                "Could you move it higher slowly?",
                f"Increase {color} little by little.",
            )
            if up
            else (
                "Bring it down gradually.",
                "Keep lowering it.",
                "Could you turn it down slowly?",
                f"Decrease {color} little by little.",
            )
        ),
        "more": rng.choice(("More.", "A little more.", "Keep it going.")),
        "stop": rng.choice(("That will do.", "Keep it there.", "Right there.", "Perfect.")),
        "expose": f"Please {'raise' if delta > 0 else 'lower'} {light} by {abs(delta)}.",
        "undo": rng.choice(("Undo the previous change.", f"Restore {light}.", "Undo that.")),
        "handoff": rng.choice(("My turn.", "Hand it back.", "I will do the next step.")),
    }
    return Variation(names, 1 if up else -1, delta, indirect, words)
