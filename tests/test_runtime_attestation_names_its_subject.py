# -*- coding: utf-8 -*-
"""`tools/attest_runtime.py`：把运行时树和凭据对上，并**点名它证明的是什么**。

背景 issue #143：V52–V58 七个补丁全在 main 上，而 155 运行时树七个关键文件里
六个不一致，28 道已交付的 task 是前 V52 的引擎产的 —— 在被量出来之前没有任何
东西会说。缺的正是这样一条断言。

这一组测的不是「能不能比对文件」（那是 sha256 的事），而是三件容易做错的事：

1. **读不到的文件必须变成 UNDECIDABLE，不能算成一致。** 「量不到」和「通过」
   在外观上相同，这是本仓反复踩到的那一类。
2. **空结果必须响。** 前缀打错时 `git ls-tree` 返回空，而「零个文件全都一致」
   会被算成 PASS —— 一个什么都没比的 PASS。
3. **输出必须点名被测树和对照 ref。** 一张不说自己证明了什么的凭据，和真凭据
   外观相同。
"""

import importlib.util
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TOOL = os.path.join(REPO, "tools", "attest_runtime.py")


@pytest.fixture(scope="module")
def mod():
    assert os.path.exists(TOOL), "tools/attest_runtime.py 不在"
    spec = importlib.util.spec_from_file_location("_attest_under_test", TOOL)
    m = importlib.util.module_from_spec(spec)
    sys.modules["_attest_under_test"] = m
    spec.loader.exec_module(m)
    return m


