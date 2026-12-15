"""Keep the first-run paths, evidence and screenshots navigable from a checkout."""

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "docs/media"
LINK = re.compile(r'\]\(([^)\s]+)\)|(?:src|href|srcset)="([^"]+)"')
HEADINGS = re.compile(r"^#{1,6} (.+)$", re.M)


def anchors(markdown: str):
    # Current GitHub headings use plain text and no duplicate anchors.
    for title in HEADINGS.findall(markdown):
        yield re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")


def test_local_documentation_links():
    errors = []
    for folder in (ROOT, ROOT / "docs", ROOT / "macOS"):
        for page in folder.glob("*.md"):
            for md, html in LINK.findall(page.read_text(encoding="utf-8")):
                link = urlsplit(md or html)
                if link.scheme or link.netloc:
                    continue
                target = (page.parent / unquote(link.path)).resolve() if link.path else page
                if not target.is_relative_to(ROOT) or not target.exists():
                    errors.append((page.name, md or html))
                elif link.fragment and target.suffix == ".md":
                    if unquote(link.fragment) not in anchors(target.read_text(encoding="utf-8")):
                        errors.append((page.name, md or html))
    assert not errors, errors


def test_readme_artwork_is_local_and_decodable():
    for path in MEDIA.iterdir():
        if path.suffix == ".svg":
            for element in ET.parse(path).iter():
                assert not element.tag.endswith(("script", "foreignObject"))
                for key, value in element.attrib.items():
                    if key.endswith("href"):
                        assert value.startswith("#")
        elif path.suffix in {".gif", ".png"}:
            with Image.open(path) as image:
                if path.suffix == ".gif":
                    assert image.is_animated
                    image.seek(image.n_frames - 1)
                image.load()
                assert image.width >= 480 and image.height >= 240
                assert not image.getexif()
                assert not {"comment", "Author", "Description", "Software"} & image.info.keys()


def test_public_feedback_links_lead_to_forms_with_privacy_guidance():
    links = re.compile(r"https://github\.com/roshanr11/tandem/issues/new\?template=([\w.-]+)")
    for doc in ["README.md", "CONTRIBUTING.md"]:
        templates = set(links.findall((ROOT / doc).read_text(encoding="utf-8")))
        assert templates == {"interaction.yml", "reproduce.yml"}
        for filename in templates:
            form = (ROOT / ".github/ISSUE_TEMPLATE" / filename).read_text(encoding="utf-8")
            intro = form.split("  - type: input")[0]
            assert "public" in intro and "tandem/security/policy" in intro
            assert "screenshots" in intro and "recordings" in intro


def test_charts_and_measurements_match_saved_trials():
    report = subprocess.run(
        [sys.executable, str(ROOT / "scripts/evidence.py"), "--check"],
        check=True,
        cwd=ROOT,
        timeout=12,
        capture_output=True,
        text=True,
    )
    count = int(report.stdout.split()[0])
    assert f"Recompute {count} measurements" in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("file", "function", "fault", "message"),
    [
        ("slider/paired4", "paired", "seed", "different seeds"),
        ("slider/paired4", "paired", "timing", "Mismatched trial timing"),
        ("slider/paired4", "paired", "verdict", "Inconsistent task verdict"),
        ("control/grade-typed", "saved_video", "render", "Render digest differs"),
        ("control/letters-1d9a67f", "decisions", "duplicate", "repeated scenario"),
        ("control/letters-1d9a67f", "decisions", "tray", "Unexpected tray entry"),
        ("control/letters-1d9a67f", "decisions", "state", "Document verdict"),
        ("control/letters-1d9a67f", "decisions", "stale", "action verdict"),
        ("control/pointing-1d9a67f", "decisions", "drop", "Unexpected drop"),
        ("control/surfaces-1d9a67f", "decisions", "offline", "Missing network filter"),
    ],
)
def test_evidence_checker_rejects_inconsistent_records(monkeypatch, file, function, fault, message):
    from scripts import evidence

    verify = getattr(evidence, function)
    source = evidence.read(file)
    rows = source.get("trials", [])
    if fault == "seed":
        source["seeds"][1] = source["seeds"][0]
    elif fault == "timing":
        next(r for r in rows if r["variant"] == "prepared")["delay_ms"] += 1
    elif fault == "verdict":
        rows[0]["exact"] = not rows[0]["exact"]
    elif fault == "render":
        source["rows"][0]["output"]["saved"] = "mismatched digest"
    elif fault == "duplicate":
        rows[-1] = rows[0]
    elif fault == "tray":
        next(r for r in rows if r["variant"] == "ax-reverted")["document"]["unwanted"] += 1
    elif fault == "state":
        rows[0]["document"]["checks"]["no_overwrite"] = False
    elif fault == "stale":
        rows[0]["obsolete"] += 1
    elif fault == "drop":
        next(r for r in rows if r["variant"] == "changed")["document"]["counts"]["place"] = 1
    elif fault == "offline":
        source["ip_filter"] = False
    monkeypatch.setattr(evidence, "read", lambda _: source)
    with pytest.raises(ValueError, match=message):
        verify(file.split("/")[-1].split("-")[0] if function == "decisions" else file)


