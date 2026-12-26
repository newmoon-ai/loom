#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""image_digests.py <归档.tar.gz>   一个 `docker save` 归档里那个镜像的身份，**按内容算，不按文件名信**。

    config <sha256:…>      经典镜像存储里的镜像 id
    manifest <sha256:…>    containerd 镜像存储里的镜像 id（Docker 29 的默认）
    name-ok 1|0            manifest.json 里 Config 的文件名是否等于它内容的哈希

为什么要两个：同一个归档，在经典存储里 `docker image inspect .Id` 给 config digest，
在 containerd 存储里给 manifest digest。`IMAGE.json` 记的是**派生那台机器**上的 `.Id`，
所以两种都可能出现。2026-11-30 实测：156 的 dockerd 是 containerd 存储，那台机器产出的每一个题包
`IMAGE.json.id` 都是 manifest digest，而交付门只拿 config digest 去比 ——
**一个没有问题的题包必然报「名字对、内容不对」**。09/git__git 的作者为了过这道假 FAIL，
把归档里 Config 的文件名改成了 manifest digest（`name-ok 0` 就是认这种改动的）。
"""
import gzip
import hashlib
import json
import os
import sys
import tarfile

SMALL = 4 << 20


def digests(path):
    """返回 {"config": "sha256:…"|None, "manifests": ["sha256:…"], "name_ok": bool|None}。"""
    opener = gzip.open if path.endswith(".gz") else open
    small = {}
    with opener(path, "rb") as raw, tarfile.open(fileobj=raw, mode="r|") as tf:
        for m in tf:
            if not m.isfile() or m.size > SMALL:
                continue            # 层不看；config / manifest / index 都只有几 KB
            small[m.name.lstrip("./")] = tf.extractfile(m).read()
    out = {"config": None, "manifests": [], "name_ok": None}

    def _json(name):
        try:
            return json.loads(small[name])
        except (KeyError, ValueError):
            return None

    man = _json("manifest.json")
    if man and man[0].get("Config"):
        name = man[0]["Config"].lstrip("./")
        data = small.get(name)
        if data is not None:
            h = hashlib.sha256(data).hexdigest()
            out["config"] = "sha256:" + h
            stem = os.path.basename(name)
            stem = stem[:-5] if stem.endswith(".json") else stem
            out["name_ok"] = (stem == h)
    idx = _json("index.json") or {}
    for e in idx.get("manifests", []):
        d = str(e.get("digest", "")).replace("sha256:", "")
        blob = small.get("blobs/sha256/" + d)
        if not d or blob is None or hashlib.sha256(blob).hexdigest() != d:
            continue                # 内容哈希对不上的 manifest 不算数
        try:
            c = json.loads(blob).get("config", {}).get("digest")
        except ValueError:
            continue
        if out["config"] is None or c == out["config"] or ("blobs/sha256/" + str(c).replace("sha256:", "")) in small:
            out["manifests"].append("sha256:" + d)
            if out["config"] is None or out["name_ok"] is False:
                # manifest 指向的那个 config 才是真身（Config 文件名被改过时，以它为准）
                data = small.get("blobs/sha256/" + str(c).replace("sha256:", ""))
                if data is not None:
                    out["config"] = "sha256:" + hashlib.sha256(data).hexdigest()
    return out


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("用法: image_digests.py <归档.tar.gz>\n")
        return 2
    d = digests(sys.argv[1])
    if d["config"]:
        print("config", d["config"])
    for m in d["manifests"]:
        print("manifest", m)
    if d["name_ok"] is not None:
        print("name-ok", int(d["name_ok"]))
    return 0 if (d["config"] or d["manifests"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
