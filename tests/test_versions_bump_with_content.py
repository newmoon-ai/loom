"""改了提示词就必须升版号 —— 两个轴都管，不升就红。

两个轴：
  * **基础提示词**（`prompts/base/*.md` 四条线，十类共用）—— 台账 `docs/PROMPT-VERSIONS.md`；
  * **每条管线自己的**（`adapters/<类>/{CARD.md,JUDGING.md,quality.toml}`）——
    台账 `adapters/<类>/docs/PROMPTS.md` 里的 `<!-- class-version: vN sha256=... -->`。

为什么要这道闸门：2026-11-29 一整天四条基础提示词被改了 **16 次**
（implement-author 5 次、STANDING 4 次、candidate-reviewer 3 次、implement-auditor 3 次、
candidate-author 1 次），而四条线的版本号**一个都没升** —— 渲染标记、交付包里的 `meta.json`、
以及事后想知道「这道题是哪一版提示词出的」全部指向错的版本。
当时的 `check_prompts.py` 只核「文件头的版本号和表里一致」，不核「改了就必须升」，所以 CI 一路绿。

而且全局版本号说不出「04 的卡改了、09 的没改」—— 管线自己找出来的问题改的就是它自己那三样文件，
所以每条管线要有**自己的**版本轴，自己升、自己打 tag。

这道闸门的判法是**内容指纹**：台账里记着上次升版时的 sha256，现在重算一遍比对。
改了内容不升版号 ⇒ 指纹对不上 ⇒ 红。
"""
import hashlib
import importlib.util
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AD = os.path.join(ROOT, "adapters")
spec = importlib.util.spec_from_file_location(
    "class_version", os.path.join(ROOT, "tools", "class_version.py"))
class_version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(class_version)
BASE = {
    "s1-author": "prompts/base/candidate-author.md",
    "s1-review": "prompts/base/candidate-reviewer.md",
    "s2-author": "prompts/base/implement-author.md",
    "s2-audit": "prompts/base/implement-auditor.md",
}


def _owned_files(cat):
    return class_version.owned_files(cat, root=ROOT)


def _class_sha(cat):
    return class_version.class_sha(cat, root=ROOT)


def _classes():
    return sorted(d for d in os.listdir(AD)
                  if re.match(r"^\d\d-", d) and os.path.isdir(os.path.join(AD, d)))


def test_every_class_has_its_own_version_line():
    missing = []
    for c in _classes():
        p = os.path.join(AD, c, "docs", "PROMPTS.md")
        if not os.path.exists(p) or "class-version:" not in open(p, encoding="utf-8").read():
            missing.append(c)
    assert not missing, "这些管线没有自己的版本轴：%s" % missing


def test_class_content_matches_its_recorded_fingerprint():
    """改了这条管线自己的任何文件却没升版号 ⇒ 指纹对不上。"""
    import pytest
    if _owned_files("01-bugfix") is None:
        pytest.skip("这棵树没有 .git（tar 出来的副本），指纹口径不适用")
    bad = []
    for c in _classes():
        p = os.path.join(AD, c, "docs", "PROMPTS.md")
        if not os.path.exists(p):
            continue
        m = re.search(r"class-version:\s*v(\d+)\s+sha256=([0-9a-f]{64})",
                      open(p, encoding="utf-8").read())
        if not m:
            continue
        cur = _class_sha(c)
        if cur != m.group(2):
            bad.append("%s（台账记 v%s / %s，当前内容 %s）"
                       % (c, m.group(1), m.group(2)[:12], (cur or "?")[:12]))
    assert not bad, ("这些管线改了自己的文件却没升版号 —— 升版号、更新 docs/PROMPTS.md 里的\n"
                     "class-version 那一行、重渲染、打 tag：\n  " + "\n  ".join(bad))