@pytest.mark.parametrize(
    "change", ["mismatched expectations", "overstated result", "missing pixel"]
)
def test_menu_study_validates_each_pair_and_handoff(monkeypatch, change):
    from scripts import evidence

    actual = evidence.read

    def replace_record(name):
        data = actual(name)
        if name == "control/gimp-menu":
            if change == "mismatched expectations":
                data["queries"][0]["expected"].pop()
            elif change == "overstated result":
                data["queries"][0]["found"].pop()
            else:
                data["rotation"]["matched"] -= 1
        return data

    monkeypatch.setattr(evidence, "read", replace_record)
    with pytest.raises(
        ValueError, match="Menu answers changed|Menu score mismatch|Incomplete GIMP"
    ):
        list(evidence.menu_results())


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("missing", "Missing peer pair"),
        ("checks", "Incomplete peer checks"),
        ("paint", "Incomplete paint timing"),
        ("verdict", "peer verdict"),
        ("preview", "peer preview"),
        ("pixels", "outside tolerance"),
        ("timing", "peer timing"),
        ("trace", "Failure trace differs"),
        ("summary", "Peer totals changed"),
    ],
)
def test_peer_evidence_reconciles_trials_with_failure_trace(monkeypatch, fault, message):
    from scripts import evidence

    read = evidence.read

    def modified(name):
        study = read(name)
        if name == "slider/peer-initial" and fault == "trace":
            next(r for r in study["trials"] if not r["exact"])["inputs"] += 1
        if name == "slider/peer-256d5fe":
            rows = study["trials"]
            row = rows[0]
            if fault == "missing":
                rows.pop()
            elif fault == "checks":
                del row["checks"]["paced"]
            elif fault == "paint":
                row["document"]["unpainted_changes"] = 1
            elif fault == "verdict":
                row["exact"] = not row["exact"]
            elif fault == "preview":
                row["document"]["at_cue_paint_ns"] -= 1
            elif fault == "pixels":
                row["document"]["max_channel_error"] = 2
            elif fault == "timing":
                row["offset_ms"] += 1
            elif fault == "summary":
                study["summary"]["final"]["exact"] -= 1
        return study

    monkeypatch.setattr(evidence, "read", modified)
    with pytest.raises(ValueError, match=message):
        evidence.peer_history()


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("duplicate", "Missing opening pair"),
        ("order", "Opening order differs"),
        ("reply", "Missing opening reply"),
        ("ordinary", "Wrong ordinary edit"),
        ("extra", "Unexpected opening edit"),
        ("verdict", "Unexpected opening status"),
    ],
)
def test_connection_counts_require_both_quiet_and_successful_trials(monkeypatch, fault, message):
    from scripts import evidence

    read = evidence.read

    def change(name):
        data = read(name)
        if name == "control/opening":
            rows = data["trials"]
            ordinary = next(r for r in rows if r["mode"] == "ordinary")
            stopped = next(r for r in rows if r["mode"] == "stop")
            if fault == "duplicate":
                rows[0] = rows[1]
            if fault == "order":
                rows.reverse()
            if fault == "reply":
                stopped["replied"] = False
            if fault == "ordinary":
                ordinary["changes"] = []
            if fault == "extra":
                stopped["changes"] = ordinary["changes"]
            if fault == "verdict":
                stopped["passed"] = not stopped["passed"]
        return data

    monkeypatch.setattr(evidence, "read", change)
    with pytest.raises(ValueError, match=message):
        list(evidence.opening_results())


def test_timeline_separates_slider_and_last_completed_preview():
    from scripts import evidence

    _, split = evidence.peer_history()
    change, paint, old, new = split
    assert (round(change, 2), round(paint, 2), old, new) == (-10.95, 1.09, 2, 3)
    with pytest.raises(ValueError, match="time scale"):
        evidence.preview_plot((change, 10, old, new))
