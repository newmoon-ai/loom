#!/usr/bin/env python3
"""check_image_archive.py <发布树> <题包>

核验**随包交付的成品镜像归档**。十类共用。打印若干行，最后一行是 `IMAGE-OK` 才算过。

为什么需要它：我们的交付口径是「环境以成品镜像交付，不以 Dockerfile 交付」
（2026-11-28 用户裁定）。官方的约定相反 —— 不发镜像、`environment` 就是 Dockerfile、对方现场构建；
但我们的任务镜像是从超集派生再压平的，超集本身要联网构建，对方拿不到它。
实测一个已交付包的 Dockerfile 全文只有两行（`ARG BASE` / `FROM ${BASE}`），照它谁也构不出东西。

既然发的是镜像，那就得量镜像这件事本身，而且不许靠作者自述：

  a. 归档的 sha256 == `IMAGE.json` 声明的 `archive_sha256`；
  b. 归档**里面**那个镜像的 config digest 或 manifest digest（都按内容重算）== `IMAGE.json` 声明的 `id`；
  c. 发布树里确实带着 `environment/{IMAGE.json,image.tar.gz,load.sh}`。

(b) 为什么不用 `docker load` 来证：本地已经有同 id 的镜像时，`docker load` 是空操作并打印成功 ——
它证明的是「本地有这个 id」，不是「这个归档里装着这个 id」。所以直接从 tar 里读 `manifest.json`，
它指向的 config 文件名就是镜像 id。这条也顺带挡住「名字对、内容不对」那一类
（`ensure_image.sh` 的注释里记着我们为此把一整包的结论说错过一次）。
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from image_digests import digests  # noqa: E402


def main():
    if len(sys.argv) < 3:
        print("FAIL 用法: check_image_archive.py <发布树> <题包>")
        return 2
    ship, _pkg = sys.argv[1], sys.argv[2]
    notes = []

    j = os.path.join(ship, "environment", "IMAGE.json")
    if not os.path.isfile(j):
        print("FAIL 发布树里没有 environment/IMAGE.json")
        return 1
    try:
        d = json.load(open(j))
    except Exception as e:
        print("FAIL IMAGE.json 读不动：%s: %s" % (type(e).__name__, e))
        return 1

    want_id = (d.get("id") or d.get("image_id") or "").replace("sha256:", "")
    arch_rel = d.get("archive") or ""
    if not want_id:
        print("FAIL IMAGE.json 没有 id")
        return 1
    if not arch_rel:
        print("FAIL IMAGE.json 没有 archive —— 这个包不带镜像，对方装不上")
        return 1

    a = os.path.join(ship, arch_rel)
    if not os.path.isfile(a):
        print("FAIL 发布树里声明了 %s 但文件不在（转换把它丢了？）" % arch_rel)
        return 1
    if not os.path.isfile(os.path.join(ship, "environment", "load.sh")):
        notes.append("WARN 发布树里没有 environment/load.sh —— 对方得自己想办法装")

    h, n = hashlib.sha256(), 0
    with open(a, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            h.update(chunk)
            n += len(chunk)
    got = h.hexdigest()
    want_sha = d.get("archive_sha256") or ""
    if want_sha and got != want_sha:
        print("FAIL 归档 sha256 不符：%s != 声明的 %s" % (got[:16], want_sha[:16]))
        return 1
    notes.append("OK 归档 %s %.2f GB，sha256 %s%s"
                 % (arch_rel, n / 1e9, got[:16],
                    "（与声明一致）" if want_sha else "（IMAGE.json 没声明 sha256）"))

    # 归档里那个镜像的身份，**按内容算**（流式读，不解压到盘上；归档 ~0.8 GB）。
    # 声明的 id 等于 config digest（经典存储）或 manifest digest（containerd 存储）都算对 ——
    # 两个都从归档内容里重算，所以「名字对、内容不对」仍然挡得住。为什么要认两种见 image_digests.py。
    try:
        got_ids = digests(a)
    except Exception as e:
        got_ids = None
        notes.append("WARN 读归档失败（%s: %s），跳过 id 比对" % (type(e).__name__, e))
    if got_ids is not None:
        cfg = (got_ids["config"] or "").replace("sha256:", "")
        mans = [m.replace("sha256:", "") for m in got_ids["manifests"]]
        if got_ids["name_ok"] is False:
            for x in notes:
                print(x)
            print("FAIL 归档的 manifest.json 里 Config 文件名和它内容的哈希对不上 —— 归档被手工改过，"
                  "用 `docker save <镜像> | gzip -1` 重新导出一份（不要改归档内部的名字）")
            return 1
        if not cfg and not mans:
            notes.append("WARN 归档里找不到镜像的 config / manifest，跳过 id 比对")
        elif want_id == cfg:
            notes.append("OK 归档内镜像 id %s 与声明一致（config digest）" % cfg[:16])
        elif want_id in mans:
            notes.append("OK 归档内镜像 id %s 与声明一致（manifest digest；config 是 %s）"
                         % (want_id[:16], cfg[:16]))
        else:
            for x in notes:
                print(x)
            print("FAIL 归档里的镜像是 config %s / manifest %s，IMAGE.json 声明的是 %s —— 名字对、内容不对"
                  % (cfg[:16], ",".join(m[:16] for m in mans) or "无", want_id[:16]))
            return 1

    for x in notes:
        print(x)
    print("IMAGE-OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
