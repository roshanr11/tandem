"""Keep the first-run paths, evidence and screenshots navigable from a checkout."""

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit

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
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/evidence.py"), "--check"],
        check=True,
        cwd=ROOT,
        timeout=12,
    )
