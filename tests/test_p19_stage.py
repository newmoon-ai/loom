"""Station inputs should not depend on the README's movies or posters."""
from pathlib import Path
import subprocess


def test_station_keeps_operating_docs_but_leaves_the_media_kit_in_git(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    import p19_stage

    monkeypatch.setattr(p19_stage, "ROOT", tmp_path)
    keep = {
        "docs/RELEASE.md",
        "docs/data/snapshot.json",
        "docs/media-guide.md",
        "tools/media/verify.py",
        "adapters/01-bugfix/ADAPTER.toml",
    }
    omit = {"docs/media/README.md", "docs/media/overview-zh.mp4", "docs/media/sub/figure.svg"}
    for name in keep | omit:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("test\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", "."], cwd=tmp_path, check=True)
    assert {p.as_posix() for p in p19_stage.tracked()} == keep


def test_stage_allows_symlinked_parent_but_rejects_symlink_destination(tmp_path):
    import sys, pytest
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import p19_stage

    real_parent = tmp_path / "real"
    real_parent.mkdir()
    link_parent = tmp_path / "link_parent"
    link_parent.symlink_to(real_parent)

    # Staging through a symlinked parent (e.g. macOS /tmp -> /private/tmp) must succeed.
    digest = p19_stage.stage(link_parent / "engine-ok")
    assert len(digest) == 64 and (real_parent / "engine-ok" / "p19-station.json").is_file()

    # A symlink directly at destination must still be rejected.
    bad_dest = tmp_path / "bad_dest"
    bad_dest.symlink_to(real_parent / "nonexistent")
    with pytest.raises(ValueError):
        p19_stage.stage(bad_dest)
