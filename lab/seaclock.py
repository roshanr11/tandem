"""Generate an original, editable SVG print for an unmodified vector editor."""

from __future__ import annotations

import random

# These are RGB values, not assumptions about an editor's rounded HSL readout.
SUNS = ("#ea714f", "#db8c44", "#e96a61", "#d75550", "#d96b80", "#df9167", "#e1854a", "#d87d56")


def pigment(seed: int) -> str:
    cycle, index = divmod(seed, len(SUNS))
    base = bytes.fromhex(SUNS[index][1:])
    r = random.Random(cycle * 111 + index)
    return "#" + bytes(n + r.randrange(-7, 8) for n in base).hex()


def print_svg(seed: int) -> str:
    """The page is prepared before authorization. No agent receives its XML."""
    rand = random.Random(seed)
    objects = []

    def path(id_, color, outline):
        objects.append(f'<path id="{id_}" style="fill:#{color}" d="{outline}"/>')

    def disc(id_, color, x, y, r):
        objects.append(f'<circle id="{id_}" style="fill:{color}" cx="{x}" cy="{y}" r="{r}"/>')

    path("sky", "f7d8ac", "M0 0H1000V700H0Z")
    path("high", "9bb2c2", "M0 0H1000V95H885L902 111H636L652 96H137L89 111H0Z")
    path(
        "cloudbank",
        "d9b0a3",
        "M0 110H392L357 119H163L151 133H0Z M701 126H1000V152H905L880 143H700L680 136H570L602 132H723Z",
    )
    path(
        "plume",
        "fff0c6",
        "M0 130H192L180 146H302L275 154H0Z M710 174H784L800 163H1000V196H816L781 185H598Z",
    )
    path(
        "low-clouds",
        "f3bc94",
        "M0 182H147L157 197H214L232 207H0Z M726 230H1000V273H915L830 258H626L659 250H787Z",
    )
    disc("sun", pigment(seed), 415, 280, 174)
    path(
        "bank",
        "ffe4b7",
        "M0 276H192L211 282H288L304 288H0Z M584 217H626L648 205H700L730 211H867L872 217H692L677 222H567Z",
    )
    path(
        "bluehills",
        "b093a1",
        "M0 310L114 248L203 310L239 299L317 349L381 340L400 356L477 355L621 302L673 306L790 245L908 292L1000 268V400H0Z",
    )
    path(
        "ridge",
        "627699",
        "M0 312L83 287L113 304L171 298L242 317L310 357L402 369L476 360L523 342L560 352L609 339L625 324L712 311L818 291L1000 312V416H0Z",
    )
    path(
        "inlet",
        "3b5a79",
        "M0 321L89 316L145 327L212 344L238 365L331 371L401 383H0Z M1000 321L886 274L823 304L712 317L668 346L595 363L557 377L485 381H1000Z",
    )
    path("water", "447f91", "M0 383H1000V700H0Z")
    path(
        "shallows",
        "7fb1ae",
        "M0 383H1000V415H752L732 427H555L778 440H1000V464H727L417 450L310 457H132L228 442L362 441L489 422H0Z",
    )
    path(
        "lastlight",
        "f8c285",
        "M168 383H698L533 388H295Z M229 397L601 396L556 402H302Z M292 418H545L519 423L312 422Z M330 450H514L465 458H358Z",
    )
    warm = []
    cool = []
    for i in range(57):
        y = rand.randrange(385, 604)
        a = round(135 - (y - 385) * 0.46)
        x = rand.randrange(411 - a, 420 + a)
        w = rand.randrange(12, 95)
        warm.append(f"M{x - w // 2} {y}h{w}l-8 {i % 4 + 1}Z")
    for i in range(90):
        x = rand.randrange(0, 900)
        y = rand.randrange(386, 666)
        if abs(x - 392) > 90:
            cool.append(f"M{x} {y}h{rand.randrange(10, 100)}l-6 {i % 4 + 1}Z")
    path("ripple", "9ec4b4", " ".join(cool))
    path("gleam", "ffe5a8", " ".join(warm))
    path(
        "cove",
        "224565",
        "M0 343L58 351L98 385L146 394L173 444L235 463L260 493H0Z M1000 285L931 308L913 322L811 335L792 368L744 381L697 420L602 437H1000Z",
    )
    path(
        "cove-light",
        "42717e",
        "M0 343L54 355L65 372L41 366L76 412L39 388Z M602 437L691 409L722 403L705 418L771 419Z",
    )
    path(
        "cliffs",
        "132c47",
        "M1000 308L904 316L866 343L786 339L747 350L745 376L731 404L710 422L716 448L681 466L644 484L617 540L567 568L558 588L500 613L468 666L397 700H1000Z",
    )
    path(
        "low-sun",
        "446875",
        "M752 355L783 346L763 379L769 404L747 438L753 394L731 417Z M655 492L705 471L677 489L642 532Z M563 597L571 619L613 573L617 616L564 676L483 689L514 622Z",
    )
    path(
        "grass",
        "668d83",
        "M724 353L773 331H885L915 311L1000 300V314L910 322L891 344L812 339L757 349Z",
    )
    path("cottage", "f9dda4", "M826 301H879V336H826Z M752 319H794V338H752Z")
    path("roof", "b94f46", "M814 309L836 289H865L889 309Z M745 324L760 310H788L800 324Z")
    path(
        "doors",
        "142e4b",
        "M862 310L874 298L887 310V335H862Z M770 327H776V338H770Z M845 317H855V336H845Z",
    )
    path("tower", "ffedbe", "M784 337L798 221H821L836 337Z")
    path("shade", "86a6a6", "M813 221L821 221L836 337L817 333Z")
    path("stripe", "c35245", "M795 245H824L828 280H791Z")
    path("stripe-shade", "773b49", "M814 245H824L828 280H815Z")
    path(
        "tower-door",
        "1d3955",
        "M803 337V319Q809 312 815 319V337Z M805 252H812V267H805Z M805 292H812V302H805Z",
    )
    disc("lantern", "#fff5c8", 809, 201, 22)
    path(
        "rail",
        "122f4d",
        "M796 218V190H824V218H838V223H780V218Z M786 216V205H789V216Z M830 216V205H833V216Z M780 205H838V207H780Z M788 192L807 177V157H811V177L830 192Z",
    )
    path("lamp", "ffe492", "M801 194H817V207H801Z")
    path("ship", "1a3c59", "M311 526L390 520L378 533H325Z M355 521L354 428H357V521Z")
    path("sail", "fff1c7", "M349 434L313 518L349 511Z M360 462L383 514H360Z")
    path(
        "foothill",
        "102a44",
        "M0 439L33 456L82 471L137 514L154 563L196 592L214 607L268 622L302 662L332 677L378 700H0Z",
    )
    path(
        "rocks",
        "325369",
        "M0 451L32 471L66 554L98 581L43 562Z M104 502L130 513L143 566L165 583L126 564Z M198 606L254 632L286 673L229 646Z",
    )
    for i, (x, y, w) in enumerate(
        ((161, 224, 38), (196, 247, 23), (236, 227, 31), (658, 137, 21), (682, 112, 27))
    ):
        path(
            f"bird{i}",
            "153450",
            f"M{x - w} {y - 6}Q{x - 8} {y - 8} {x} {y + 1}Q{x + 7} {y - 10} {x + w} {y - 12}Q{x + 8} {y - 6} {x} {y + 7}Z",
        )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="700" viewBox="0 0 1000 700">\n'
        + "\n".join(objects)
        + "\n</svg>\n"
    )