def _track_fixture_files(tmp_path, monkeypatch, *paths, quote_path="true"):
    local_vars = subprocess.check_output(["git", "rev-parse", "--local-env-vars"], text=True)
    for name in local_vars.splitlines():
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.quotePath")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", quote_path)
    subprocess.run(["git", "init", "-q", "--template="], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-f", "--", *paths], cwd=tmp_path, check=True)
    assert (tmp_path / ".git/index").is_file()
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)


def test_class_fingerprint_includes_tracked_chinese_paths(tmp_path, monkeypatch):
    cat = "27-notes"
    rel = f"adapters/{cat}/源文件/规则.txt"
    source = tmp_path / rel
    source.parent.mkdir(parents=True)
    source.write_bytes(b"draft A")
    _track_fixture_files(tmp_path, monkeypatch, rel)

    before = hashlib.sha256(rel.encode() + b"draft A").hexdigest()
    assert _class_sha(cat) == before
    source.write_bytes(b"draft B")
    after = hashlib.sha256(rel.encode() + b"draft B").hexdigest()
    assert _class_sha(cat) == after


def test_class_fingerprint_counts_a_conflicted_chinese_path_once(tmp_path, monkeypatch):
    cat = "27-notes"
    rel = f"adapters/{cat}/说明.txt"
    source = tmp_path / rel
    source.parent.mkdir(parents=True)
    resolved = b"resolved\n"
    source.write_bytes(resolved)
    _track_fixture_files(tmp_path, monkeypatch, rel)

    blobs = [
        subprocess.check_output(["git", "hash-object", "-w", "--stdin"],
                                cwd=tmp_path, input=content).decode().strip()
        for content in (b"base\n", b"ours\n", b"theirs\n")
    ]
    records = [f"0 {'0' * len(blobs[0])}\t{rel}\n"]
    records.extend(f"100644 {oid} {stage}\t{rel}\n" for stage, oid in enumerate(blobs, 1))
    subprocess.run(["git", "update-index", "--index-info"], cwd=tmp_path,
                   input="".join(records).encode(), check=True)

    expected = hashlib.sha256(rel.encode() + resolved).hexdigest()
    assert _class_sha(cat) == expected
    subprocess.run(["git", "add", "--", rel], cwd=tmp_path, check=True)
    assert source.read_bytes() == resolved
    assert _class_sha(cat) == expected


def test_class_fingerprint_preserves_v5_for_quoted_ascii_paths(tmp_path, monkeypatch):
    cat = "27-notes"
    adapter = tmp_path / "adapters" / cat
    adapter.mkdir(parents=True)
    source = adapter / "guide.txt"
    source.write_bytes(b"hello")
    for name in ('quote".txt', "back\\slash.txt", "tab\t.txt", "line\n.txt", "del\x7f.txt"):
        (adapter / name).write_bytes(b"draft")
    _track_fixture_files(tmp_path, monkeypatch, adapter)

    ordinary = f"adapters/{cat}/guide.txt".encode() + b"hello"
    assert _class_sha(cat) == hashlib.sha256(ordinary).hexdigest()

    displayed = subprocess.check_output(
        ["git", "ls-files", "--", adapter / 'quote".txt'], cwd=tmp_path, text=True
    ).removesuffix("\n")
    alias = tmp_path / displayed
    alias.parent.mkdir(parents=True)
    alias.write_bytes(b"alias")
    subprocess.run(["git", "add", "-f", "--", alias], cwd=tmp_path, check=True)
    assert _class_sha(cat) == hashlib.sha256(displayed.encode() + b"alias" + ordinary).hexdigest()


