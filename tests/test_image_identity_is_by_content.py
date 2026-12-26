"""归档里的镜像身份按**内容**认：config digest 和 manifest digest 都算对，改过名字的归档不算。

2026-11-30 实测（156，containerd 镜像存储）：`docker image inspect .Id` 给 manifest digest，
`IMAGE.json.id` 记的就是它，而交付门只拿归档 manifest.json 里的 config digest 去比 ——
那台机器产出的**每一个**题包都会在交付门报「名字对、内容不对」。
09/rust-lang__cargo（id 27e8…、config b96c…、manifest 27e8…）就是这个形状。
09/git__git 的作者为了过这道假 FAIL，把归档里 Config 的文件名改成了 manifest digest。
"""
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "core", "tools")
sys.path.insert(0, TOOLS)
from image_digests import digests  # noqa: E402


def _archive(path, *, oci=True, forge_name=None):
    """造一个 docker save 归档，返回 (config digest, manifest digest)。"""
    layer = b"x" * 1000
    cfg = json.dumps({"architecture": "amd64", "rootfs": {"type": "layers", "diff_ids": []}}).encode()
    ch = hashlib.sha256(cfg).hexdigest()
    lh = hashlib.sha256(layer).hexdigest()
    mani = json.dumps({"schemaVersion": 2, "config": {"digest": "sha256:" + ch, "size": len(cfg)},
                       "layers": [{"digest": "sha256:" + lh, "size": len(layer)}]}).encode()
    mh = hashlib.sha256(mani).hexdigest()
    files = {"blobs/sha256/" + ch: cfg, "blobs/sha256/" + lh: layer}
    if oci:
        files["blobs/sha256/" + mh] = mani
        files["index.json"] = json.dumps({"manifests": [{"digest": "sha256:" + mh}]}).encode()
    cname = "blobs/sha256/" + ch
    if forge_name:
        cname = "blobs/sha256/%s.json" % (mh if forge_name == "manifest" else forge_name)
        files[cname] = cfg
    files["manifest.json"] = json.dumps([{"Config": cname, "RepoTags": [], "Layers": ["blobs/sha256/" + lh]}]).encode()
    with gzip.open(path, "wb") as raw, tarfile.open(fileobj=raw, mode="w") as t:
        for n, data in files.items():
            ti = tarfile.TarInfo(n)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return "sha256:" + ch, "sha256:" + mh


def _check(tmp_path, want, **kw):
    ship = tmp_path / "ship" / "environment"
    ship.mkdir(parents=True)
    arch = ship / "image.tar.gz"
    cfg, man = _archive(str(arch), **kw)
    want = {"config": cfg, "manifest": man}.get(want, want)
    (ship / "IMAGE.json").write_text(json.dumps({
        "id": want, "archive": "environment/image.tar.gz",
        "archive_sha256": hashlib.sha256(arch.read_bytes()).hexdigest()}))
    (ship / "load.sh").write_text("#!/bin/bash\n")
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "check_image_archive.py"),
                        str(tmp_path / "ship"), "-"], capture_output=True, text=True)
    return r.returncode, r.stdout


def test_config_digest_is_accepted(tmp_path):
    rc, out = _check(tmp_path, "config")
    assert rc == 0 and out.strip().endswith("IMAGE-OK"), out


def test_manifest_digest_is_accepted(tmp_path):
    """containerd 存储的机器产出的就是这个形状 —— 原先必然假 FAIL。"""
    rc, out = _check(tmp_path, "manifest")
    assert rc == 0 and out.strip().endswith("IMAGE-OK"), out


def test_a_different_image_is_still_refused(tmp_path):
    rc, out = _check(tmp_path, "sha256:" + "0" * 64)
    assert rc == 1 and "名字对、内容不对" in out, out


def test_a_renamed_config_is_refused(tmp_path):
    """把 Config 文件名改成 manifest digest（09/git__git 做过）：认内容，不认名字。"""
    rc, out = _check(tmp_path, "manifest", forge_name="manifest")
    assert rc == 1 and "手工改过" in out, out


def test_classic_archive_without_an_index_still_works(tmp_path):
    rc, out = _check(tmp_path, "config", oci=False)
    assert rc == 0, out


def test_digests_come_from_content_not_from_names(tmp_path):
    p = str(tmp_path / "a.tar.gz")
    cfg, man = _archive(p, forge_name="f" * 64)
    d = digests(p)
    assert d["name_ok"] is False
    assert d["config"] == cfg and d["manifests"] == [man]
