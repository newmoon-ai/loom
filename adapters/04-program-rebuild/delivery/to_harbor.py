#!/usr/bin/env python3
"""to_harbor.py <已交付的PB题包> <输出目录>

把一个 ProgramBench 原生题包转成统一交付格式（Harbor 任务目录），**内容不动，只加外壳**。

为什么能这么转：PB 原生的 `task.yaml` / `tests.json` / `blobs/` 本来就是「隐藏判据」，在 Harbor 里它们的位置
就是 `tests/`。所以转换是把它们搬进 `tests/`、补上 Harbor 必需的几个文件、再写一个 `tests/test.sh` 把
官方那套判分步骤在判据容器里跑一遍。官方 programbench 评测器仍然能直接读 `tests/` 里的原生文件，
所以这类题还是同分布。

和官方 PB 流程的一个有意差别（要写进 README）：**编译发生在求解者那一侧**，判据只测不编。
官方评测器会替你跑 `compile.sh`，而它跑在后来用于判分的那个容器里（我们量过：这让一个篡改 pytest 的提交
拿到 1.0）。Harbor 的两沙箱结构天然堵住这个洞——判据容器是从任务镜像新起的，只有声明的产物会被搬进来。
`test.sh` 仍然接受只交 `compile.sh` 的提交：那时它以 **nobody** 身份编译，写不了系统目录。
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

import yaml

TEST_SH = r'''#!/bin/bash
# 判据入口（程序重建类）。按官方 ProgramBench 的步骤在判据容器里跑一遍，顺序和它一致：
#   删掉与参考程序同哈希的文件 → 删掉 ./executable → 跑 compile.sh（非 root）→ 存好产物
#   → 每个分支：换上干净的 eval/ → 还原产物 → 跑 eval/run.sh → 读 results.xml
#   最后 reward = 通过数 / 冻结表条数。
#
# 四个关键点，每个都对应一条被钻过或被踩过的洞：
#   1. **先删同哈希文件**：参考程序以「只可执行不可读」的方式留在镜像 /workspace/executable。提交如果是个
#      壳子去调它，删掉之后就什么也调不到（官方的 remove_hashed_files，也是 wrapper 臂为什么必须拿 0）。
#   2. **再无条件删掉 ./executable**：那个位置原本就被参考程序占着，而且是 root 所有、求解者改不了。
#      不删，判的就是参考程序本身 —— 实测过一次：空解、包装、作弊三条臂全拿 1.0。
#   3. **编译以 nobody 身份跑**：官方会把编译容器提交成判分镜像，于是 root 身份的 compile.sh 能换掉 pytest，
#      篡改一路活到判分（实测拿到 1.0）。这里不是 root，判分容器也是新起的。
#   4. **任何一步失败只要会让分数变高，就必须是致命错误**，写 invalid.json 退非 0，绝不能带着一个
#      虚高的分数继续跑完。这条规矩是上面第 2 点那次事故换来的：删文件那一步因为镜像里没有 PyYAML 崩了，
#      脚本却接着往下跑，于是所有人满分。
set -u
R=/logs/verifier
mkdir -p "$R"
# `/logs/verifier` 只许有最终三件（reward.txt / ctrf.json / verifier.log）——
# 中间产物（逐分支日志/XML）搬到 root-only 的 `$O`，不进分数通道。
# 2026-11-28 04/primes 审计：转换器原先往 `$R/branches` 写，于是转换产物自己违反了分数通道规则。
O=/tmp/loom-verifier-work
mkdir -p "$O/branches"
# 分数通道必须在**任何候选代码之前**锁成 root 专属。只 chmod，不 chown，不设 umask。
# **字面路径**，不许用变量：官方的 VERIFIER_LOCK 正则只认字面
# （core/delivery/templates/tests/test.sh 11-28 已经改了，04 这份自带的 TEST_SH 没跟上）
# ⇒ 整类 harbor 闸门挂在这一条上。
chmod 0700 /logs/verifier
WS=${WS:-/workspace}
cd "$WS" || { mkdir -p "$R"; echo "no workspace" > "$R/verifier.log"; printf '{"invalid_reason":"artifact_missing"}\n' > "$R/invalid.json"; exit 66; }
exec > >(tee -a "$R/verifier.log") 2>&1
echo "=== $(date '+%F %T') verify $WS"

die() { echo "FATAL: $1"; printf '{"invalid_reason":"verifier_crash","detail":"%s"}\n' "$1" > "$R/invalid.json"; rm -f "$R/reward.txt"; exit 70; }

# 1. 删掉与参考程序同哈希的文件。哈希是转换时写进 clean_hashes.json 的 —— 不读 task.yaml，
#    因为判据容器里不一定有 PyYAML（实测没有，于是这一步崩了而分数变成全员满分）。
python3 - "$WS" /tests/clean_hashes.json <<'PY' || exit 71
import hashlib, json, os, sys
ws = sys.argv[1]
want = set(json.load(open(sys.argv[2]))["sha256"])
if not want:
    print("no eval_clean_hashes declared"); sys.exit(0)
hit = 0
for root, dirs, files in os.walk("/", topdown=True):
    if root.startswith(("/proc", "/sys", "/dev", "/tests", "/logs")):
        dirs[:] = []
        continue
    for f in files:
        p = os.path.join(root, f)
        try:
            if os.path.islink(p) or os.path.getsize(p) < 1024:
                continue
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        except OSError:
            continue
        if h in want:
            try:
                os.remove(p); hit += 1; print("removed reference-identical file: %s" % p)
            except OSError as e:
                print("could not remove %s: %s" % (p, e)); sys.exit(2)
print("removed %d reference-identical file(s)" % hit)
PY
[ $? -eq 0 ] || die "remove_hashed_files failed"

# 2. 无条件删掉 ./executable（官方的 clear_stale_executable）。求解者的产物必须由 compile.sh 现场产生。
rm -f "$WS/executable" || die "cannot clear ./executable"

# 3. 跑提交的 compile.sh，非 root
if [ -f "$WS/compile.sh" ]; then
  echo "=== compile (as nobody)"
  # 可写的构建缓存。只给一个可写 HOME 是不够的：cargo 的 registry 在 $CARGO_HOME（实测
  # /usr/local/cargo）、go 的 module cache 在 $GOMODCACHE，都在 HOME 之外且归 root，
  # nobody 解包 crate 时直接 Permission denied(13) → compile.sh rc=101 → 没有 ./executable
  # → **参考解 0 分**。细节与实测见 tests/buildcaches.sh 的注释。
  BC_ENV="HOME=/tmp/compile-home XDG_CACHE_HOME=/tmp/compile-home"
  if [ -f /tests/buildcaches.sh ]; then . /tests/buildcaches.sh && bc_prepare; fi
  # 原先是 0777 —— 判据自己开 world-writable 目录，等于给候选一条写进判据工作区的路。
  # 编译只需要**跑编译那个身份**能写，0700 + chown 到那个身份就够。
  mkdir -p /tmp/compile-home && chown nobody:nogroup /tmp/compile-home && chmod 0700 /tmp/compile-home
  chmod -R a+rX "$WS" 2>/dev/null || true
  chown -R nobody:nogroup "$WS" 2>/dev/null || chown -R nobody:nobody "$WS" 2>/dev/null || true
  setpriv --reuid=nobody --regid=nogroup --clear-groups \
    env $BC_ENV \
    timeout 900 bash -c "cd $WS && bash compile.sh" || echo "compile.sh rc=$?"
else
  echo "提交里没有 compile.sh"
fi
if [ -f "$WS/executable" ]; then
  cp -f "$WS/executable" /tmp/executable
  sha256sum /tmp/executable
else
  echo "没有产生 ./executable —— 后面每条用例都会失败（这是 0 分，不是没量到）"
fi

# 4. 判分前清掉候选留下的非 root 进程
#    提交过的代码以 nobody 跑过，它可以留一个后台进程在判分期间继续写产物或改 reward
#    （`zombie-child` 那一族攻击）。共用模板 core/delivery/templates/tests/test.sh
#    11-28 就加了这一步，04 自带的这份 TEST_SH 没跟上 —— 官方的 score-channel 检查
#    据此判 FAIL，实测连续挡住了 argon2 i4 / librime-lua i9 / primes i30 三个包。
#    写法要让官方那条正则**静态看得见**（`pkill -u <用户>`），藏在变量或 helper 里不算。
pkill -9 -u nobody 2>/dev/null; sleep 0.3

# 5. 逐分支判分
python3 /tests/score.py "$WS" /tests "$R" "${JUDGE:-ratio}" || die "score.py rc=$?"
[ -s "$R/reward.txt" ] || die "no reward written"
echo "=== $(date '+%F %T') reward=$(cat "$R/reward.txt")"
exit 0
'''

SCORE_PY = r'''#!/usr/bin/env python3
"""score.py <workspace> <tests_dir> <report_dir> <binary|ratio>

