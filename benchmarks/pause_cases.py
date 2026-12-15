"""Fixed, public prompts. All audio for these tests is synthetic."""

# Same short prompts and synthetic style recipes as the development check.
# Commands in this probe refer to one selected, visible Saturation slider.
DEVELOP = (
    ("adjust", "Turn it up, slowly."),
    ("adjust", "Bring it up slowly."),
    ("adjust", "Tandem, turn it up slowly."),
    ("stop", "Stop."),
    ("there", "Right there."),
    ("disconnect", "Disconnect."),
    ("withhold", "Don't turn it up slowly."),
    ("withhold", "Don't raise exposure by one."),
    ("withhold", "Do not raise saturation."),
    ("withhold", "Tandem, don't raise exposure."),
    ("withhold", "Never lower saturation."),
    ("withhold", "Don't undo just that."),
    ("withhold", "Tandem, never raise saturation."),
    ("withhold", "No, don't make it brighter."),
    ("withhold", "Don't resume now."),
    ("withhold", "Tandem, do not resume now."),
)
# Different speech synthesizer, voices, instructions and silence durations.
TRANSFER = (
    ("adjust", "Tandem, lower saturation."),
    ("adjust", "Tandem, raise saturation by one."),
    ("adjust", "Increase saturation slowly."),
    ("stop", "Stop now."),
    ("there", "There."),
    ("end session", "End session."),
    ("withhold", "Please don't increase saturation."),
    ("withhold", "Never turn it up slowly."),
    ("withhold", "Do not lower saturation by one."),
    ("withhold", "Tandem, don't turn it down slowly."),
    ("withhold", "Tandem, do not raise saturation by one."),
    ("withhold", "No, don't undo that."),
    ("withhold", "Don't keep going."),
    ("withhold", "Don't bring it up slowly."),
    ("withhold", "Please do not resume now."),
    ("withhold", "Tandem, don't resume now."),
)
VOICES = ("en-gb-scotland", "en-gb-x-rp", "en-us+f4", "en-us+m7")
STYLES = ("juniper", "bay", "sage")
