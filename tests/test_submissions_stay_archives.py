"""只有一个产物来源时，提交以归档形式原样交给判据容器，不在宿主机上摊开。

2026-11-30 实测（01 的一条线）：21 条臂摊出来 124 万个文件、9.9 GB。它们全变成 ext4 的脏 inode，
而同一台机器上另一个 daemon 每卸一个 overlay 就要同步整个文件系统 —— 全机的容器创建和退出卡住八分钟。
"""
import os
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core", "tools"))


class R:
    def __init__(self, rc=0, out=""):
        self.returncode, self.stdout, self.stderr = rc, out, ""


def _arm(tmp_path, monkeypatch, artifacts, lose_archive=False):
    import run_arms
    calls = []

    def fake(*a, **k):
        a = [str(x) for x in a]
        if "bash" in a and "timeout" in a[:a.index("bash")]:
            assert "--kill-after=30s" in a
            assert k["timeout"] > int(a[a.index("bash")-1])
            a=a[a.index("bash"):]
        calls.append(a)
        if len(a) > 2 and a[1] == "cp" and a[2].endswith(":/tmp/art.tar.gz") and not lose_archive:
            f = tmp_path / "f"
            f.write_text("x")
            with tarfile.open(a[3], "w:gz") as t:
                t.add(f, "f%d" % len(calls))
        if a[0] == "tar":
            with tarfile.open(a[4]) as t:          # tar -C <目录> -xzf <归档>
                t.extractall(a[2])
        if a[0] == "bash" and a[1].endswith("verify.sh"):
            return R(0, "reward=1 valid=1 reason=ok rc=0\n")
        return R()
    monkeypatch.setattr(run_arms, "sh", fake)
    monkeypatch.setattr(run_arms.subprocess, "Popen", lambda *a, **k: None)
    p = {"cpus": 1, "mem": 1, "image": "i", "ws": "/workspace", "artifacts": artifacts}
    out = tmp_path / "out"
    got = run_arms.one_arm(str(tmp_path / "pkg"), p, "a", str(out), "t")
    v = [c for c in calls if c[0] == "bash" and c[1].endswith("verify.sh")][0]
    return got, v[3], out / "a"


def test_one_source_is_passed_as_the_archive(tmp_path, monkeypatch):
    got, given, d = _arm(tmp_path, monkeypatch, [{"source": "/workspace", "exclude": [".git"]}])
    assert got[:2] == (1.0, True)
    assert given == str(d / "submission.tar.gz") and os.path.isfile(given)
    assert not (d / "submission").exists(), "又在宿主机上摊开了"


def test_several_sources_still_merge_into_one_tree(tmp_path, monkeypatch):
    got, given, d = _arm(tmp_path, monkeypatch, ["/workspace", "/out"])
    assert got[:2] == (1.0, True)
    assert given == str(d / "submission") and len(os.listdir(given)) == 2


def test_a_lost_archive_is_an_error_not_an_empty_submission(tmp_path, monkeypatch):
    import pytest
    with pytest.raises(FileNotFoundError):
        _arm(tmp_path, monkeypatch, ["/workspace"], lose_archive=True)


def test_big_archives_stay_out_of_the_package_evidence(tmp_path):
    import run_arms
    out = tmp_path / "out"
    for a, n in (("small", 10), ("big", 70 << 20)):
        (out / a).mkdir(parents=True)
        with open(out / a / "submission.tar.gz", "wb") as f:
            f.truncate(n)
        (out / a / "verify.line").write_text("reward=1")
    pkg = tmp_path / "pkg"
    (pkg / "evidence").mkdir(parents=True)
    (out / "arms.json").write_text("{}")
    run_arms.write_evidence(str(pkg), str(out))
    ev = pkg / "evidence" / "arms"
    assert (ev / "small" / "submission.tar.gz").exists()
    assert not (ev / "big" / "submission.tar.gz").exists() and (ev / "big" / "verify.line").exists()


def test_verify_streams_the_archive():
    s = open(os.path.join(ROOT, "core", "tools", "verify.sh"), encoding="utf-8").read()
    assert 'docker cp - "$C:$WS" < "$SUB"' in s
    assert "/tmp/sub.tar\"" not in s