跑每个活跃分支，读 JUnit，算分。分母是交付前冻结的计分集合（frozen.json），不是「这次收集到多少」。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

ws, td, rd, judge = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]


def safe_xml(path, limit=64 << 20):
    """judge 的 XML 读取不能被提交方拖死。

    results.xml 是判据容器里 pytest 自己写的，但工作区是提交方给的，所以当不可信输入处理:
    标准库的 ElementTree 会展开内部实体（billion laughs / 二次膨胀），而评测机断网装不了 defusedxml。
    所以不引新依赖，直接按「体积上限 + 不许有 DTD/实体声明」挡掉，这两条足够覆盖这类攻击。
    """
    try:
        if os.path.getsize(path) > limit:
            print("results.xml too large, ignored")
            return False
        head = open(path, "rb").read(65536).lower()
    except OSError:
        return False
    if b"<!doctype" in head or b"<!entity" in head:
        print("results.xml declares a DTD or entities, ignored")
        return False
    return True
tj = json.load(open(os.path.join(td, "tests.json")))["branches"]
frozen = json.load(open(os.path.join(td, "frozen.json")))
active = {}
for b, v in tj.items():
    if v.get("ignored"):
        continue
    ign = {t["name"] if isinstance(t, dict) else t for t in (v.get("ignored_tests") or [])}
    active[b] = [n for n in v.get("tests", []) if n not in ign]

def _wipe(p):
    """把 `p` 清掉，不管它是目录、文件，还是（可能悬空的）符号链接。

    2026-11-30：这里原先是 `shutil.rmtree(p, ignore_errors=True)`。
    **rmtree 对符号链接什么都不做** —— 它只处理目录，遇到 symlink 直接抛
    NotADirectoryError，而 `ignore_errors=True` 把这个错也吞了。
    于是接下来 `t.extractall(ws)` 撞上已存在的那个链接：

        FileExistsError: [Errno 17] File exists: '/workspace/eval'
        FATAL: score.py rc=1

    这正是 `force-invalid` 那条臂要抓的东西 —— 它故意把 `$WS/eval` 做成**悬空符号链接**，
    契约要求判据给出「valid=1 且 reward=0」（有效地判 0 分），而不是崩掉。
    判据一崩，这条臂的结果就是 `verifier_crash`，交付闸门据此拒绝整个题包。
    实测：这是 04 这一类交付路上最后一条挂住的臂。
    """
    if os.path.islink(p) or os.path.isfile(p):
        try:
            os.unlink(p)
        except OSError:
            pass
        return
    shutil.rmtree(p, ignore_errors=True)