def _git(d, *a):
    subprocess.run(["git", "-C", str(d)] + list(a), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.fixture
def repo_and_tree(tmp_path):
    """造一个真 git 仓 + 一棵与它内容相同的运行时树。"""
    repo = tmp_path / "repo"
    (repo / "core" / "tools").mkdir(parents=True)
    (repo / "core" / "tools" / "a.sh").write_text("echo a\n", encoding="utf-8")
    (repo / "core" / "tools" / "b.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")

    tree = tmp_path / "runtime"
    (tree / "core" / "tools").mkdir(parents=True)
    (tree / "core" / "tools" / "a.sh").write_text("echo a\n", encoding="utf-8")
    (tree / "core" / "tools" / "b.py").write_text("x = 1\n", encoding="utf-8")
    return str(repo), str(tree)


def test_identical_tree_passes(mod, repo_and_tree):
    repo, tree = repo_and_tree
    verdict, rows, counts = mod.attest(repo, "HEAD", tree, ("core",))
    assert verdict == "PASS", rows
    assert counts["SAME"] == 2 and counts["DIFFERS"] == 0


def test_a_changed_file_fails_and_names_both_hashes(mod, repo_and_tree):
    repo, tree = repo_and_tree
    with open(os.path.join(tree, "core", "tools", "b.py"), "w", encoding="utf-8") as fh:
        fh.write("x = 2\n")
    verdict, rows, counts = mod.attest(repo, "HEAD", tree, ("core",))
    assert verdict == "FAIL"
    assert counts["DIFFERS"] == 1
    bad = [r for r in rows if r[1] == "DIFFERS"]
    assert bad and "core/tools/b.py" == bad[0][0]
    assert "ref=" in bad[0][2] and "运行时=" in bad[0][2], "要同时给出两边的指纹"


def test_a_missing_file_is_fail_not_undecidable(mod, repo_and_tree):
    """运行时树里缺文件是**可判定的**不一致 —— 我们确实看到了它不在。"""
    repo, tree = repo_and_tree
    os.remove(os.path.join(tree, "core", "tools", "a.sh"))
    verdict, rows, counts = mod.attest(repo, "HEAD", tree, ("core",))
    assert verdict == "FAIL"
    assert counts["MISSING"] == 1
    assert counts["UNREADABLE"] == 0, "缺文件不该被记成「读不到」"


def test_unreadable_file_is_undecidable_not_pass(mod, repo_and_tree):
    """读不到必须压成 UNDECIDABLE —— 哪怕其它文件全都一致。

    这是本仓反复踩的那一类：「量不到」被当成「通过」。
    """
    repo, tree = repo_and_tree
    victim = os.path.join(tree, "core", "tools", "a.sh")
    os.remove(victim)
    os.mkdir(victim)                      # 同名目录 —— 读不成文件，但也不是「不在」
    verdict, rows, counts = mod.attest(repo, "HEAD", tree, ("core",))
    assert counts["UNREADABLE"] == 1
    assert verdict == "UNDECIDABLE", "有读不到的文件时不许给 PASS/FAIL"


def test_undecidable_wins_over_fail(mod, repo_and_tree):
    """既有不一致又有读不到时，判 UNDECIDABLE —— 处置不同：先修仪器。"""
    repo, tree = repo_and_tree
    with open(os.path.join(tree, "core", "tools", "b.py"), "w", encoding="utf-8") as fh:
        fh.write("x = 999\n")
    victim = os.path.join(tree, "core", "tools", "a.sh")
    os.remove(victim)
    os.mkdir(victim)
    verdict, _rows, counts = mod.attest(repo, "HEAD", tree, ("core",))
    assert counts["DIFFERS"] == 1 and counts["UNREADABLE"] == 1
    assert verdict == "UNDECIDABLE"


def test_a_prefix_matching_nothing_raises_instead_of_passing(mod, repo_and_tree):
    """前缀打错时不能给出「零个文件全都一致」的 PASS。

    空结果和「真的没有文件」外观相同 —— 必须先证明查询有效。
    """
    repo, tree = repo_and_tree
    with pytest.raises(RuntimeError) as ei:
        mod.attest(repo, "HEAD", tree, ("no-such-prefix",))
    assert "空结果不等于不存在" in str(ei.value)


def test_output_names_the_tree_and_the_ref(mod, repo_and_tree, capsys):
    """一张凭据必须点名它证明的那个东西。"""
    repo, tree = repo_and_tree
    rc = mod.main([tree, "--repo", repo, "--ref", "HEAD", "--prefix", "core"])
    out = capsys.readouterr().out
    assert rc == 0
    assert os.path.abspath(tree) in out, "没说被测的是哪棵树"
    assert "对照的 ref" in out and "提交" in out, "没说对照的是哪个 ref/提交"
    assert "比对的文件数   : 2" in out, "没说比了几个文件"


def test_manifest_round_trip_passes(mod, repo_and_tree, tmp_path):
    """仓侧产清单 → 出题机侧拿清单判树。**凭据旅行，树不旅行。**

    第一次真用这个工具时暴露的缺陷：原先要求仓和运行时树在同一台机，而出题机
    （155）和仓（156）是两台，跨机根本判不了。
    """
    repo, tree = repo_and_tree
    man = str(tmp_path / "m.txt")
    assert mod.main(["--repo", repo, "--ref", "HEAD", "--prefix", "core",
                     "--emit-manifest", man]) == 0
    assert mod.main([tree, "--manifest", man]) == 0


def test_manifest_detects_drift(mod, repo_and_tree, tmp_path):
    repo, tree = repo_and_tree
    man = str(tmp_path / "m.txt")
    mod.main(["--repo", repo, "--ref", "HEAD", "--prefix", "core", "--emit-manifest", man])
    with open(os.path.join(tree, "core", "tools", "b.py"), "w", encoding="utf-8") as fh:
        fh.write("drifted\n")
    verdict, rows, counts, _hdr = mod.attest_manifest(man, tree)
    assert verdict == "FAIL" and counts["DIFFERS"] == 1
    bad = [r for r in rows if r[1] == "DIFFERS"][0]
    assert "清单=" in bad[2] and "运行时=" in bad[2], "要同时给出清单侧和运行时侧的指纹"


def test_manifest_names_the_commit_it_attests_to(mod, repo_and_tree, tmp_path):
    """清单头部必须带 ref 和提交 —— 不说来历的清单和真清单外观相同。"""
    repo, tree = repo_and_tree
    man = str(tmp_path / "m.txt")
    mod.main(["--repo", repo, "--ref", "HEAD", "--prefix", "core", "--emit-manifest", man])
    _entries, header = mod.read_manifest(man)
    assert header.get("ref") == "HEAD"
    assert len(header.get("commit", "")) == 40, "要记下完整的提交 sha"


def test_an_empty_manifest_is_refused(mod, repo_and_tree, tmp_path):
    """空清单会让任何树都「全都一致」—— 必须拒绝，不能给 PASS。"""
    repo, tree = repo_and_tree
    man = tmp_path / "empty.txt"
    man.write_text("# ref=HEAD commit=deadbeef\n", encoding="utf-8")
    with pytest.raises(RuntimeError) as ei:
        mod.attest_manifest(str(man), tree)
    assert "拒绝使用" in str(ei.value)
    assert mod.main([tree, "--manifest", str(man)]) == 2


def test_exit_codes_separate_fail_from_undecidable(mod, repo_and_tree):
    repo, tree = repo_and_tree
    with open(os.path.join(tree, "core", "tools", "b.py"), "w", encoding="utf-8") as fh:
        fh.write("drift\n")
    assert mod.main([tree, "--repo", repo, "--ref", "HEAD", "--prefix", "core"]) == 3
    victim = os.path.join(tree, "core", "tools", "a.sh")
    os.remove(victim)
    os.mkdir(victim)
    assert mod.main([tree, "--repo", repo, "--ref", "HEAD", "--prefix", "core"]) == 2


def test_manifest_records_the_commit_not_the_tag_object(mod, repo_and_tree, tmp_path):
    """对一个 annotated tag 产清单时，记的必须是**提交**，不是 tag 对象。

    `git rev-parse <tag>` 给的是 tag 对象的 sha。实测踩过：`gates-V58` 被记成
    `009d066c`（tag 对象）而不是 `fc326c1`（提交）—— 一份点名了错误对象的凭据，
    正是这个工具该防的东西。
    """
    repo, _tree = repo_and_tree
    _git(repo, "tag", "-a", "v-test", "-m", "annotated")
    man = str(tmp_path / "m.txt")
    assert mod.main(["--repo", repo, "--ref", "v-test", "--prefix", "core",
                     "--emit-manifest", man]) == 0
    _entries, header = mod.read_manifest(man)
    rc, out, _ = mod._git(repo, "rev-parse", "v-test^{commit}")
    commit = out.decode().strip()
    rc2, out2, _ = mod._git(repo, "rev-parse", "v-test")
    tag_obj = out2.decode().strip()
    assert tag_obj != commit, "夹具没造出 annotated tag，这条测不到东西"
    assert header["commit"] == commit, "清单记的该是提交"
    assert header["commit"] != tag_obj, "清单不该记 tag 对象的 sha"