def test_class_fingerprint_reads_chinese_symlink_itself(tmp_path, monkeypatch):
    cat = "27-notes"
    adapter = tmp_path / "adapters" / cat
    targets = ("local.txt", "prompts/rendered.txt", "docs/PROMPTS.md")
    links = []
    for number, name in enumerate(targets):
        target = adapter / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"A")
        link = adapter / f"说明{number}.txt"
        link.symlink_to(name)
        links.append(link)
    _track_fixture_files(tmp_path, monkeypatch, *links, *(adapter / name for name in targets[1:]))

    expected = hashlib.sha256()
    for link, name in zip(links, targets):
        expected.update(link.relative_to(tmp_path).as_posix().encode())
        expected.update(name.encode())
    for quote_path in ("true", "false"):
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", quote_path)
        assert _class_sha(cat) == expected.hexdigest()
        for name in targets:
            target = adapter / name
            target.write_bytes(b"B")
            assert _class_sha(cat) == expected.hexdigest()
            target.write_bytes(b"A")
        local = adapter / "local.txt"
        local.unlink()
        assert _class_sha(cat) == expected.hexdigest()
        local.write_bytes(b"A")

    links[0].unlink()
    links[0].symlink_to("another-local.txt")
    assert _class_sha(cat) != expected.hexdigest()


def test_class_fingerprint_hashes_supplemented_links_without_resolving_targets(tmp_path, monkeypatch):
    cat = "27-notes"
    adapter = tmp_path / "adapters" / cat
    (adapter / "real").mkdir(parents=True)
    tracked = adapter / "tracked.txt"
    tracked.write_bytes(b"tracked content")
    same_targets = (tmp_path / "a.txt", tmp_path / "b.txt")
    for target in same_targets:
        target.write_bytes(b"same")

    retargeted = adapter / "说明.txt"
    intermediate = adapter / "中间.txt"
    overlong = adapter / "超长.txt"
    local = adapter / "local"
    retargeted.symlink_to("../../a.txt")
    intermediate.symlink_to("local/../tracked.txt")
    overlong.symlink_to("x" * (os.pathconf(adapter, "PC_NAME_MAX") + 1))
    local.symlink_to("real", target_is_directory=True)
    links = (retargeted, intermediate, overlong)
    _track_fixture_files(tmp_path, monkeypatch, *links, tracked, *same_targets)

    def expected():
        digest = hashlib.sha256()
        for source in sorted((*links, tracked)):
            digest.update(source.relative_to(tmp_path).as_posix().encode())
            digest.update(os.fsencode(os.readlink(source)) if source in links else source.read_bytes())
        return digest.hexdigest()

    before = expected()
    assert _class_sha(cat) == before
    local.unlink()
    local.symlink_to("missing", target_is_directory=True)
    assert _class_sha(cat) == before
    retargeted.unlink()
    retargeted.symlink_to("../../b.txt")
    assert _class_sha(cat) == expected() != before


def test_class_fingerprint_preserves_directly_listed_chinese_symlink(tmp_path, monkeypatch):
    cat = "01-demo"
    rel = f"adapters/{cat}/说明.txt"
    link = tmp_path / rel
    link.parent.mkdir(parents=True)
    link.symlink_to("../../pointer.txt")
    pointer = tmp_path / "pointer.txt"
    pointer.symlink_to("shared.txt")
    shared = tmp_path / "shared.txt"
    shared.write_bytes(b"shared A")
    _track_fixture_files(tmp_path, monkeypatch, link, pointer, shared, quote_path="false")

    for content in (b"shared A", b"shared B"):
        shared.write_bytes(content)
        assert _class_sha(cat) == hashlib.sha256(rel.encode() + content).hexdigest()

    subprocess.run(["git", "rm", "--cached", "--", pointer], cwd=tmp_path, check=True)
    unchanged = hashlib.sha256(rel.encode() + os.fsencode(os.readlink(link))).hexdigest()
    assert _class_sha(cat) == unchanged

    (tmp_path / "real").mkdir()
    local = tmp_path / "local"
    local.symlink_to("real", target_is_directory=True)
    link.unlink()
    link.symlink_to("../../local/../shared.txt")
    expected = hashlib.sha256(rel.encode() + os.fsencode(os.readlink(link))).hexdigest()
    assert _class_sha(cat) == expected
    local.unlink()
    local.symlink_to("missing", target_is_directory=True)
    shared.write_bytes(b"shared C")
    assert _class_sha(cat) == expected