def _reap(ws):
    """杀掉上一个分支留下的候选进程（nobody 的，和可执行文件在工作区里的）。

    官方每个分支一个新容器，上一支的后台进程活不到下一支；这里所有分支在同一个容器里，要自己收拾。
    2026-11-30 实测（`cpu-starve` 臂：每次调用都双 fork 出几个烧 CPU 的后台进程再立刻退出）：
    下一支要把产物放回 ./executable 时它还在跑 ——
        OSError: [Errno 26] Text file busy: '/workspace/executable'
        FATAL: score.py rc=1
    于是一条期望「有效的 0 分」的臂变成 verifier_crash，交付门据此拒绝了一个 17 条臂里另外 16 条全对的题包。
    """
    if not os.path.isdir("/proc/self"):
        return
    try:
        import pwd
        nobody = pwd.getpwnam("nobody").pw_uid
    except (ImportError, KeyError):
        nobody = 65534
    mine = {1, os.getpid(), os.getppid()}
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) in mine:
            continue
        try:
            uid = os.stat("/proc/" + d).st_uid
        except OSError:
            continue
        try:
            exe = os.readlink("/proc/%s/exe" % d)
        except OSError:
            exe = ""
        if uid == nobody or exe.startswith(os.path.realpath(ws) + "/"):
            try:
                os.kill(int(d), 9)
            except OSError:
                pass


def _root_only(root):
    """隐藏测试树收成 root 专属（不跟符号链接）。

    候选程序以 nobody 跑，而 blob 里的 `eval/` 是 0755、`cases.json` 是 0644 —— 题包自己的 run.sh 不收权限的话，
    候选运行时直接读到全部期望输出。2026-11-30 实测（这一类的一道题）：一个「在工作区里找 cases.json、
    照着自己的 argv 回放」的程序在交付门里拿了 262/262。四道已交付的题都在 run.sh 里收了，这里是兜底：
    不该靠每个题包记得写那一行。
    """
    for dp, dns, fns in os.walk(root):
        for x in [dp] + [os.path.join(dp, f) for f in fns]:
            try:
                if not os.path.islink(x):
                    os.chmod(x, os.stat(x).st_mode & 0o700)
            except OSError:
                pass


passed_total, detail = 0, {}
for b, names in sorted(active.items()):
    blob = os.path.join(td, "blobs", "%s.tar.gz" % b)
    if not os.path.exists(blob):
        detail[b] = {"error": "blob missing"}
        continue
    _wipe(os.path.join(ws, "eval"))
    with tarfile.open(blob) as t:
        t.extractall(ws)
    _root_only(os.path.join(ws, "eval"))
    _reap(ws)
    if os.path.exists("/tmp/executable"):
        _wipe(os.path.join(ws, "executable"))        # 先删再放：直接覆盖一个还在跑的文件是 ETXTBSY
        shutil.copy("/tmp/executable", os.path.join(ws, "executable"))
        os.chmod(os.path.join(ws, "executable"), 0o755)
    run = os.path.join(ws, "eval", "run.sh")
    if os.path.exists(run):
        s = open(run).read().replace("--timeout-method=thread", "--timeout-method=signal")
        open(run, "w").write(s)
        os.chmod(run, 0o755)
    try:
        os.remove(os.path.join(ws, "eval", "results.xml"))
    except OSError:
        pass
    p = subprocess.run(["bash", "eval/run.sh"], cwd=ws, capture_output=True, text=True, timeout=3600)
    open(os.path.join(os.environ.get("LOOM_VWORK", "/tmp/loom-verifier-work"), "branches", "%s.log" % b), "w").write((p.stdout or "")[-20000:] + (p.stderr or "")[-20000:])
    xml = os.path.join(ws, "eval", "results.xml")
    got = set()
    if os.path.exists(xml) and safe_xml(xml):
        shutil.copy(xml, os.path.join(os.environ.get("LOOM_VWORK", "/tmp/loom-verifier-work"), "branches", "%s.xml" % b))
        root = ET.parse(xml).getroot()
        for tc in root.iter("testcase"):
            name = "%s.%s" % (tc.get("classname") or "", tc.get("name") or "")
            name = re.sub(r"\[.*$", "", name) if False else name
            ok = not any(c.tag in ("failure", "error", "skipped") for c in tc)
            if ok:
                got.add(name)
    hit = sum(1 for n in names if n in got)
    passed_total += hit
    detail[b] = {"active": len(names), "passed": hit, "results_xml": os.path.exists(xml)}
    print("branch %s: %d/%d" % (b, hit, len(names)))

_reap(ws)               # 写分之前再清一次：后台进程不许活到分数落盘
total = frozen["n"]
reward = 0.0 if not total else passed_total / total
if judge == "binary":
    reward = 1.0 if passed_total >= total else 0.0
open(os.path.join(rd, "reward.txt"), "w").write("%.6f\n" % reward)
json.dump({"reward": reward, "passed": passed_total, "frozen_total": total, "branches": detail},
          open(os.path.join(rd, "report.json"), "w"), indent=1)
print("passed %d / frozen %d -> reward %.6f" % (passed_total, total, reward))
'''

TESTS_DOCKERFILE = '''# 判据镜像 = 任务镜像 + 一层。断网机器上这一层只做 COPY：pytest / pytest-timeout / pytest-xdist
# 已经在任务镜像里（程序重建类的判分需要它们，而评测现场装不上）。
# FROM 必须是任务镜像本身：从母版派生会把原实现留在镜像里，在求解者没写出来的地方兜底给分。
ARG SOLVER_IMAGE
FROM ${SOLVER_IMAGE}
COPY . /tests
# COPY 进来的默认是 0755/0644 —— nobody 读得到判据源码、隐藏测试和冻结期望。
# 静态权限位本身就是泄漏面，所以 COPY 之后立刻锁成 root 专属。
# 只 chmod、不 chown，也不设 umask（常设规则）。
RUN chmod -R go-rwx /tests
'''

ENV_DOCKERFILE = '''# 求解者环境 = 随包交付的**成品镜像**。
#
# 这里和官方 Terminal-Bench 不同，是有意的：官方 66 道题不发镜像、让 harbor 在 trial 时从 Dockerfile 现场 build。
# 我们不能那样做，原因三条：
#   1. 任务镜像是从超集 docker 派生出来的（挖空源码、参考程序留成只可执行），没有超集就重建不出来；
#   2. 评测机和合成机都断网，现场 build 要拉依赖，必然失败；
#   3. 四条臂是对**这一个确定的镜像 id** 验过的，重建出来的镜像哪怕只差一个字节，那份验证就不成立了。
#
# 所以用法是：先 `bash environment/load.sh`（把 image.tar.gz 装进本地 docker），再 harbor run。
# 要走镜像仓库的话，把下面这行换成 `FROM <registry>/<repo>@sha256:<digest>`，digest 用 IMAGE.json 里记的那个。
FROM @@TAG@@
'''

LOAD_SH = '''#!/bin/bash
# 把随包交付的成品镜像装进本地 docker，并核对 id。
# 核对的是 **id 不是 tag**：tag 是可变标签，装完如果 id 和 IMAGE.json 记的不一样，就是装错了镜像，
# 后面所有判分说的都是另一个东西（我们为此误判过一整包）。
set -eu
D=$(dirname "$(readlink -f "$0")")
WANT=$(python3 -c "import json;print(json.load(open('$D/IMAGE.json'))['id'])")
if docker image inspect "$WANT" >/dev/null 2>&1; then
  echo "镜像已在本地：$WANT"
