"""Plain-English descriptions for common tools. Used only for teaching.

The word list describes *conventional* effects of labels. It has no app
identifiers, coordinates, command strings, permissions or action bindings.
A tool may behave differently in a particular app. Unknown names remain
available to a planner. Ambiguity is useful information, never a tiebreaker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .types import Control, Role


@dataclass(frozen=True, slots=True)
class Meaning:
    explanation: str
    hints: re.Pattern


def _index(*entries: tuple[str, str, str]) -> dict[str, Meaning]:
    meanings = {}
    for labels, effect, hints in entries:
        concept = Meaning(effect, re.compile(r"\b(?:" + hints + r")\b"))
        for name in labels.split("|"):
            if name in meanings:
                raise ValueError(f"Duplicate meaning for {name}")
            meanings[name] = concept
    return meanings


# Exact, case-insensitive labels. Hints match effects people ask for,
# never a partial control name or words found elsewhere in the window.
TOOLS = _index(
    # Folders
    (
        "open parent|parent folder|up one level",
        "see the folder containing this one",
        r"(?:parent|enclosing|containing) (?:folder|directory)|(?:up|higher) (?:one|a) level",
    ),
    (
        "search for files|find files",
        "look for a file or folder by name",
        r"(?:look|search) for (?:my |a |the )?(?:file|folder)s?|find (?:my |the )?(?:file|folder)s?",
    ),
    # Pictures
    (
        "crop|crop image|crop tool",
        "keep part of a picture and trim its edges",
        r"cropp?ing|trim (?:off |the )?(?:edges|sides|photo|border)|cut (?:out|off) .{0,12}(?:edge|border)s?",
    ),
    (
        "rotate left|rotate counterclockwise|rotate anti-clockwise",
        "turn the picture a quarter turn to the left",
        r"counter[ -]?clockwise|anti[ -]?clockwise|(?:rotate|turn) (?:\w+ ){0,3}left",
    ),
    (
        "rotate right|rotate clockwise",
        "turn the picture a quarter turn to the right",
        r"(?<!counter )(?<!counter-)(?<!anti )(?<!anti-)clockwise|(?:rotate|turn) (?:\w+ ){0,3}right",
    ),
    (
        "flip horizontally|flip horizontal|mirror horizontally",
        "mirror the picture left to right",
        r"(?:flip|mirror|reflect).{0,36}(?:horizontal\w*|(?:left|right) to (?:right|left))",
    ),
    (
        "flip vertically|flip vertical|mirror vertically",
        "mirror the picture top to bottom",
        r"(?:flip|mirror|reflect).{0,36}(?:vertical\w*|(?:top|bottom) to (?:bottom|top))",
    ),
    (
        "straighten|straighten image",
        "level a tilted horizon or a crooked scan",
        r"level (?:a |the )?(?:photo|image|horizon)|(?:tilted|crooked|uneven|sloping) (?:horizon|scan|photo|image)",
    ),
    (
        "resize|resize image|scale image",
        "change a picture’s dimensions in pixels",
        r"(?:change|reduce|set).{0,24}(?:image size|pixel size|dimensions)|resize",
    ),
    (
        "grayscale|greyscale|black and white",
        "turn colors into shades of gray",
        r"gr[ae]yscale|shades of gr[ae]y|black (?:and|&) white",
    ),
    (
        "red eye|red eye removal",
        "correct red pupils in flash photos",
        r"red[ -]?(?:eye|pupil)s?",
    ),
    (
        "sharpen|sharpen image",
        "make edges stand out more",
        r"sharpen|crisper|(?:clearer|sharper) edges",
    ),
    # Writing
    (
        "bold",
        "make letters heavier",
        r"(?:thicker|heavier|darker) (?:text|letters|type|font)|(?:text|letters|type|font) (?:thicker|heavier)",
    ),
    (
        "italic|italics",
        "slant the letters",
        r"italicize|italicise|italics?|slant(?:ed)? (?:the )?(?:type|font|letters|text|words?)",
    ),
    (
        "underline",
        "put a line below the selected words",
        r"underlin\w+|line (?:under|beneath|below)",
    ),
    (
        "strikethrough|strike through|strikeout",
        "cross out words with a line through the middle",
        r"(?:strike|cross) (?:\w+ ){0,3}out|line (?:straight )?(?:through|across)|strike[ -]?through",
    ),
    (
        "align center|center align|center text|centre text|align centre|centered",
        "center text between the margins",
        r"cent(?:er|re) (?:\w+ ){0,3}(?:text|title|paragraph|heading|caption|line)",
    ),
    (
        "align left|left align|left aligned",
        "line text up with the left margin",
        r"left[ -]align\w*|left margin",
    ),
    (
        "align right|right align|right aligned",
        "line text up with the right margin",
        r"right[ -]align\w*|right margin",
    ),
    (
        "justify|justified",
        "line up both edges of a paragraph",
        r"justif(?:y|ied)|(?:both|even) (?:edges|margins)",
    ),
    (
        "line spacing|line height",
        "change the vertical gap between lines of text",
        r"(?:room|gap|distance|spac(?:e|ing)) between (?:the )?(?:text )?(?:lines|rows of text)|(?:single|double)[ -]spac\w*",
    ),
    (
        "bullets|bulleted list|bullet list|unordered list",
        "put a dot before each item in a list",
        r"bullet(?:ed|s)?|dots? (?:before|at|in front|next to)|(?:list|items?) (?:with|using) dots",
    ),
    (
        "numbering|numbered list|ordered list",
        "put consecutive numbers before list items",
        r"number(?:ed)? (?:the |my |a )?(?:items|steps|list|paragraphs)|numbers? (?:before|at|in front)",
    ),
    (
        "indent|increase indent|increase indentation",
        "move a paragraph away from the starting margin",
        r"indent(?:ation)?|move .{0,18}(?:paragraph|text) inwards?",
    ),
    (
        "superscript",
        "set small letters or numbers above the line",
        r"(?:raised|high) (?:letters?|numbers?)|exponent|squared symbol",
    ),
    (
        "subscript",
        "set small letters or numbers below the line",
        r"(?:lowered|small) (?:letters?|numbers?) below",
    ),
    (
        "word count|count words|word statistics",
        "count words in a document or selection",
        r"how many words|number of words|count (?:the |my )?words",
    ),
    (
        "spell check|spellcheck|check spelling|spelling|spelling and grammar",
        "look for spelling mistakes",
        r"misspel\w+|spell(?:ing|check)|typos?",
    ),
    (
        "find|find in document|find text",
        "locate words in the current document",
        r"(?:look|search) for (?:a |the )?(?:word|phrase|text)|locate (?:a |the )?(?:word|phrase)",
    ),
    (
        "replace|find and replace|find & replace",
        "swap matching text for something else",
        r"substitute|replace|(?:swap|change|rename) (?:all|every|each) (?:\w+ ){0,2}(?:instances?|occurrences?|matches|copies)",
    ),
    (
        "comments|show comments",
        "see notes attached to the document",
        r"(?:see|review|read|show) (?:the |all )?comments?",
    ),
    (
        "page break|insert page break",
        "start the following text on a new page",
        r"start (?:\w+ ){0,3}(?:new|fresh) page|break (?:the )?page",
    ),
    (
        "link|insert link|hyperlink",
        "connect selected words to a web address",
        r"hyperlink|link (?:the |this )?(?:text|word|address)|make .{0,16}clickable",
    ),
    # Tables
    (
        "sort ascending|sort a to z|sort smallest to largest",
        "put the smallest number, earliest date or A first",
        r"ascend\w*|a to z|(?:smallest|lowest|earliest|oldest) (?:\w+ )?first|low to high|small to large",
    ),
    (
        "sort descending|sort z to a|sort largest to smallest",
        "put the largest number, latest date or Z first",
        r"descend\w*|z to a|(?:largest|biggest|highest|latest|newest|most recent) (?:\w+ )?first|high to low|large to small",
    ),
    (
        "freeze row|freeze top row|freeze rows",
        "keep a heading row visible while scrolling",
        r"(?:freeze|pin|lock) (?:\w+ ){0,2}rows?|(?:top|first|header|heading) row (?:visible|fixed|at the top)",
    ),
    (
        "freeze column|freeze first column",
        "keep a column visible while scrolling sideways",
        r"(?:freeze|pin|lock) (?:\w+ ){0,2}columns?|(?:left|first) column (?:visible|fixed)",
    ),
    (
        "filter|autofilter|filter rows",
        "show only rows that meet a condition",
        r"filter\w*|(?:only|matching|match).{0,30}\brows?\b.{0,30}(?:match\w*|meet|contain\w*|with)|matching rows",
    ),
    (
        "wrap text|word wrap|wrap",
        "put long text on several lines so it fits the available width",
        r"wrap(?:ping)?|(?:multiple|several|more|two) lines (?:in|per|within) (?:a |each |the )?cell|fit .{0,18}text .{0,16}cell",
    ),
    (
        "merge cells|merge and center",
        "combine selected cells into one",
        r"(?:join|combine|merge) (?:\w+ ){0,3}cells?",
    ),
    (
        "sum|autosum|auto sum",
        "add numbers together to find the total",
        r"add up|sum|total (?:\w+ ){0,2}(?:numbers|column|row|cells)",
    ),
    (
        "average|mean",
        "divide the sum of the values by their count",
        r"average|arithmetic mean",
    ),
    # Sound and moving images
    (
        "mute|mute audio|silence",
        "switch off the sound",
        r"silent|silence|no sound|(?:sound|audio|volume) off|turn off (?:the )?(?:sound|audio)",
    ),
    (
        "split|split clip|split at playhead",
        "cut a clip into two pieces at the current time",
        r"(?:divide|cut|split) (?:\w+ ){0,3}(?:into two|in half|at the playhead)|split (?:a |this |the )?(?:video|clip)",
    ),
    (
        "fade in|audio fade in",
        "bring the sound or picture in gradually",
        r"(?:gradually|slowly).{0,20}(?:appear|louder|come in)|fade[ -]?in",
    ),
    (
        "fade out|audio fade out",
        "let the sound or picture disappear gradually",
        r"(?:gradually|slowly).{0,20}(?:disappear|vanish|quieter|die away)|fade (?:away|out)",
    ),
    (
        "loop|repeat|loop playback",
        "play a section repeatedly",
        r"repeatedly|over and over|on repeat|on a loop|keep (?:re)?playing",
    ),
    (
        "captions|closed captions|subtitles",
        "show spoken dialogue as timed text",
        r"subtitles?|captions?|(?:spoken words|dialogue|speech) (?:on|as|into) (?:the )?(?:text|screen|words)",
    ),
    (
        "full screen|fullscreen",
        "fill the screen and hide other windows",
        r"full[ -]?screen|fill (?:the )?screen",
    ),
    (
        "play|start playback",
        "start playback",
        r"start (?:the )?(?:music|video|movie|playback)|listen to (?:the )?(?:track|recording)",
    ),
    (
        "pause|pause playback",
        "pause playback and keep your place",
        r"pause (?:the )?(?:movie|video|music|track|playback)",
    ),
    # Views
    (
        "fit page|fit to page|zoom to page|whole page",
        "fit one entire page in the window",
        r"(?:whole|entire|full) (?:page|sheet)|fit (?:\w+ ){0,2}page (?:on|in|to)",
    ),
    (
        "fit width|fit to width|page width",
        "make the page as wide as the window",
        r"fill (?:the )?width|as wide as|fit (?:\w+ ){0,2}width",
    ),
    (
        "actual size|original size|100%|zoom 100%",
        "return the view to 100 percent",
        r"real size|original scale|actual size|full scale|(?:100|one hundred) percent",
    ),
    (
        "two pages|two page view|facing pages",
        "show two pages side by side",
        r"pages side by side|double page|two[ -]page(?:s)?",
    ),
    (
        "thumbnails|page thumbnails|thumbnail view",
        "show miniature previews of the pages",
        r"thumbnails?|miniature (?:pictures?|previews?|pages?)|(?:small|tiny) (?:pictures?|previews?) (?:of|for) .{0,16}pages?|pages? as (?:\w+ ){0,2}(?:small|tiny) (?:picture|preview)s?",
    ),
    (
        "outline|document outline|table of contents",
        "navigate between headings or chapters",
        r"list of (?:headings|chapters|sections)|jump (?:between|to) (?:headings|chapters)|table of contents",
    ),
    (
        "zoom in",
        "get a closer view",
        r"closer (?:look|view)|magnify|enlarge the view",
    ),
    (
        "zoom out",
        "see more of the document at once",
        r"see more (?:of )?.{0,24}at once|wider view",
    ),
)


MENUS = _index(
    (
        "search",
        "find words or jump to a line",
        r"(?:look|search) for (?:a |the )?(?:word|phrase|text)|find (?:text|a word)|(?:go|jump) to (?:a |the )?line",
    ),
    (
        "edit",
        "work with a selection or the clipboard",
        r"(?:select all|select everything|copy|cut|paste|clipboard)",
    ),
    (
        "view",
        "change which panels and tools you see",
        r"(?:show|hide|toggle) (?:my |a |the )?(?:status bar|sidebar|toolbar|menu bar|line numbers)",
    ),
    (
        "file",
        "open, save or print documents",
        r"print (?:it|this|the document)|open (?:a |the )?(?:file|document)|new document",
    ),
)


def normalize(name: str) -> str:
    return name.removesuffix("...").removesuffix("…").casefold()


def meaning(control: Control) -> Meaning | None:
    name = normalize(control.name)
    if control.role == Role.MENU:
        return MENUS.get(name)
    if control.role == Role.BUTTON and control.checked is None:
        return TOOLS.get(name)
    return None


def effects(controls: tuple[Control, ...], words: str) -> list[Control]:
    """Return every matching conventional tool. Never break a tie by position."""
    return [
        c
        for c in controls
        if c.enabled and (description := meaning(c)) and description.hints.search(words)
    ]


# A verb and a generic object do not determine an outcome. In particular,
# choosing one of a pair of opposing controls by alphabetical order is not
# evidence of which way the user wants to go.
UNSPECIFIED = re.compile(
    r"(?:edit|change|alter|check|fix|improve|adjust|modify|turn|move|mark|format|enhance)"
    r"(?: (?:a|an|the|this|that|it|my|these|some|those|our|current))*"
    r"(?: (?:sound|audio|picture|image|video|clip|photo|file|document|view|page|screen|"
    r"word|paragraph|title|item|text|heading|numbers?|settings|color|list|layout))?"
)
OPPOSITES = re.compile(
    r"(?:sort|arrange|reorder|rotate|move|flip|shift|align)(?: (?:the|a|these|those|"
    r"current|my|this|that|it|text|list|image|picture|photo|selection|numbers?|values?|"
    r"cells?|rows?|columns?|files?|items?|entries|dates?))*"
)


def vague(words: str) -> bool:
    return bool(UNSPECIFIED.fullmatch(words) or OPPOSITES.fullmatch(words))