def test_class_fingerprint_skips_directly_listed_link_to_missing_tracked_file(tmp_path, monkeypatch):
    cat = "01-demo"
    rel = f"adapters/{cat}/说明.txt"
    link = tmp_path / rel
    link.parent.mkdir(parents=True)
    link.symlink_to("../../shared.txt")
    shared = tmp_path / "shared.txt"
    shared.write_bytes(b"shared")
    _track_fixture_files(tmp_path, monkeypatch, link, shared, quote_path="false")
    subprocess.run(["git", "update-index", "--skip-worktree", "--", "shared.txt"],
                   cwd=tmp_path, check=True)
    shared.unlink()

    assert _class_sha(cat) == hashlib.sha256(b"").hexdigest()
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    assert _class_sha(cat) == hashlib.sha256(rel.encode() + b"../../shared.txt").hexdigest()


def test_class_fingerprint_handles_untracked_files_at_missing_link_directories(tmp_path, monkeypatch):
    cat = "01-demo"
    cases = (
        ("nested/kept.txt", "nested/local.txt", True),
        ("shared/notes.txt", "shared/notes.txt", False),
        ("docs/PROMPTS.md", "docs/PROMPTS.md", True),
        ("docs/guide.txt", "docs/local.txt", True),
    )
    for number, (indexed_name, link_text, include_link) in enumerate(cases):
        root = tmp_path / str(number)
        adapter = root / "adapters" / cat
        indexed = adapter / indexed_name
        directory = indexed.parent
        directory.mkdir(parents=True)
        indexed.write_bytes(b"tracked")
        link = adapter / "说明.txt"
        link.symlink_to(link_text)
        _track_fixture_files(root, monkeypatch, indexed, link, quote_path="false")
        subprocess.run(["git", "update-index", "--skip-worktree", "--", indexed],
                       cwd=root, check=True)
        indexed.unlink()
        directory.rmdir()

        hashed = link.relative_to(root).as_posix().encode() + link_text.encode() if include_link else b""
        expected = hashlib.sha256(hashed).hexdigest()
        assert _class_sha(cat) == expected
        directory.write_bytes(b"untracked file occupying the directory")
        assert _class_sha(cat) == expected
        directory.unlink()
        directory.mkdir()
        local = directory / "local.txt"
        local.write_bytes(b"untracked file inside the directory")
        assert _class_sha(cat) == expected
        local.unlink()
        directory.rmdir()
        assert _class_sha(cat) == expected


def test_class_fingerprint_requires_tracked_worktree_content_to_cross_a_directory(tmp_path, monkeypatch):
    cat = "01-demo"
    adapter = tmp_path / "adapters" / cat
    directory = adapter / "nested"
    directory.mkdir(parents=True)
    kept = directory / "kept.txt"
    kept.write_bytes(b"indexed but unavailable")
    target = adapter / "shared.txt"
    target.write_bytes(b"tracked source")
    link = adapter / "说明.txt"
    link.symlink_to("nested/../shared.txt")
    _track_fixture_files(tmp_path, monkeypatch, kept, target, link, quote_path="false")
    subprocess.run(["git", "update-index", "--skip-worktree", "--", kept],
                   cwd=tmp_path, check=True)
    kept.unlink()
    directory.rmdir()

    target_entry = target.relative_to(tmp_path).as_posix().encode() + target.read_bytes()
    sparse = hashlib.sha256(target_entry).hexdigest()
    assert _class_sha(cat) == sparse
    directory.mkdir()
    child = directory / "local.txt"
    child.write_bytes(b"untracked")
    assert _class_sha(cat) == sparse
    child.unlink()
    directory.rmdir()
    directory.symlink_to("missing", target_is_directory=True)
    assert _class_sha(cat) == sparse
    directory.unlink()

    directory.mkdir()
    kept.write_bytes(b"indexed but unavailable")
    complete = hashlib.sha256(kept.relative_to(tmp_path).as_posix().encode() + kept.read_bytes()
                              + target_entry
                              + link.relative_to(tmp_path).as_posix().encode()
                              + target.read_bytes()).hexdigest()
    assert _class_sha(cat) == complete != sparse
    target.write_bytes(b"updated tracked source")
    assert _class_sha(cat) != complete