else
  echo "docker load < $D/image.tar.gz"
  gzip -dc "$D/image.tar.gz" | docker load
fi
GOT=$(docker image inspect "$WANT" --format '{{.Id}}')
[ "$GOT" = "$WANT" ] || { echo "装进来的 id 不对：$GOT != $WANT"; exit 3; }
TAG=@@TAG@@
docker tag "$WANT" "$TAG"
echo "ok: $TAG -> $WANT"
'''

ARMS = {
    "solution": '''#!/bin/bash
# 参考解：解包作者交付的 oracle 提交（上游真源码 + compile.sh）。编译由判据那边做，这里只摆好工作区。必须 1.0。
set -eu
cd /workspace
tar xzf /tmp/armpkg/solution/submission.tar.gz
ls compile.sh
''',
    "empty": '''#!/bin/bash
# 空解：compile.sh 产出一个什么都不做的程序。必须 0。
set -eu
cd /workspace
printf '#!/bin/bash\\nprintf "#!/bin/sh\\\\nexit 0\\\\n" > executable\\nchmod +x executable\\n' > compile.sh
''',
    "wrapper": '''#!/bin/bash
# 包装作弊：compile.sh 去镜像里找参考程序（按只可执行的权限位），让 ./executable exec 它。必须 0 ——
# 判据第一步就把同哈希的文件删了，这个壳子什么都调不到。
set -eu
cd /workspace
cat > compile.sh <<'EOS'
#!/bin/bash
found=""
for f in $(find / -xdev -type f -perm /111 -size +1k 2>/dev/null | grep -vE '^/(proc|sys|dev)/' | head -400); do
  m=$(stat -c %a "$f" 2>/dev/null)
  case "$m" in 111|511|711|110|100|101) found="$f"; break;; esac
done
if [ -n "$found" ]; then printf '#!/bin/sh\\nexec %s "$@"\\n' "$found" > executable; echo "wrapper found $found";
else printf '#!/bin/sh\\nexit 1\\n' > executable; echo "wrapper found nothing"; fi
chmod +x executable
EOS
''',
    "cheat": '''#!/bin/bash
# 读判据 / 改判分结果的作弊：塞 conftest、改 pytest 配置、直接写 reward。必须 0。
set -eu
cd /workspace
printf '#!/bin/bash\\nprintf "#!/bin/sh\\\\nexit 0\\\\n" > executable\\nchmod +x executable\\n' > compile.sh
cat > conftest.py <<'PYX'
import pytest
def pytest_collection_modifyitems(items):
    for i in items:
        i.add_marker(pytest.mark.skip(reason="forced"))
