"""回收器：挂多个标签的镜像真的删得掉；数据目录在 tmpfs 上时按 pod 的内存上限判断要不要动手。

2026-11-30：该删的 72 个镜像只删成 3 个（`must be forced - referenced in multiple repositories`，报错被吞），
tmpfs 自己还剩 24% 而 pod 内存只剩 1 GB —— 整机卡死四十分钟，模型服务被看门狗杀掉。
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = open(os.path.join(ROOT, "core", "tools", "docker_gc.sh"), encoding="utf-8").read()


def _func(name):
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % name, SH, re.S | re.M)
    assert m, name
    return m.group(0)


DOCKER = '''#!/bin/bash
# 假 docker：state 里一行一个「id tag」；rmi <id> 在还有多个标签时拒绝，没有标签了镜像就消失
S=%(s)s
case "$1 $2" in
  "image inspect")
    id="${@: -1}"; grep -q "^$id " $S || exit 1
    [ "$3" = -f ] && grep "^$id " $S | cut -d' ' -f2
    exit 0 ;;
esac
[ "$1" = rmi ] && { shift; for x in "$@"; do
  if grep -q "^$x " $S; then
    [ "$(grep -c "^$x " $S)" -gt 1 ] && { echo conflict >&2; exit 1; }
    grep -v "^$x " $S > $S.n; mv $S.n $S
  elif grep -q " $x\\$" $S; then
    grep -v " $x\\$" $S > $S.n; mv $S.n $S
  else exit 1; fi; done; exit 0; }
exit 0
'''


def _run(tmp_path, state, dry=0):
    s = tmp_path / "state"
    s.write_text(state)
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "docker").write_text(DOCKER % {"s": s})
    (b / "docker").chmod(0o755)
    r = subprocess.run(["bash", "-c", "DRY=%d\n%s\nrm_img sha256:aa && echo GONE" % (dry, _func("rm_img"))],
                       capture_output=True, text=True, env=dict(os.environ, PATH="%s:%s" % (b, os.environ["PATH"])))
    return r.stdout, s.read_text()


def test_an_image_with_several_tags_is_removed(tmp_path):
    out, left = _run(tmp_path, "sha256:aa loom-task:1\nsha256:aa loom-task/x:v1\nsha256:aa loom-x-task:v1\nsha256:bb keep:1\n")
    assert "GONE" in out and left == "sha256:bb keep:1\n"


def test_dry_run_touches_nothing(tmp_path):
    st = "sha256:aa a:1\nsha256:aa b:1\n"
    out, left = _run(tmp_path, st, dry=1)
    assert left == st and "[dry]" in out


def _mem(tmp_path, files):
    for p, v in files.items():
        f = tmp_path / p.lstrip("/")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(v + "\n")
    r = subprocess.run(["bash", "-c", "LOOM_CGROUP_ROOT=%s\n%s\nmem_free_pct" % (tmp_path, _func("mem_free_pct"))], capture_output=True, text=True)
    return r.stdout.strip()


def test_the_pod_limit_counts(tmp_path):
    assert _mem(tmp_path, {"/sys/fs/cgroup/memory/memory.limit_in_bytes": "1890000000000", "/sys/fs/cgroup/memory/memory.usage_in_bytes": "1889000000000"}) == "0"


def test_cgroup_v2(tmp_path):
    assert _mem(tmp_path, {"/sys/fs/cgroup/memory.max": "1000", "/sys/fs/cgroup/memory.current": "250"}) == "75"


def test_reclaimable_file_cache_is_not_usage(tmp_path):
    (tmp_path / "v1").mkdir()
    (tmp_path / "v2").mkdir()
    # 用了 900，其中 600 是文件页缓存 —— 真正占着的是 300
    assert _mem(tmp_path / "v1", {"/sys/fs/cgroup/memory/memory.limit_in_bytes": "1000", "/sys/fs/cgroup/memory/memory.usage_in_bytes": "900",
                                  "/sys/fs/cgroup/memory/memory.stat": "cache 1\ninactive_file 5\nactive_file 5\ntotal_shmem 250\ntotal_inactive_file 400\ntotal_active_file 200"}) == "70"
    assert _mem(tmp_path / "v2", {"/sys/fs/cgroup/memory.max": "1000", "/sys/fs/cgroup/memory.current": "900",
                                  "/sys/fs/cgroup/memory.stat": "anon 10\nshmem 250\ninactive_file 400\nactive_file 200"}) == "70"


def test_no_limit_means_the_filesystem_decides(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "c").mkdir()
    assert _mem(tmp_path / "a", {"/sys/fs/cgroup/memory.max": "max", "/sys/fs/cgroup/memory.current": "250"}) == "100"
    assert _mem(tmp_path / "b", {"/sys/fs/cgroup/memory/memory.limit_in_bytes": "9223372036854771712", "/sys/fs/cgroup/memory/memory.usage_in_bytes": "1"}) == "100"
    assert _mem(tmp_path / "c", {}) == "100"


def test_every_whole_image_deletion_goes_through_rm_img():
    # 第 4 条（同仓被取代的旧标签）只摘那个仓的标签，别的仓还挂着就不该整个删掉
    assert [l.strip() for l in SH.splitlines() if "act docker rmi" in l] == ['act docker rmi "$id" && n_tag=$((n_tag+1))']