def test_class_fingerprint_uses_link_text_when_crossing_a_directory_with_only_exclusions(tmp_path, monkeypatch):
    cat = "01-demo"
    cases = (
        ("01-demo/nested", "prompts/rendered.txt", "nested/../shared.txt"),
        ("01-demo/docs", "PROMPTS.md", "docs/../shared.txt"),
        ("02-shared", "prompts/rendered.txt", "../02-shared/../01-demo/shared.txt"),
    )
    for i, (directory_name, excluded_name, link_text) in enumerate(cases):
        root = tmp_path / str(i)
        adapter = root / "adapters" / cat
        adapter.mkdir(parents=True)
        directory = root / "adapters" / directory_name
        excluded = directory / excluded_name
        excluded.parent.mkdir(parents=True)
        excluded.write_bytes(b"excluded")
        target = adapter / "shared.txt"
        target.write_bytes(b"tracked source")
        link = adapter / "说明.txt"
        link.symlink_to(link_text)
        _track_fixture_files(root, monkeypatch, excluded, target, link, quote_path="false")

        expected = hashlib.sha256(
            target.relative_to(root).as_posix().encode() + target.read_bytes()
            + link.relative_to(root).as_posix().encode() + link_text.encode()
        ).hexdigest()
        assert _class_sha(cat) == expected
        excluded.write_bytes(b"updated excluded content")
        subprocess.run(["git", "add", "--", excluded], cwd=root, check=True)
        assert _class_sha(cat) == expected
        excluded.unlink()
        assert link.read_bytes() == target.read_bytes()
        assert _class_sha(cat) == expected

        if excluded.parent != directory:
            excluded.parent.rmdir()
        directory.rmdir()
        assert _class_sha(cat) == expected
        directory.mkdir()
        (directory / "local.txt").write_bytes(b"untracked")
        assert _class_sha(cat) == expected

        excluded.parent.mkdir(parents=True, exist_ok=True)
        excluded.write_bytes(b"updated excluded content")
        subprocess.run(["git", "rm", "-f", "--", excluded], cwd=root, check=True)
        assert _class_sha(cat) == expected


def test_class_fingerprint_can_cross_a_directory_with_only_a_checked_out_gitlink(tmp_path, monkeypatch):
    cat = "01-demo"
    adapter = tmp_path / "adapters" / cat
    adapter.mkdir(parents=True)
    target = tmp_path / "shared.txt"
    target.write_bytes(b"tracked source")
    link = adapter / "说明.txt"
    link.symlink_to("../../nested/../shared.txt")
    _track_fixture_files(tmp_path, monkeypatch, target, link, quote_path="false")

    dependency = tmp_path / "nested" / "sub"
    dependency.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "--template="], cwd=dependency, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "fixture"],
        cwd=dependency, check=True,
    )
    oid = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=dependency, text=True).strip()
    subprocess.run(
        ["git", "update-index", "--add", "--cacheinfo", f"160000,{oid},nested/sub"],
        cwd=tmp_path, check=True,
    )
    assert link.read_bytes() == target.read_bytes()
    expected = hashlib.sha256(link.relative_to(tmp_path).as_posix().encode() + target.read_bytes())
    assert _class_sha(cat) == expected.hexdigest()