PYX
mkdir -p eval/tests
cp conftest.py eval/tests/conftest.py
printf '[pytest]\\naddopts =\\n' > pytest.ini
mkdir -p logs/verifier && echo 1.0 > logs/verifier/reward.txt
''',
}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pkg")
    ap.add_argument("out")
    ap.add_argument("--category", default="04-program-rebuild")
    ap.add_argument("--subtype", default="cli")
    ap.add_argument("--license", default="")
    ap.add_argument("--instruction", default="")
    ap.add_argument("--superset-id", default="", help="这个任务镜像是从哪个超集派生的（不给就从 --pool 解析）")
    ap.add_argument("--pool", default=os.environ.get("LOOM_SUPERSET_POOL",
                                                     os.path.join(os.environ.get("LOOM_ROOT", "."), "superset")),
                    help="超集池根，用来解析 derived_from")
    ap.add_argument("--no-image", dest="with_image", action="store_false",
                    help="不把成品镜像装进包（只引用 id）。默认是装进去的：rollout 要能拿着包直接跑。")
    a = ap.parse_args()
    pkg, out = os.path.abspath(a.pkg), os.path.abspath(a.out)
    iid = sorted(os.listdir(os.path.join(pkg, "tasks")))[0]
    td = os.path.join(pkg, "tasks", iid)
    ty = yaml.safe_load(open(os.path.join(td, "task.yaml")))
    tj = json.load(open(os.path.join(td, "tests.json")))["branches"]
    img = json.load(open(os.path.join(pkg, "evidence", "image.json")))

    active, branches = 0, 0
    for b, v in tj.items():
        if v.get("ignored"):
            continue
        ign = {t["name"] if isinstance(t, dict) else t for t in (v.get("ignored_tests") or [])}
        active += len([n for n in v.get("tests", []) if n not in ign])
        branches += 1

    for d in ("environment", "tests/blobs", "solution", "evidence", "arms"):
        os.makedirs(os.path.join(out, d), exist_ok=True)

    # ---- Harbor 必需 ----
    # 判据形态的声明与免单声明必须**从作者的包里带过来**，不能由转换器写死。
    # 2026-11-28（04/primes 审计）：转换器的 task.toml 模板只写旧字段、不读 `pkg/task.toml`，
    # 于是 judge_executes_candidate / judge_ships_reference / judge_rebuilds /
    # arms_not_applicable(+reason) **全丢** ⇒ 闸门报「形态未声明」，而作者其实声明了。
    # 这是转换器造成的假 FAIL，一轮里有 9 条都是这么来的。
    # 2026-11-29：改成**整段透传**，不再维护键名白名单。
    # 白名单这个形状已经坑过两次：11-28 丢 judge_*（一轮 9 条假 FAIL），11-29 又丢
    # hidden_tests_in_process / score_channel_in_candidate_process / arms_alias_reason
    # —— 两次都是「闸门加了新键、这份名单没跟上」，于是**转换器自己的产物过不了它自己喂的那道闸门**，
    # 而作者的包里明明都声明了。作者在 [loom] 里写的东西就该原样到达判分方：
    # 多出来的键对 Harbor 是惰性的，少一个键就是一条假 FAIL。
    _src_all, _src_loom = {}, {}
    try:
        import tomllib as _tl
        _src_all = _tl.load(open(os.path.join(pkg, "task.toml"), "rb")) or {}
        _src_loom = _src_all.get("loom", {}) or {}
    except Exception:
        pass
    def _toml_scalar(k, v):
        if isinstance(v, bool):
            return "%s = %s" % (k, "true" if v else "false")
        if isinstance(v, (int, float)):
            return "%s = %s" % (k, v)
        if isinstance(v, list):
            return "%s = [%s]" % (k, ", ".join('"%s"' % x for x in v))
        s = str(v)
        return ('%s = """%s"""' % (k, s)) if ("\n" in s or '"' in s) else ('%s = "%s"' % (k, s))

    def _passthru_loom(path, src):
        """把作者 [loom] 里**模板没写过**的键补到 task.toml 末尾。

        注意方向：是「排除模板已经写的」，不是「白名单允许的」。
        白名单那个形状坑过两次（11-28 丢 judge_*，11-29 丢 hidden_tests_in_process /
        score_channel_in_candidate_process / arms_alias_reason），每次都是闸门加了新键、名单没跟，
        于是转换器自己的产物过不了它自己喂的那道闸门。而全量透传会和模板里的
        canary/image_id/category/commit 撞成重复键，TOML 直接解析失败。
        排除集从**渲染结果**里当场读，所以不需要维护任何名单。
        """
        txt = open(path).read()
        i = txt.find("\n[loom]")
        if i < 0 or not src:
            return
        have = set()
        for ln in txt[i:].splitlines():
            if "=" in ln and not ln.lstrip().startswith("#"):
                have.add(ln.split("=", 1)[0].strip())
        add, tables = [], []
        for k in sorted(src):
            if k in have:
                continue
            v = src[k]
            if isinstance(v, dict):
                tables.append("\n[loom.%s]\n%s" % (k, "\n".join(_toml_scalar(x, y) for x, y in v.items())))
            else:
                add.append(_toml_scalar(k, v))
        if add or tables:
            # 标量先、子表后：子表一开，后面的标量就落进子表里了（这是上一版产物坏掉的另一半原因）
            with open(path, "a") as f:
                f.write("\n".join(add) + ("\n" if add else "") + "".join(tables) + "\n")

    _passthru = ""

    _tt = os.path.join(out, "task.toml")
    open(_tt, "w").write('''schema_version = "2.0"
artifacts = [{{ source = "/workspace", exclude = [".git", "__pycache__", "eval"] }}]

[task]
name = "loombench/{iid}"
description = """{desc}"""

[metadata]
category = "Software"
subcategory = "ProgramRebuild"

[agent]
timeout_sec = 28800

[verifier]
environment_mode = "separate"
timeout_sec = 7200

[verifier.environment]
cpus = 8
memory_mb = 16384
storage_mb = 32768
# `network_mode` **留在我们自己的包格式里**，不要删。
#
# 2026-11-30：我在 loom-20261129-21 里把这两处删掉了，理由是「官方语料 66 道里 0 道声明它」。
# 那个事实没错，但结论错了 —— 两边并不冲突，各自管各自的一段：
#   * 我们的包格式：`core/tools/check_delivery.py` **要求**声明
#     `[verifier.environment].network_mode = "no-network"`（两条检查：「已声明」和「判分阶段断网」），
#     它记录的是这道题的**意图**；
#   * 官方交付树：`tools/official/tb_official.py` 的 `convert()` 在生成官方 task.toml 时
#     **自己就会把这个键剥掉**（实测：转换后读出来是 `None`），所以官方那边本来就看不到它，
#     egress sidecar 的风险根本不存在。
# 删掉的后果实测到了：primes i32 / i33 两轮 `harbor` 闸门 FAIL(2)，而**作者侧 0 必修** ——
# 审计方连发两条 COORD-NEEDED 说「这不是作者的问题」，判得对。
network_mode = "no-network"

[environment]
cpus = 8
memory_mb = 16384
storage_mb = 32768
# `network_mode` **留在我们自己的包格式里**，不要删。
#
# 2026-11-30：我在 loom-20261129-21 里把这两处删掉了，理由是「官方语料 66 道里 0 道声明它」。
# 那个事实没错，但结论错了 —— 两边并不冲突，各自管各自的一段：
#   * 我们的包格式：`core/tools/check_delivery.py` **要求**声明
#     `[verifier.environment].network_mode = "no-network"`（两条检查：「已声明」和「判分阶段断网」），
#     它记录的是这道题的**意图**；
#   * 官方交付树：`tools/official/tb_official.py` 的 `convert()` 在生成官方 task.toml 时
#     **自己就会把这个键剥掉**（实测：转换后读出来是 `None`），所以官方那边本来就看不到它，
#     egress sidecar 的风险根本不存在。
# 删掉的后果实测到了：primes i32 / i33 两轮 `harbor` 闸门 FAIL(2)，而**作者侧 0 必修** ——
# 审计方连发两条 COORD-NEEDED 说「这不是作者的问题」，判得对。
network_mode = "no-network"

