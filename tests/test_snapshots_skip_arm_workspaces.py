"""轮后快照不带各臂的 submission 整树，更早轮次的 submission 树会被清掉。

2026-11-30 实测（01 的一条线）：一轮的臂目录 9.9 GB / 124 万个文件，除掉 submission 只有 2 MB；
快照把它整份再拷一遍，每轮多花 8 分钟。
"""
import os
import subprocess
import selectors

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = open(os.path.join(ROOT, "core", "tools", "finish_impl.sh"), encoding="utf-8").read()


def _block():
    i = SH.index('mkdir -p "$L/snap/i$N/gates"')
    return SH[i:SH.index('echo "$N" > "$L/IROUND"')]


def _line(tmp_path):
    L = tmp_path / "line"
    for n in (3, 4, 5, 6):
        for a in ("solution", "det2/solution"):
            d = L / "gates" / ("i%d-arms" % n) / a
            (d / "submission" / "deep").mkdir(parents=True)
            (d / "submission" / "deep" / "big").write_text("x")
            (d / "submission.tar.gz").write_text("y")
            (d / "verify.line").write_text("reward=1 valid=1")
        (L / "gates" / ("i%d-arms.txt" % n)).write_text("verdict=PASS")
    (L / "snap").mkdir()
    (L / "STATE").write_text("RUNNING")
    return L


def _run(L, n, keep=""):
    # The cleanup is detached in a subshell. A separate inherited pipe stays
    # open until the last worker exits, even when it redirects stdin/out/err.
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as done:
        with os.fdopen(write_fd, "wb") as inherited:
            script = 'set -u; L="$1"; N="$2"; _keep="$3"\n' + _block()
            r = subprocess.run(["bash", "-c", script, "snapshot", str(L), str(n), keep],
                               pass_fds=(inherited.fileno(),), capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        with selectors.DefaultSelector() as selector:
            selector.register(done, selectors.EVENT_READ)
            assert selector.select(60), "snapshot cleanup still running"
            assert done.read(1) == b"", "unexpected data on cleanup pipe"


def test_waits_for_detached_cleanup(tmp_path, monkeypatch):
    L = _line(tmp_path / "space in directory")
    block = _block() + '\n( ( sleep 0.8; touch "$L/clean" ) >/dev/null 2>&1 </dev/null & )\n'
    monkeypatch.setitem(globals(), "_block", lambda: block)
    _run(L, 6)
    assert (L / "clean").is_file()


def test_the_snapshot_keeps_results_and_drops_workspaces(tmp_path):
    L = _line(tmp_path)
    _run(L, 6)
    s = L / "snap" / "i6" / "gates"
    assert (s / "i6-arms.txt").exists()
    assert (s / "i6-arms" / "solution" / "verify.line").exists()
    assert (s / "i6-arms" / "det2" / "solution" / "verify.line").exists()
    assert not list(s.rglob("submission")) and not list(s.rglob("submission.tar.gz"))
    assert not (s / "i5-arms").exists(), "只拷本轮的"


def test_only_this_round_and_the_previous_keep_workspaces(tmp_path):
    L = _line(tmp_path)
    _run(L, 6)
    left = sorted({p.relative_to(L / "gates").parts[0] for p in (L / "gates").rglob("submission*")})
    assert left == ["i5-arms", "i6-arms"], left
    assert (L / "gates" / "i3-arms" / "solution" / "verify.line").exists(), "结果文件不许删"


def test_the_delivered_round_is_untouched(tmp_path):
    L = _line(tmp_path)
    _run(L, 6, keep="3 ")
    left = sorted({p.relative_to(L / "gates").parts[0] for p in (L / "gates").rglob("submission*")})
    assert left == ["i3-arms", "i5-arms", "i6-arms"], left


def test_outside_a_line_nothing_is_deleted(tmp_path):
    L = _line(tmp_path)
    _run(L, 6, keep="SKIP")
    left = sorted({p.relative_to(L / "gates").parts[0] for p in (L / "gates").rglob("submission*")})
    assert left == ["i3-arms", "i4-arms", "i5-arms", "i6-arms"], left
