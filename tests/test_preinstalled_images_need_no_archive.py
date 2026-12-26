"""镜像已经在本地时，`load_superset.sh` 不该再要求归档。

归档只是**产出 `loom-src/<仓>:v1` 这个标签的一种手段**，不是前提。

2026-11-29 实测（接一批预先装好环境镜像的料源）：那批镜像已经在本地 docker 里
（料源自己的仓库名和标签，单个 1.88–34.6 GB），只需要 `docker tag` 成
`loom-src/<仓>:v1`，**根本没有 `image.tar.gz`**。
而原来 `TAR=$(ls ...)` 后面紧跟一句 `[ -n "$TAR" ] || exit 2`，排在
「标签存在吗」的判断**之前** —— 于是任何预先装好镜像的料源都用不了这套引擎，
偏偏 `make_brief.py` 生成的 BRIEF 里写着让作者跑这个脚本（实测那份 BRIEF
的「载入」一行就是 `bash $CODE/tools/load_superset.sh apache__flink`）。

钉两件：本地已有就直接成功退出；都没有时错误信息要把两种缺失都说清楚
（否则作者看到「no superset archive」会去找一个本来就不存在的 tar）。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = open(os.path.join(ROOT, "core", "tools", "load_superset.sh"), encoding="utf-8").read()


def test_the_local_tag_is_checked_before_the_archive():
    i_tag = BODY.find('if docker image inspect "$TAG" >/dev/null 2>&1; then')
    i_tar = BODY.find('TAR=$(ls "$P"/superset/')
    assert i_tag > 0, "没有「本地已有这个标签就直接用」这一支"
    assert i_tar > 0
    assert i_tag < i_tar, "标签检查排在找归档之后 —— 预装镜像的料源会在找不到 tar 时就被拒"


def test_that_branch_exits_successfully():
    i = BODY.find('if docker image inspect "$TAG" >/dev/null 2>&1; then')
    blk = BODY[i:BODY.find("\nfi\n", i)]
    assert "exit 0" in blk, "这一支没有成功退出 —— 会继续往下走到找归档那一步"
    assert "$TAG" in blk, "这一支没有把用的是哪个标签打出来"


def test_the_failure_message_mentions_both_misses():
    m = re.search(r'no superset archive for \$RID[^\n]*', BODY)
    assert m, "找不到归档缺失的报错"
    assert "$TAG" in m.group(0), \
        "报错只说没有归档，没说本地也没有这个标签 —— 作者会去找一个本来就不存在的 tar"


def test_the_archive_path_still_works():
    """预装那条路加进来之后，原来的「载入归档再打标签」不能被改坏。"""
    assert "docker load -q -i" in BODY, "载入归档那条路没了"
    assert 'docker tag "$CFG" "$TAG"' in BODY, "载入之后不再打标签了"
    assert "flock 9" in BODY, "并发锁没了 —— 这个脚本会被多条线同时调"