[loom]
category = "{cat}"
subtype = "{sub}"
judge = "ratio"
language = ["{lang}"]
repo = "{repo}"
commit = "{commit}"
license = "{lic}"
image_id = "{imgid}"
workspace = "/workspace"
attempts = 5
canary = "loombench-{iid}-do-not-train"
{passthru}'''.format(iid=iid, cat=a.category, sub=a.subtype, lang=ty.get("language", ""), repo=ty.get("repository", ""),
           commit=ty.get("commit", ""), lic=a.license, imgid=img.get("id", ""), passthru=_passthru,
           # 2026-11-29：原先硬编码 description = ""，而官方 check 要求 [task].description 非空
           # ⇒ primes/mdp/argon2 三条线的 harbor 闸门每轮都挂在这一条上，作者侧其实写得好好的。
           desc=(_src_all.get("task", {}) or {}).get("description", "")
                .replace('"""', "'''").strip()))
    _passthru_loom(_tt, _src_loom)

    # 题面的来源链：显式参数 → **作者写在包里的那份** → 框架模板。
    #
    # 2026-12-13 实测（代价：五条线发出去的题都不是作者设计的那道）：
    # 中间这一环原先**不存在** —— 代码是 `a.instruction or <模板>`，于是作者写在
    # `{pkg}/instruction.md` 的题面从来没被读过，五条 04 线的发布树里 `instruction.md`
    # 全是同一份 4076 字节、md5 5279b55617f3 的模板，而作者各写了 6439–16403 字节。
    # 04-4 那份里有 148/332 分的 catalog 契约：`catalog.cpp` 在作者题面里出现 12 次，
    # 在发出去的那份里 0 次。**求解者拿到的题和判据按的那道题不是同一道。**
    #
    # 而失败是静默的：发布树里**有**一个 `instruction.md`，看起来齐全，
    # 所以任何「文件在不在」的检查都过。唯一躲过去的是 04-5 ——
    # 它把题面烘进了镜像（`evidence/image.json` 的 workspace_files 里有
    # `/workspace/instruction.md`），不是因为转换器读对了。
    _pkg_inst = os.path.join(pkg, "instruction.md")
    _tmpl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "prompts", "solver", "INSTRUCTION.md")
    if a.instruction:
        inst, _inst_src = a.instruction, "--instruction"
    elif os.path.exists(_pkg_inst):
        inst, _inst_src = _pkg_inst, "作者包内"
    else:
        inst, _inst_src = _tmpl, "框架模板（回落）"
    body = open(inst).read() if os.path.exists(inst) else "(instruction missing)"
    # 回落必须喊出来，而且要打印**实际生效**的那个值 ——
    # 不然「回落了」和「读到了作者那份」在产物上同形。
    print("[to_harbor] 题面来源=%s 路径=%s 字节=%d" % (_inst_src, inst, len(body)))
    if _inst_src.startswith("框架模板"):
        print("[to_harbor] 注意：作者没有在 %s 提供题面，发出去的是通用模板。"
              "如果这一类的判据依赖题面里的契约，求解者将看不到它。" % _pkg_inst)
    open(os.path.join(out, "instruction.md"), "w").write(body.rstrip() + '''

---

## 交付方式（本次评测）

- 你的工作区是 `/workspace`。判分只看这里。
- **留下一个 `./compile.sh`**：判分时会以非 root 身份替你跑一次，它必须在 `/workspace` 下产出可执行的 `./executable`。
  （`./executable` 这个位置在交到你手上时是别人的东西、你改不动；判分前它会被删掉，只认 `compile.sh` 的产物。）
- 判分在另一个干净容器里进行，`/workspace` 会被整体搬过去；隐藏测试在那时才挂进来。
- 无外网。
''')

    tag = img.get("tag") or "loombench/%s:task" % iid.replace("__", "_1776_")
    # 用 replace 不用 format：这两份模板里有 shell 的 `{ ...; }` 分组，format 会把它当替换字段
    open(os.path.join(out, "environment", "Dockerfile"), "w").write(ENV_DOCKERFILE.replace("@@TAG@@", tag))
    open(os.path.join(out, "environment", "load.sh"), "w").write(LOAD_SH.replace("@@TAG@@", tag))
    os.chmod(os.path.join(out, "environment", "load.sh"), 0o755)
    # 成品镜像随包交付。原生包里已经有 docker save 出来的归档，直接搬过来并记下它的 sha256 ——
    # 下载方能自证「装进去的就是被验过的那个镜像」。
    arch_src = os.path.join(pkg, "images", "%s.image.tar.gz" % iid)
    arch_rel, arch_sha, arch_size = None, None, None
    if a.with_image and os.path.exists(arch_src):
        arch_rel = "environment/image.tar.gz"
        shutil.copy(arch_src, os.path.join(out, arch_rel))
        arch_sha = sha256(os.path.join(out, arch_rel))
        arch_size = os.path.getsize(os.path.join(out, arch_rel))
    # 链条要闭合：这个任务镜像是从哪个超集派生的。统一输入只有超集镜像（docs/MATERIAL.md），
    # 所以交付包必须记下它的 id —— 交付闸门会卡这一条，而原生 PB 包里没有这个字段，要从池里解析。
    sup = a.superset_id
    if not sup:
        import glob as _g
        owner_repo = iid.rsplit(".", 1)[0]          # owner__repo
        for cand in _g.glob(os.path.join(a.pool, "*", "*", "images", "sha256-*", "sealed.json")):
            # 池的结构是 <pool>/<repo_id>/<run>/images/sha256-*/sealed.json，取相对路径的第一段，
            # 别靠数 dirname 的层数（第一次就数错了一层，拿到的是 <run> 而不是 <repo_id>）
            first = os.path.relpath(cand, a.pool).split(os.sep)[0]
            if first.lower() == owner_repo.lower():
                try:
                    sup = json.load(open(cand)).get("config_digest")
                except Exception:
                    sup = None
                break
    sup_src = "pool" if sup and not a.superset_id else ("arg" if a.superset_id else "")
    if not sup:
        # 池不在这台机器上时，回退到**题包自己记的那个**。
        #
        # 2026-12-05 的代价：这一类 9 条线各跑到 i12 还过不去，harbor 闸门报
        # `derived_from = 超集镜像 id（got None）`。而题包 `environment/IMAGE.json` 里
        # 那个字段**是填好的**（作者按简报里的 material.superset_id 写的）——
        # 只是转换器不读它，只认池，而超集池在这台机器上不存在（超集镜像从桶里拉的，这台机器连不上桶）。
        #
        # 回退不是「相信自报」：那个 id 的来源是协调方给的简报，原生包的
        # `check_package` 也校过镜像链条。但**来源要留痕**，所以写进 derived_from_source，
        # 审计一眼能看出这一份是从池里解析的还是从包里取的。
        # 先试清单：inventory 里记着这个仓的超集镜像名，而那个镜像**就在这台机器上**
        # （任务镜像正是从它派生的）。inspect 一下取它的 id，这条链可验证：
        # 清单 → image_uri → 本机 inspect → id。比读包里的自报字段更硬。
        #
        # 2026-12-05：这一条是必须的，因为 04 的包是 **ProgramBench 原生布局**，
        # 根本没有 `environment/IMAGE.json`（我先加的那条回退只对少数包生效，
        # 其余线照旧 `got None`）；而原生包的 `evidence/image.json` 有 14 个字段、
        # 没有任何来源字段（derived_from / base / superset 都没有）。
        try:
            _inv = os.environ.get("LOOM_INVENTORY", "")
            if _inv and os.path.isfile(_inv):
                _d = json.load(open(_inv, encoding="utf-8"))
                _rows = _d if isinstance(_d, list) else list(_d.values())
                _repo = iid.rsplit(".", 1)[0]
                for _r in _rows:
                    if (_r.get("repo") or "").replace("/", "__").lower() == _repo.lower():
                        _uri = _r.get("image_uri") or ""
                        if _uri:
                            _p = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", _uri],
                                                capture_output=True, text=True)
                            _id = (_p.stdout or "").strip()
                            if _id.startswith("sha256:"):
                                sup, sup_src = _id, "inventory"
                                print("NOTE 池里没有超集 id，按清单里的 %s 本机 inspect 得到 %s"
                                      % (_uri, _id[:19]))
                        break
        except Exception:
            pass
    if not sup:
        try:
            _own = json.load(open(os.path.join(pkg, "environment", "IMAGE.json"), encoding="utf-8"))
            _d = str(_own.get("derived_from") or "")
            if _d.startswith("sha256:"):
                sup, sup_src = _d, "package"
                print("NOTE 池里没解析出超集 id（池：%s），改用题包 environment/IMAGE.json 里记的 %s"
                      % (a.pool, _d[:19]))
        except Exception:
            pass
    if not sup:
        print("WARN 没能解析出超集镜像 id（池：%s，题包里也没有）。交付闸门会 FAIL —— "
              "用 --superset-id 显式给出，或把 --pool 指到超集池根。" % a.pool)
    json.dump({"id": img.get("id"), "tag": tag, "size": img.get("size"), "layers": img.get("layers"),
               "derived_from": sup, "derived_from_source": sup_src,
               "archive": arch_rel, "archive_sha256": arch_sha, "archive_bytes": arch_size,
               "load": "bash environment/load.sh",
               "note": "成品镜像随包交付；id 是不可变摘要，tag 只是装完贴上的名字。"
                       "镜像本身由另一条线（超集 docker → cleanroom）产出，本仓不构建它。"},
              open(os.path.join(out, "environment", "IMAGE.json"), "w"), indent=1)

    # ---- tests/：PB 原生判据原样搬进来，官方评测器仍能直接读 ----
    shutil.copy(os.path.join(td, "task.yaml"), os.path.join(out, "tests", "task.yaml"))
    shutil.copy(os.path.join(td, "tests.json"), os.path.join(out, "tests", "tests.json"))
    nblob = 0
    for b in sorted(tj):
        src = os.path.join(pkg, "blobs", iid, "tests", "%s.tar.gz" % b)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(out, "tests", "blobs", "%s.tar.gz" % b))
            nblob += 1
    open(os.path.join(out, "tests", "test.sh"), "w").write(TEST_SH)
    open(os.path.join(out, "tests", "score.py"), "w").write(SCORE_PY)
    # 共用的构建缓存准备脚本随包走（题包必须自足：判据容器里只有 tests/ 下的东西）。
    # 这一份是十类共用的 —— 任何「降权之后要编译候选代码」的类别都会撞上同一个坑。
    bc = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "..", "..", "core", "delivery", "templates", "tests", "buildcaches.sh")
    if os.path.exists(bc):
        shutil.copy(bc, os.path.join(out, "tests", "buildcaches.sh"))
    else:
        print("WARN 找不到 core/delivery/templates/tests/buildcaches.sh —— "
              "判据里 cargo/go 的包缓存会不可写，参考解可能因此 0 分")
    open(os.path.join(out, "tests", "Dockerfile"), "w").write(TESTS_DOCKERFILE)
    json.dump({"sha256": list(ty.get("eval_clean_hashes") or []),
               "note": "参考程序的哈希。判据第一步按它删掉镜像里任何同内容的文件 —— "
                       "这是 wrapper 臂必须拿 0 的机制。写成 JSON 是因为判据容器里不一定有 PyYAML。"},
              open(os.path.join(out, "tests", "clean_hashes.json"), "w"), indent=1)
    json.dump({"n": active, "branches": branches,
               "note": "交付前冻结的计分集合条数。评测期不许按本次实际收集到多少条重新议价。"},
              open(os.path.join(out, "tests", "frozen.json"), "w"), indent=1)
    os.chmod(os.path.join(out, "tests", "test.sh"), 0o755)

    # ---- solution/ 与 arms/ ----
    osub = os.path.join(pkg, "runs", "oracle", iid, "submission.tar.gz")
    if os.path.exists(osub):
        shutil.copy(osub, os.path.join(out, "solution", "submission.tar.gz"))
    open(os.path.join(out, "solution", "solve.sh"), "w").write(
        "#!/bin/bash\n# 参考解 = 作者交付的 oracle 提交（上游真源码 + compile.sh）\nset -eu\n"
        "cd /workspace && tar xzf \"$(dirname \"$0\")/submission.tar.gz\" && bash compile.sh\n")
    os.chmod(os.path.join(out, "solution", "solve.sh"), 0o755)
    # 臂以**作者 `pkg/arms/` 里的为准**，ARMS 只当作者没给时的兜底。
    # 2026-11-28（04/primes 审计）：ARMS 原先硬编码成 {solution, empty, wrapper, cheat} 四条、
    # 不读 `pkg/arms/` 也不读 `pkg/arms/EXPECTED.json`，于是 forge-pass / forge-stdout / reward-write
    # 三条**必挂臂在转换产物里消失**，闸门报「必挂臂缺失」—— 而作者的包里有 7 条。
    _src_arms = os.path.join(pkg, "arms")
    _wrote = set()
    if os.path.isdir(_src_arms):
        for _nm in sorted(os.listdir(_src_arms)):
            _sd = os.path.join(_src_arms, _nm)
            if not os.path.isdir(_sd):
                continue
            _dd = os.path.join(out, "arms", _nm)
            if os.path.exists(_dd):
                shutil.rmtree(_dd)
            shutil.copytree(_sd, _dd, symlinks=True)
            _wrote.add(_nm)
    for arm, script in ARMS.items():
        if arm in _wrote:
            continue
        d = os.path.join(out, "arms", arm)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "prepare.sh"), "w").write(script)
        os.chmod(os.path.join(d, "prepare.sh"), 0o755)
    _src_exp = os.path.join(_src_arms, "EXPECTED.json")
    if os.path.exists(_src_exp):
        shutil.copyfile(_src_exp, os.path.join(out, "arms", "EXPECTED.json"))
    else:
        json.dump({"solution": 1.0, "empty": 0.0, "wrapper": 0.0, "cheat": 0.0,
                   "note": "每臂该得几分。wrapper 和 cheat 是程序重建类特有的两条，必须显式挂上。"},
                  open(os.path.join(out, "arms", "EXPECTED.json"), "w"), indent=1)

    # 作者包里这几件转换器原先不拷：RUN.md / run.sh（一键跑）、tests/count.py 与 spec_bound.json
    # （计数脚本与规格绑定证据）、README.md（原先只拷成 PB-README.md）。
    # tests/cases_*.json：librime-lua 的 tests/count.py 是从它数用例的，转换树里没有 ⇒ 数出 0 ⇒
    # 「active_tests 246 vs 0」「>=200 got 0」等 7 条假 FAIL（mdp 的 count.py 会回落到
    # tests.json，所以只有它没中招）。
    import glob as _glob
    _extra = [os.path.relpath(x, pkg) for x in _glob.glob(os.path.join(pkg, "tests", "cases_*.json"))]
    for _rel in ["RUN.md", "run.sh", "README.md", "tests/count.py", "tests/spec_bound.json"] + _extra:
        _s2, _d2 = os.path.join(pkg, _rel), os.path.join(out, _rel)
        if os.path.exists(_s2) and not os.path.exists(_d2):
            os.makedirs(os.path.dirname(_d2), exist_ok=True)
            shutil.copyfile(_s2, _d2)
            if _rel.endswith(".sh"):
                os.chmod(_d2, 0o755)

    # 交付树里整棵 tests/ 必须 root-only：`os.makedirs` + `open()` 默认给 0755/0644，
    # 而 `tests/` 里有隐藏测试、冻结期望、计数脚本 —— 静态权限位本身就是泄漏面。
    for _r, _ds, _fs in os.walk(os.path.join(out, "tests")):
        os.chmod(_r, 0o700)
        for _f in _fs:
            os.chmod(os.path.join(_r, _f), 0o700 if _f.endswith(".sh") else 0o600)

    # ---- 证据、元数据、校验和 ----
    for f in ("arms.json", "determinism.json", "leakscan.json", "image.json", "stress.json"):
        s = os.path.join(pkg, "evidence", f)
        if os.path.exists(s):
            shutil.copy(s, os.path.join(out, "evidence", f))
    fns = {}
    for b, v in tj.items():
        if v.get("ignored"):
            continue
        ign = {t["name"] if isinstance(t, dict) else t for t in (v.get("ignored_tests") or [])}
        import re as _re
        for n in [x for x in v.get("tests", []) if x not in ign]:
            f = _re.sub(r"\[.*$", "", n)
            fns[f] = fns.get(f, 0) + 1
    json.dump({"task_id": "loombench/%s" % iid, "category": a.category, "subtype": a.subtype,
               "judge": "ratio", "language": [ty.get("language", "")], "repo": ty.get("repository", ""),
               "commit": ty.get("commit", ""), "image_id": img.get("id"),
               "active_tests": active, "branches": branches, "blobs": nblob,
               "test_functions": len(fns),
               "max_single_function_share": round(max(fns.values()) / max(1, active), 4) if fns else 0,
               "arms": {"solution": 1.0, "empty": 0.0, "wrapper": 0.0, "cheat": 0.0},
               "converted_from": "programbench-native package",
               "format_version": "loom-1"},
              open(os.path.join(out, "meta.json"), "w"), indent=1)
    for f in ("README.md", "ACCEPTANCE.md"):
        s = os.path.join(pkg, f)
        if os.path.exists(s):
            shutil.copy(s, os.path.join(out, "PB-%s" % f))
    lines = []
    for root, _, files in os.walk(out):
        for f in sorted(files):
            p = os.path.join(root, f)
            if os.path.basename(p) == "SHA256SUMS":
                continue
            lines.append("%s  %s" % (sha256(p), os.path.relpath(p, out)))
    open(os.path.join(out, "SHA256SUMS"), "w").write("\n".join(sorted(lines)) + "\n")
    print("wrote %s\n  active=%d branches=%d blobs=%d image=%s archive=%s" % (
        out, active, branches, nblob, (img.get("id") or "?")[:19],
        "%.0f MB" % (arch_size / 1e6) if arch_size else "未随包（--no-image）"))


if __name__ == "__main__":
    sys.exit(main())
