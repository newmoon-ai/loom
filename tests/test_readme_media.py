"""Verify the shipped media with the standard library only."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "docs" / "media"
LANGUAGES = {"en": "README.md", "zh": "README.zh-CN.md"}
FILMS = {
    "en": {"overview": (25, 4), "workflow": (22, 5), "story": (76, 14)},
    "zh": {"overview": (25, 4), "workflow": (22, 5), "story": (76, 14)},
}
README_FILMS = {
    "en": {"workflow"},
    "zh": {"workflow"},
}
README_SVGS = {
    "en": ("hero-{}", "system-{}"),
    "zh": ("hero-{}", "system-{}"),
}
ALL_SVGS = ("hero-{}", "system-{}", "rounds-{}", "rounds-{}-mobile")


def test_media_inventory():
    entries = {}
    for line in (MEDIA / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        assert name not in entries and Path(name).name == name
        entries[name] = digest
    paths = [p for p in MEDIA.iterdir() if p.name not in {"SHA256SUMS", "README.md"}]
    assert set(entries) == {p.name for p in paths}
    for path in paths:
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entries[path.name]
    for link in re.findall(r"\]\(([^)]+)\)", (MEDIA / "README.md").read_text()):
        if link.startswith("https://"):
            continue
        target = (MEDIA / re.split(r"[?#]", link, 1)[0]).resolve()
        assert target.is_relative_to(ROOT) and target.is_file(), link


@pytest.mark.parametrize("language", LANGUAGES)
def test_media_in_readme(language):
    text = (ROOT / LANGUAGES[language]).read_text()
    for film, (seconds, count) in FILMS[language].items():
        name = f"{film}-{language}"
        if film in README_FILMS[language]:
            assert f"docs/media/{name}.mp4?raw=true" in text
        video = (MEDIA / f"{name}.mp4").read_bytes()
        assert video[4:8] == b"ftyp"
        assert 0 < video.index(b"moov") < video.index(b"mdat")
        captions = (MEDIA / f"{name}.vtt").read_text()
        assert captions.startswith("WEBVTT\n\n") and captions.count(" --> ") == count
        times = re.findall(r"^00:(\d\d):(\d\d)\.000 --> 00:(\d\d):(\d\d)\.000$", captions, re.M)
        assert len(times) == count
        last = 0
        for m1, s1, m2, s2 in times:
            start, end = int(m1) * 60 + int(s1), int(m2) * 60 + int(s2)
            assert last == start < end
            last = end
        assert last == seconds
    gif = MEDIA / f"overview-{language}.gif"
    assert gif.read_bytes()[:6] in (b"GIF87a", b"GIF89a")
    assert gif.stat().st_size < 10_000_000
    png = (MEDIA / f"poster-{language}.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert (int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")) == (1920, 1080)
    for variant in ("", "-dark"):
        for asset in ALL_SVGS:
            name = f"{asset.format(language)}{variant}.svg"
            if asset in README_SVGS[language]:
                assert "docs/media/" + name in text
            svg = (MEDIA / name).read_text()
            assert "prefers-reduced-motion" in svg
            root = ET.fromstring(svg)
            ids = [e.get("id") for e in root.iter() if e.get("id")]
            assert len(ids) == len(set(ids)) and "still" in ids
            for el in root.iter():
                assert el.tag.split("}")[-1] not in {"script", "foreignObject", "image"}
                for key, value in el.attrib.items():
                    if key.split("}")[-1] == "href":
                        assert value.startswith("#") and value[1:] in ids


def test_workflow_source_matches_shipped_assets():
    subprocess.run([sys.executable, "-IB", str(ROOT / "assets/render_rounds.py"), "--check"],
                   cwd=ROOT, check=True)