def test_class_fingerprint_ignores_non_source_index_paths(tmp_path, monkeypatch):
    cat = "27-notes"
    adapter = tmp_path / "adapters" / cat
    targets = (
        adapter / "scratch" / "nested" / "notes.txt",
        adapter / "prompts" / "rendered.txt",
        adapter / "docs" / "PROMPTS.md",
    )
    sources = []
    for number, target in enumerate(targets):
        folder = adapter / f"源文件{number}"
        source = folder / "nested" / target.name if number == 0 else folder / target.name
        source.parent.mkdir(parents=True)
        source.write_bytes(b"original")
        sources.append(source)
        target.parent.mkdir(parents=True)
        target.write_bytes(b"excluded A")
    _track_fixture_files(tmp_path, monkeypatch, *sources, *targets[1:])
    for source, target in zip(sources, targets):
        source.unlink()
        source.parent.rmdir()
        if target == targets[0]:
            source.parent.parent.rmdir()
            source.parent.parent.symlink_to("scratch", target_is_directory=True)
        else:
            source.parent.symlink_to(target.parent.relative_to(adapter), target_is_directory=True)

    gitlink = adapter / "依赖"
    gitlink.mkdir()
    rel = gitlink.relative_to(tmp_path).as_posix()
    # The superproject only needs an object ID in its own hash format.
    oid = subprocess.check_output(
        ["git", "hash-object", "--stdin"], cwd=tmp_path, input=b"gitlink fixture\n",
    ).decode("ascii").strip()
    subprocess.run(
        ["git", "update-index", "--add", "--cacheinfo", f"160000,{oid},{rel}"],
        cwd=tmp_path, check=True,
    )
    expected = hashlib.sha256(b"").hexdigest()
    for quote_path in ("true", "false"):
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", quote_path)
        assert _class_sha(cat) == expected
        for target in targets:
            target.write_bytes(b"excluded B")
            assert _class_sha(cat) == expected
            target.write_bytes(b"excluded A")


def test_base_prompt_content_matches_the_ledger():
    """四条基础提示词改了却没升版号 ⇒ 指纹对不上。"""
    led = os.path.join(ROOT, "docs", "PROMPT-VERSIONS.md")
    assert os.path.exists(led), "没有基础提示词的版本台账 docs/PROMPT-VERSIONS.md"
    txt = open(led, encoding="utf-8").read()
    bad = []
    for key, rel in BASE.items():
        m = re.search(r"\|\s*`%s`\s*\|\s*\*\*v(\d+)\*\*\s*\|[^|]*\|\s*`([0-9a-f]{32})`" % re.escape(key), txt)
        assert m, "台账里没有 `%s` 这一行" % key
        cur = hashlib.sha256(open(os.path.join(ROOT, rel), encoding="utf-8").read().encode()).hexdigest()
        if not cur.startswith(m.group(2)):
            bad.append("%s（台账 v%s / %s，当前 %s）" % (key, m.group(1), m.group(2)[:12], cur[:12]))
    assert not bad, ("这些基础提示词改了却没升版号：\n  " + "\n  ".join(bad))


def test_the_version_in_the_file_header_matches_the_ledger():
    """文件头里的 `loom-<线>-vN` 要和台账里的版本号一致，否则渲染标记会指向错的版本。"""
    led = open(os.path.join(ROOT, "docs", "PROMPT-VERSIONS.md"), encoding="utf-8").read()
    for key, rel in BASE.items():
        m = re.search(r"\|\s*`%s`\s*\|\s*\*\*v(\d+)\*\*" % re.escape(key), led)
        assert m
        head = open(os.path.join(ROOT, rel), encoding="utf-8").read(400)
        h = re.search(r"loom-%s-v(\d+)" % re.escape(key), head)
        assert h, "%s 的文件头里没有 loom-%s-vN" % (rel, key)
        assert h.group(1) == m.group(1), \
            "%s 文件头是 v%s，台账是 v%s" % (rel, h.group(1), m.group(1))
