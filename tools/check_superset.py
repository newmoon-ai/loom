#!/usr/bin/env python3
"""check_superset.py <池根>/<repo_id>            盘上的交付形状
check_superset.py --image <镜像 id 或 tag>       镜像里的八条

超集镜像的验收闸门（契约见 docs/SUPERSET-CONTRACT.md）。产原料的那条线交付前自己跑一遍：
这里的每一条，都是 Loom 的作者在第一轮里会直接撞上的东西，现在撞在闸门上比撞在一条跑了半天的线上便宜。

逐条 PASS / FAIL / WARN，最后一行 OVERALL。退出码：0 全过，1 有 FAIL。
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tarfile

bad, warn = [], []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        bad.append(msg)
    return cond


def note(cond, msg):
    print(("PASS " if cond else "WARN ") + msg)
    if not cond:
        warn.append(msg)


def sh(*a, timeout=300):
    try:
        return subprocess.run(list(a), capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return subprocess.CompletedProcess(a, 127, "", str(e))


# ---------------- 盘上的形状 ----------------
def check_dir(d):
    rid = os.path.basename(d.rstrip("/"))
    ok(re.fullmatch(r"[A-Za-z0-9._-]+__[A-Za-z0-9._-]+", rid) is not None,
       "目录名是 <owner>__<repo>（Loom 用它当原料名和线名；got %r）" % rid)
    note(rid == rid.lower(),
         "目录名全小写（不是硬要求：Loom 打镜像 tag 时会转小写，线名也转小写；混合大小写只是容易看错）")

    tars = glob.glob(os.path.join(d, "*", "images", "sha256-*", "image.tar.gz"))
    if not ok(bool(tars), "有 images/sha256-*/image.tar.gz（docker save | gzip）"):
        return
    tar = tars[0]
    note(len(tars) == 1, "只有一份镜像归档（got %d；多份时 Loom 取第一个，顺序不保证）" % len(tars))

    archive_dir = os.path.dirname(tar)
    sealed = os.path.join(archive_dir, "sealed.json")
    if ok(os.path.exists(sealed), "有 sealed.json"):
        S = json.load(open(sealed))
        cd = S.get("config_digest") or ""
        ok(str(cd).startswith("sha256:"),
           "sealed.json.config_digest 是镜像的不可变 id（Loom 按它认原料；got %r）" % (cd or None))
        note(bool(S.get("manifest_digest")), "sealed.json 有 manifest_digest")
        note(bool(S.get("pipeline_tag")), "sealed.json 有 pipeline_tag（出问题时能回溯是哪一版产的）")
        # 目录名里的摘要应当和 config_digest 对得上
        dirsha = os.path.basename(archive_dir).replace("sha256-", "")
        note(cd.endswith(dirsha[:12]) or dirsha[:12] in cd,
             "images/sha256-<…> 的目录名和 config_digest 对得上")

    run_dir = os.path.dirname(os.path.dirname(archive_dir))
    ev = os.path.join(run_dir, "records", "evidence-bundle.tar.gz")
    if ok(os.path.isfile(ev), "有 records/evidence-bundle.tar.gz（镜像所在轮次 %r）" % os.path.basename(run_dir)):
        try:
            with tarfile.open(ev) as t:
                spec = json.load(t.extractfile("contracts/spec.json"))
            repo = spec.get("repo") or {}
            ok(bool(repo.get("url")), "contracts/spec.json 给了 repo.url")
            ok(re.fullmatch(r"[0-9a-f]{40}", str(repo.get("commit") or "")) is not None,
               "contracts/spec.json 的 repo.commit 是 40 位 hex（commit 必须钉死；got %r)" % repo.get("commit"))
            note(bool(spec.get("probes")), "contracts/spec.json 有 probes（简报里会展示当初跑过什么）")
        except Exception as e:
            ok(False, "evidence-bundle 里读不到 contracts/spec.json：%s" % e)

    inv = os.path.join(os.path.dirname(d.rstrip("/")), "inventory.json")
    if note(os.path.exists(inv), "池根有 inventory.json"):
        try:
            rows = json.load(open(inv))
            hit = [r for r in rows if r.get("repo") == rid]
            note(bool(hit), "inventory.json 里有这个仓的条目")
            if hit:
                note(hit[0].get("bytes") is not None, "条目里有 bytes（简报用它显示体积）")
        except Exception as e:
            note(False, "inventory.json 读不出来：%s" % e)


# ---------------- 镜像里的八条 ----------------
INSIDE = r'''
set -u
echo "### manifest"
python3 - <<'PY' 2>/dev/null || echo "MANIFEST_UNREADABLE"
import json
d = json.load(open("/repo2env/manifest.json"))
req = ["upstream_repo", "head_sha", "languages", "test_cmd", "test_runner", "workdir", "offline"]
print("MANIFEST_KEYS " + ",".join(k for k in req if d.get(k) not in (None, "", [], {})))
print("LANGS " + ",".join(d.get("languages") or []))
print("HEAD " + str(d.get("head_sha")))
print("WORKDIR " + str(d.get("workdir")))
print("TESTCMD " + str(d.get("test_cmd"))[:200])
off = d.get("offline") or {}
print("OFFLINE " + ",".join("%s=%s" % (k, v) for k, v in off.items() if v))
PY
echo "### repo"
W=$(python3 -c 'import json;print(json.load(open("/repo2env/manifest.json")).get("workdir") or "/workspace")' 2>/dev/null || echo /workspace)
cd "$W" 2>/dev/null && echo "CWD_OK $W" || echo "CWD_MISSING $W"
echo "GITHEAD $(git rev-parse HEAD 2>/dev/null)"
echo "GITCOMMITS $(git log --oneline 2>/dev/null | wc -l)"
echo "### solver"
id -u agent >/dev/null 2>&1 && echo "AGENT_EXISTS $(id -u agent)" || echo "AGENT_MISSING"
su -s /bin/bash agent -c "test -w '$W' && echo WRITABLE" 2>/dev/null
su -s /bin/bash agent -c "sudo -n true" 2>/dev/null && echo "SUDO_YES"
echo "### toolchain"
for t in python3 pip3 pytest go cargo rustc make gcc g++ git node npm java mvn ruby php; do
  command -v "$t" >/dev/null && printf "TOOL %s\n" "$t"
done
echo "### leaks"
# 只扫家目录与工作区，并且要求 PEM 的五个连字符：/etc 下有把 PEM 头当魔数的系统文件（ImageMagick 的 mime.xml），
# 扫 /etc 只会产生假阳性
grep -rIl -E "(-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16})" /root /home "$W" 2>/dev/null | head -5 | sed 's/^/LEAKFILE /'
getent passwd | awk -F: '$3>=1000 && $3<65534 {print "USER "$1" "$3}'
'''


def check_image(img):
    ins = sh("docker", "image", "inspect", img, "--format",
             "{{.Id}}|{{.Config.User}}|{{.Config.WorkingDir}}|{{len .RootFS.Layers}}|{{.Size}}")
    if not ok(ins.returncode == 0, "镜像在本地（%s）" % img):
        print("\nOVERALL FAIL（镜像不在本地，先 docker load）")
        sys.exit(1)
    iid, user, wd, layers, size = ins.stdout.strip().split("|")
    print("note  id=%s workdir=%s user=%s layers=%s size=%.1f GB"
          % (iid[:19], wd, user or "root", layers, int(size) / 1e9))
    ok(iid.startswith("sha256:"), "镜像 id 是不可变摘要")

    r = sh("docker", "run", "--rm", "--network", "none", "--entrypoint", "bash", img, "-lc", INSIDE, timeout=600)
    out = r.stdout or ""
    if "MANIFEST_UNREADABLE" in out or "MANIFEST_KEYS" not in out:
        ok(False, "/repo2env/manifest.json 存在且是合法 JSON")
    else:
        keys = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("MANIFEST_KEYS")), "")
        need = ["upstream_repo", "head_sha", "languages", "test_cmd", "test_runner", "workdir", "offline"]
        have = keys.split(",") if keys else []
        for k in need:
            ok(k in have, "manifest 有 %s" % k)
        off = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("OFFLINE")), "")
        note(bool(off), "manifest.offline 声明了依赖缓存位置（%s）" % (off or "空 —— 断网下大概装不起来"))

    ok("CWD_OK" in out, "manifest.workdir 指的目录在镜像里存在")
    head = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("GITHEAD")), "")
    mhead = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("HEAD")), "")
    ncommit = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("GITCOMMITS")), "0")
    ok(bool(head), "工作区是 git 仓库")
    ok(head[:12] == mhead[:12] if head and mhead else False,
       "git HEAD == manifest.head_sha（commit 钉死；%s vs %s）" % (head[:12] or "?", mhead[:12] or "?"))
    ok(int(ncommit or 0) > 1, "带完整上游 git 历史（%s 个提交；缺陷修复/重构/迁移要用它）" % ncommit)

    ok("AGENT_EXISTS" in out, "存在非 root 的解题者账号 agent")
    ok("WRITABLE" in out, "工作区对 agent 可写（写不进去就没法答题）")
    if "SUDO_YES" in out:
        note(False, "**超集里的 agent 能免密 sudo 拿到 root**（实测 `sudo -n id` → uid=0）。"
                    "超集是构建环境，这里不算 FAIL —— 但它意味着「解题者非 root」这条红线"
                    "**不能靠继承**：派生任务镜像时必须显式去掉 sudo 或那条 NOPASSWD 规则，"
                    "共用的 leakscan 会在任务镜像上卡这一条")
    else:
        ok(True, "agent 没有免密 sudo")

    tools = [l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("TOOL ")]
    langs = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("LANGS")), "")
    need_by_lang = {"python": ["python3"], "rust": ["cargo"], "go": ["go"], "c": ["gcc"], "cpp": ["g++"],
                    "javascript": ["node"], "typescript": ["node"], "java": ["java"], "ruby": ["ruby"],
                    "php": ["php"]}
    for lg in [x.strip().lower() for x in langs.split(",") if x.strip()]:
        for t in need_by_lang.get(lg, []):
            ok(t in tools, "languages 里有 %s，镜像里就要有 %s" % (lg, t))
    note("git" in tools, "镜像里有 git")
    print("note  工具链：%s" % " ".join(tools))

    hits = [l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("LEAKFILE ")]
    ok(not hits, "家目录与工作区里没有私钥/凭据文件%s" % ("；扫到：%s" % ", ".join(hits[:3]) if hits else ""))
    users = [l for l in out.splitlines() if l.startswith("USER ")]
    note(len(users) <= 3, "普通账号不多（%s）" % ", ".join(u.split(" ", 1)[1] for u in users))

    tc = next((l.split(" ", 1)[1] for l in out.splitlines() if l.startswith("TESTCMD")), "")
    print("note  manifest.test_cmd = %s" % (tc or "（空）"))
    note(bool(tc), "manifest 给了 test_cmd（作者第一轮就靠它判断能不能出题）")
    print("note  断网下 test_cmd 能不能跑通，这里不跑（可能几十分钟）；"
          "交付前请自己跑一次：docker run --network none … bash -lc '<test_cmd>'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", nargs="?", default="")
    ap.add_argument("--image", default="")
    a = ap.parse_args()
    if a.image:
        check_image(a.image)
    elif a.target:
        check_dir(os.path.abspath(a.target))
    else:
        print(__doc__)
        return 2
    print()
    if bad:
        print("OVERALL FAIL（%d 条）%s" % (len(bad), "，另有 %d 条 WARN" % len(warn) if warn else ""))
        return 1
    print("OVERALL PASS%s" % ("（%d 条 WARN）" % len(warn) if warn else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
