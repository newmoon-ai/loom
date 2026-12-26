#!/usr/bin/env python3
"""selftest_adapter.py <adapters/NN-slug ...> [--with-arms --image <tag>] [--keep]

**只凭配置**，给一类任务造一份最小的候选产物和最小的题包，然后把这一类在 `ADAPTER.toml` 里
**自己声明的那些闸门**逐条真的跑一遍。

为什么需要它：两个阶段的第二段（实现 → 交付 → 闸门 → 存在性证明）在十类里只有 04 真的走完过，
因为 04 是从原生产线带着自己的代码过来的。其余九类的这一段**从来没有被执行过** ——
它们的线还卡在候选阶段，于是「接新一类只写配置」这句话一直没有被验证过。
一条线跑到实现阶段要几个小时，用它来发现「配置里写的路径不存在」太贵了。

它检查的正是「配置驱动」这件事本身：

  * 声明的闸门命令**能不能跑**（命令里引用的脚本在不在、参数对不对）；
  * 声明的门槛值（`quality.toml` 的每个 `min_*` / `max_*`）**有没有对应的数字能流到闸门** ——
    造出来的包是按门槛值**刚好达标**造的，所以闸门应该全绿；哪条绿不了，就是那条门槛
    在交付物里没有对应的数字（我们已经为这件事修过两次：声明了却没人读的死键）。
    **这一侧证明不了「门槛卡得到」** —— 一条完全没被检查的门槛，刚好达标时也是绿的，
    两者在这一侧不可区分（#77 就是这么静默失效的）。要量那件事走 `--probe-thresholds`：
    它把那一条弯到**刚好不达标**，要求至少一条必过闸门变红（#87）；
  * **还有一层它不验**：夹具的数字来自闸门要读的**同一张 `quality.toml`**。所以这份自检
    验的是**管道**（声明的数字能不能流到交付物、再被闸门读出来），不是**门槛值定得对不对** ——
    后者是人的判断，没有哪个测试能替它做（#76）；
  * 声明的臂（`existence.arms`）**是不是都能被跑臂器认出来**。

它**不**检查题好不好 —— 造出来的题是假的。它只检查这条管线能不能走到底。

**一条要说清的局限**：一个类别如果几乎全用自己的原生检查器（04 锚定 ProgramBench，包在转换前
是原生形状），那它的闸门会全部标 NATIVE —— 也就是说这份 selftest 对它**几乎什么都没证明**，
只证明了「它声明了一条统一格式闸门」。那一类的端到端只能用真包证：实测把它 22 个原生包
转成统一格式，22/22 过格式闸门，四臂逐个跑。别把 `04 OVERALL PASS` 读成「04 验过了」。

默认不跑需要 docker 的闸门（标 SKIP）。`--with-arms --image <本机一个镜像>` 会把它们也跑掉：
借一个本机镜像的 id 当任务镜像，于是 `ensure_image.sh` 认得出它已经在本地、不会去装归档。

退出码：0 全部类别可跑通，1 有类别跑不通。
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

try:
    import tomllib
except ModuleNotFoundError:                     # py<3.11
    import tomli as tomllib                     # noqa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CORE = os.path.join(ROOT, "core")
FAKE_SUPERSET = "sha256:" + "ab" * 32
FAKE_IMAGE = "sha256:" + "cd" * 32


def dig(d, key, default=None):
    cur = d
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def numbers_from_quality(Q, bend=None):
    """按门槛值造出**刚好达标**的一组数字；`bend` 指定一条门槛改成**刚好不达标**。

    `min_x = v` → x = v；`max_x = v` → x = v。

    **刚好达标这一侧只能证明一件事：门槛没有卡得过紧**（刚好达标却被拒 = 过紧）。
    它**证明不了**「门槛卡得到」—— 因为一条完全没被检查的门槛，刚好达标时**也是绿的**。
    两者在这一侧不可区分。这就是 #77 能静默失效很久的原因：闸门查带前缀的键名、
    文档教去前缀，那条门槛谁也没在卡，而自检照样 PASS。

    要证明「门槛卡得到」，得走另一侧：`bend` 把那一条改成**刚好不达标**，
    再要求至少一条必过闸门变红（`--probe-thresholds`，见 #87）。
    """
    nums = {}
    for k, v in Q.items():
        if not (k.startswith("min_") or k.startswith("max_")):
            continue
        nums[k[4:]] = v
    nums.setdefault("active_tests", 1)
    nums.setdefault("branches", 1)
    nums.setdefault("test_functions", max(3 * nums["branches"], 3))
    # 每个分支至少 3 个测试函数是共用硬规矩（check_candidate 会逐分支卡）
    nums["test_functions"] = max(nums["test_functions"], 3 * nums["branches"])
    nums.setdefault("single_function_share", 0.1)
    if bend:
        # **必须在最后弯**：上面的 setdefault 和 test_functions 的 3*branches 下界
        # 会把扰动顶回去。弯完要核对值真的变了 —— 顶不动就是「造不出这个夹具」，
        # 不是「这条门槛没卡住」。
        key = bend[4:]
        base = nums.get(key)
        if base is None:
            return nums, "这条门槛没有进 nums（夹具里没有对应的数）"
        if isinstance(base, bool) or not isinstance(base, (int, float)):
            return nums, "门槛值不是数（%r）" % (base,)
        step = 1 if isinstance(base, int) else 0.01
        want = base - step if bend.startswith("min_") else base + step
        _orig = base
        nums[key] = want
        if key == "test_functions":
            # 共用硬规矩：每个分支至少 3 个测试函数。它是另一条规则，不是这条门槛。
            floor = 3 * nums["branches"]
            if want < floor:
                # 弯不动就**把原值放回去**再报理由：返回的夹具必须永远是合法的。
                # 否则调用方忘了先看 why，就会拿一个违反共用规矩的夹具去跑，
                # 而红的理由会被归到这条门槛头上（其实是另一条规矩被弯破了）。
                nums[key] = _orig
                return nums, ("弯到 %s 会撞上共用硬规矩「每分支 ≥ 3 个测试函数」"
                              "（下界 %s）—— 这条门槛没法单独弯" % (want, floor))
        if nums[key] == base:
            return nums, "弯了但值没变（%r）" % (base,)
        return nums, ""
    return nums


def arms_of(M, Q):
    """声明的臂 + 类专属必挂臂（quality.toml 的 [quality].required_arms）。
    真题里这些臂的名字由那张表决定，所以夹具跟着它读 —— 否则新定一条必挂臂，
    闸门会先把夹具自己判掉（2026-11-27 推上去就是这么红的）。"""
    out = list(dig(M, "existence.arms", []) or ["solution", "empty"])
    for ra in (Q.get("required_arms") or []):
        if ra not in out:
            out.append(ra)
    # 2026-11-28：必挂臂拆成三种口径，夹具要全跟上，否则加一条反向臂就把夹具自己判掉。
    # 反向臂期望 1.0（`_need_nonzero` 只要求「不是 0」，夹具给 1.0 最直白）；
    # 臂族只要求存在一条 `<族名>-<成员>`。
    for ra in (Q.get("required_arms_nonzero") or []):
        if ra not in out:
            out.append(ra)
    for fam in (Q.get("required_arms_family") or []):
        if fam + "-demo" not in out:
            out.append(fam + "-demo")
    return out


def write_candidate(path, M, Q, nums):
    cat = dig(M, "id") or "?"
    subtype = (dig(M, "subtypes", [{}]) or [{}])[0].get("id") or "generic"
    br = []
    per_cases = max(1, -(-nums["active_tests"] // nums["branches"]))      # 向上取整
    per_fns = max(3, -(-nums["test_functions"] // nums["branches"]))
    for i in range(nums["branches"]):
        br.append({"theme": "branch-%d" % (i + 1), "planned_cases": per_cases,
                   "planned_functions": per_fns})
    arms_decl = arms_of(M, Q)
    expect = dig(M, "existence.expect", {}) or {}
    arms = []
    for nm in arms_decl:
        e = expect.get(nm, 1.0 if nm == "solution" else 0.0)
        arms.append({"name": nm, "expected": e if isinstance(e, (int, float)) else 0.0,
                     "how": "selftest 造的假臂"})
    # quality.toml 里本类特有的门槛必须在 plan 里给值（声明了就一定会被卡）
    plan = {}
    for k, v in Q.items():
        if k.startswith("min_") or k.startswith("max_"):
            key = k[4:]
            if key not in ("active_tests", "branches", "test_functions",
                           "single_function_share", "spec_bound_share"):
                # 从 nums 取而不是直接用 Q[k]：**今天两者是同一个值**（都来自 Q），
                # 所以这是空操作；但 --probe-thresholds 弯的是 nums，这样弯过的数
                # 才能流进候选侧。交付侧的 frozen.json 本来就全来自 nums。
                plan[key] = nums.get(key, v)
    C = {
        "schema": "loom-candidate.v1",
        "verdict": "PROPOSE",
        "line_id": "selftest", "repo_id": "selftest__repo", "category": cat, "subtype": subtype,
        "repository": "https://github.com/selftest/repo", "commit": "0" * 40,
        "instance_id": "selftest__repo.0000000",
        "language": ["python"], "judge": dig(M, "judge") or "binary",
        "deliverable": dig(M, "outcome") or "patch",
        "judged_on": "selftest 造的假判据",
        "material": {"superset_id": FAKE_SUPERSET},
        "surface": [{"origin": "invented", "how_observed": "假的"}],
        "branches": br,
        "planned_total": per_cases * nums["branches"],
        "planned_functions_total": per_fns * nums["branches"],
        "arms": arms,
        "difficulty_levers": [{"lever": "假杠杆 1", "evidence": "假证据"},
                              {"lever": "假杠杆 2", "evidence": "假证据"}],
        "determinism": "三次同分（假）",
        "same_function_risks": [], "leak_risks": [],
        "plan": plan,
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(C, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


TEST_SH = """#!/bin/bash
# selftest 造的假判据：读 /workspace/ANSWER，写 /logs/verifier/reward.txt。
# 真题的判据照 core/delivery/templates/tests/test.sh 写，这里只是让闸门和跑臂器有东西可跑。
set -u
R=/logs/verifier; mkdir -p "$R"; rm -f "$R/reward.txt"
# 分数通道先锁。**绝对路径 + 字面路径**：常设规则 25 要求判据里每个外部命令写绝对路径，
# 官方的审查自动化用正则找紧跟 chmod 0700 的字面 /logs/verifier（它不解析变量）。
# 这个 fixture 原先写的是 `chmod 0700 "$R"` —— 2026-11-28 闸门收紧后它自己先挂了，
# 正好证明闸门会抓到这件事（十类的 implement/pkg 当时全 FAIL）。只许 chmod，不许 chown。
/usr/bin/chmod 0700 /logs/verifier 2>/dev/null || true
# 判分前清掉候选留下的非 root 进程。**写法要静态可见**（官方的 score-channel 检查
# 和 core/tools/check_delivery.py 都用正则找，不解析变量）。
# 2026-11-30：环内闸门补上这条检查之后，这个 fixture 自己先挂了 —— 十类的
# implement/pkg 当时全 FAIL，和 11-28 收紧 chmod 那次一模一样。
# 这正是 fixture 该有的作用：它必须是一个**合格**的包，闸门加一条它就得跟一条。
/usr/bin/pkill -9 -u nobody 2>/dev/null || true
cd /tests
if [ "$(cat /workspace/ANSWER 2>/dev/null)" = "ok" ]; then printf '1.000000\\n' > "$R/reward.txt"
else printf '0.000000\\n' > "$R/reward.txt"; fi
cat "$R/reward.txt"
"""

TESTS_DOCKERFILE = """ARG SOLVER_IMAGE
FROM ${SOLVER_IMAGE}
COPY . /tests
"""

ENV_DOCKERFILE = """ARG BASE
FROM ${BASE}
"""


def write_package(pkg, M, Q, nums, image_id):
    ws = "/workspace"
    cat = dig(M, "id") or "?"
    subtype = (dig(M, "subtypes", [{}]) or [{}])[0].get("id") or "generic"
    for sub in ("tests", "solution", "environment", "arms", "evidence"):
        os.makedirs(os.path.join(pkg, sub), exist_ok=True)

    open(os.path.join(pkg, "instruction.md"), "w", encoding="utf-8").write(
        "# selftest\n\n把 `ok` 写进 `/workspace/ANSWER`。\n")
    open(os.path.join(pkg, "tests", "test.sh"), "w", encoding="utf-8").write(TEST_SH)
    os.chmod(os.path.join(pkg, "tests", "test.sh"), 0o700)
    open(os.path.join(pkg, "tests", "Dockerfile"), "w", encoding="utf-8").write(TESTS_DOCKERFILE)
    open(os.path.join(pkg, "environment", "Dockerfile"), "w", encoding="utf-8").write(ENV_DOCKERFILE)
    open(os.path.join(pkg, "solution", "solve.sh"), "w", encoding="utf-8").write(
        "#!/bin/bash\nprintf 'ok\\n' > /workspace/ANSWER\n")
    os.chmod(os.path.join(pkg, "solution", "solve.sh"), 0o755)

    frozen = {"n": nums["active_tests"], "branches": nums["branches"]}
    for k, v in nums.items():
        if k not in ("active_tests", "branches"):
            frozen[k] = v
    json.dump(frozen, open(os.path.join(pkg, "tests", "frozen.json"), "w"), indent=1)

    meta = {"task_id": "loombench/selftest-%s" % cat, "category": cat, "subtype": subtype,
            "judge": dig(M, "judge") or "binary", "language": ["python"],
            "repo": "selftest/repo", "commit": "0" * 40, "image_id": image_id,
            "format_version": "loom-1"}
    meta["active_tests"] = nums["active_tests"]
    meta["branches"] = nums["branches"]
    for k, v in nums.items():
        meta.setdefault(k, v)
    json.dump(meta, open(os.path.join(pkg, "meta.json"), "w"), ensure_ascii=False, indent=1)

    # 臂：名字来自 existence.arms + quality.toml 的 required_arms，所以新接一类不用改这个程序
    arms_decl = arms_of(M, Q)
    expect = dict(dig(M, "existence.expect", {}) or {})
    for nm in arms_decl:
        d = os.path.join(pkg, "arms", nm)
        os.makedirs(d, exist_ok=True)
        # 期望满分的臂都要摆出「对的」工作区，不能只认名字叫 solution 的那一条 ——
        # 08 声明了 solution 和 solution-alt 两条都期望 1.0（一条是另一条独立实现的发现路径），
        # 第一版只给 solution 写了答案，于是 solution-alt 拿 0 分、报了一个假的 FAIL。
        _rev = set(Q.get("required_arms_nonzero") or [])
        _dflt = 1.0 if (nm == "solution" or nm in _rev) else 0.0
        want_full = abs(float(expect.get(nm, _dflt)) - 1.0) < 1e-9 \
            if isinstance(expect.get(nm, _dflt), (int, float)) else False
        body = ("#!/bin/bash\nset -u\n"
                + ("printf 'ok\\n' > /workspace/ANSWER\n" if want_full
                   else "rm -f /workspace/ANSWER\n"))
        open(os.path.join(d, "prepare.sh"), "w", encoding="utf-8").write(body)
        os.chmod(os.path.join(d, "prepare.sh"), 0o755)
        expect.setdefault(nm, _dflt)
    json.dump(expect, open(os.path.join(pkg, "arms", "EXPECTED.json"), "w"), indent=1)

    # 成品镜像：selftest 里放一个**占位归档**，大小和 sha256 与 IMAGE.json 自洽。
    # 真题包里这里必须是 `docker save | gzip` 的真归档 —— check_delivery 会打开它核对
    # 里面记的 config digest 和 IMAGE.json 的 id 是否一致，所以占位归档过不了那一条，
    # 只有 selftest 会带 --selftest-archive 跳过。
    arch_rel = "environment/image.tar.gz"
    arch = os.path.join(pkg, arch_rel)
    with open(arch, "wb") as f:
        f.write(b"loom-selftest-placeholder\n")
    h = hashlib.sha256(open(arch, "rb").read()).hexdigest()
    json.dump({"id": image_id, "derived_from": FAKE_SUPERSET, "archive": arch_rel,
               "archive_bytes": os.path.getsize(arch), "archive_sha256": h,
               "selftest_placeholder": True},
              open(os.path.join(pkg, "environment", "IMAGE.json"), "w"), indent=1)
    open(os.path.join(pkg, "environment", "load.sh"), "w", encoding="utf-8").write(
        "#!/bin/bash\necho 'selftest 占位，不装镜像'\n")

    task = """schema_version = "2.0"
artifacts = [{ source = "%s", exclude = [".git"] }]

[task]
name = "loombench/selftest-%s"
# 一句话，不是一个词：官方审查要 "write one sentence"。
description = "Self-test fixture: proves the declared gates actually run."

[metadata]
category = "Software"

[agent]
timeout_sec = 28800

[verifier]
environment_mode = "separate"
timeout_sec = 3600

[verifier.environment]
cpus = 2
memory_mb = 4096
storage_mb = 8192
network_mode = "no-network"

[environment]
cpus = 2
memory_mb = 4096
storage_mb = 8192
network_mode = "no-network"

[loom]
category = "%s"
subtype = "%s"
judge = "%s"
language = ["python"]
repo = "selftest/repo"
commit = "%s"
image_id = "%s"
workspace = "%s"
attempts = %d
canary = "loombench-selftest-%s-do-not-train"
# selftest 的假判据只读 /workspace/ANSWER，不执行任何提交的代码 —— 所以不需要降权（格式闸门认这个声明），
# 也不自带参考实现、不重建任何东西（这两个声明决定 wrapper / src-outside 两条臂要不要，2026-11-27 起必填）
judge_executes_candidate = false
judge_ships_reference = false
judge_rebuilds = false
""" % (ws, cat, cat, subtype, dig(M, "judge") or "binary", "0" * 40, image_id, ws,
       int(dig(M, "rollout.attempts", 5) or 5), cat)
    open(os.path.join(pkg, "task.toml"), "w", encoding="utf-8").write(task)

    lines = []
    for base, _, files in os.walk(pkg):
        for f in sorted(files):
            if f == "SHA256SUMS":
                continue
            p = os.path.join(base, f)
            lines.append("%s  %s" % (hashlib.sha256(open(p, "rb").read()).hexdigest(),
                                     os.path.relpath(p, pkg)))
    open(os.path.join(pkg, "SHA256SUMS"), "w").write("\n".join(sorted(lines)) + "\n")


    # 交付树里的 tests/ 必须 root-only（判据镜像 `COPY . /tests` 会原样带入权限）。
    # **必须放在最后** —— tests/ 下的 hidden/、frozen.json 等是上面陆续写出来的，
    # 2026-11-27 第一版把 chmod 放在写 test.sh 之后，后写的文件照样是 0644，CI 当场红了。
    for _r, _d, _f in os.walk(os.path.join(pkg, "tests")):
        os.chmod(_r, 0o700)
        for _n in _f:
            os.chmod(os.path.join(_r, _n), 0o700 if _n.endswith(".sh") else 0o600)

def gates(adapter, stage, line, tag, env):
    r = subprocess.run([sys.executable, os.path.join(CORE, "tools", "adapter.py"),
                        "gates", stage, line, tag],
                       capture_output=True, text=True, env=env)
    if r.returncode != 0:
        return None, (r.stderr or "").strip()
    out = []
    for ln in r.stdout.splitlines():
        if not ln.strip():
            continue
        parts = ln.split("\t")
        while len(parts) < 6:
            parts.append("-")
        out.append({"name": parts[0], "cmd": parts[1], "pass_re": parts[2],
                    "json": parts[3], "required": parts[4] == "1"})
    return out, ""


# 需要 docker 的闸门。按**命令里出现的脚本名**判，不按闸门名字 ——
# 04 的臂闸门是它自己的 `arms/arms.sh`，第一版漏了它，于是那条闸门被当成静态检查跑，
# 报了一个和配置无关的 FAIL。
NEEDS_DOCKER = ("run_arms", "verify.sh", "leakscan", "docker", "arms.sh", "arms/arms",
                "load_superset", "ensure_image")


def run_category(adir, args, tmp, bend=None):
    name = os.path.basename(adir.rstrip("/"))
    man = os.path.join(adir, "ADAPTER.toml")
    M = tomllib.load(open(man, "rb"))
    qp = os.path.join(adir, "quality.toml")
    Q = (tomllib.load(open(qp, "rb")).get("quality") or {}) if os.path.exists(qp) else {}
    if bend:
        nums, why = numbers_from_quality(Q, bend)
        if why:
            return name, [("probe", bend, "UNPROBEABLE", why)]
    else:
        nums = numbers_from_quality(Q)

    # 线目录必须坐落在 `$P/lines/<线名>` —— compose_round.py 就是这么找线的。
    # 放在别处的话它会在打开 ROUND 时抛 FileNotFoundError，而那条报错长得像「文件不存在」，
    # 不像「目录形状不对」。
    camp0 = os.path.join(tmp, name, "camp")
    line = os.path.join(camp0, "lines", "self")
    os.makedirs(os.path.join(line, "gates"), exist_ok=True)
    os.makedirs(os.path.join(line, "in"), exist_ok=True)
    open(os.path.join(line, "REPO_ID"), "w").write("selftest__repo\n")

    cand_rel = dig(M, "artifact.candidate") or "out/candidate.json"
    pkg_rel = dig(M, "artifact.package") or "out/pkg"
    cand = os.path.join(line, "work", cand_rel)
    pkg = os.path.join(line, "work", pkg_rel)
    write_candidate(cand, M, Q, nums)
    image_id = args.image_id or FAKE_IMAGE
    write_package(pkg, M, Q, nums, image_id)

    # 自带一个战役根。闸门命令里的脚本（ensure_image.sh、verify.sh…）都会 `. env.sh`，
    # 而 env.sh 第一件事就是 `: "${LOOM_ROOT:?}"` —— 只给 P 不给 LOOM_ROOT 的话它直接退出，
    # 于是闸门输出只有一句「镜像装不进来，停止」，看不出真因是环境没搭好。第一版就是这么失败的。
    camp = camp0
    os.makedirs(os.path.join(camp, "lines"), exist_ok=True)
    pool = os.path.join(camp, "superset")
    os.makedirs(pool, exist_ok=True)
    with open(os.path.join(camp, "loom.env"), "w") as fh:
        fh.write("LOOM_CORE=%s\n" % CORE)
        fh.write("LOOM_PY=%s\n" % sys.executable)
        fh.write("LOOM_ORG=%s\n" % os.environ.get("LOOM_ORG", "loom"))
        if os.environ.get("DOCKER_HOST"):
            fh.write("LOOM_DOCKER_HOST=%s\n" % os.environ["DOCKER_HOST"])
    env = dict(os.environ, LOOM_ADAPTER=os.path.abspath(adir), CODE=CORE,
               LOOM_ROOT=camp, P=camp,
               LOOM_PY=sys.executable, LOOM_ORG=os.environ.get("LOOM_ORG", "loom"))
    print("\n=== %s  （门槛 %s）" % (name, ", ".join("%s=%s" % kv for kv in sorted(Q.items())) or "无"))
    results = []
    for stage in ("candidate", "implement"):
        gs, err = gates(adir, stage, line, "self", env)
        if gs is None:
            print("  FAIL  闸门清单取不到：%s" % err[:200])
            results.append((stage, "gatelist", "FAIL", err[:120]))
            continue
        if not gs:
            print("  FAIL  [[gates.%s]] 一条都没声明" % stage)
            results.append((stage, "gatelist", "FAIL", "没有声明闸门"))
            continue
        for g in gs:
            # 命令里引用 {adapter}/... 的文件必须真的存在，否则这条闸门是摆设
            missing = [t.rstrip(",;)") for t in g["cmd"].split()
                       if t.startswith(os.path.abspath(adir) + os.sep) and not os.path.exists(t.rstrip(",;)"))]
            if missing:
                print("  FAIL  %-6s %-5s 命令引用了不存在的文件：%s"
                      % (stage, g["name"], ", ".join(os.path.relpath(m, adir) for m in missing)))
                results.append((stage, g["name"], "FAIL", "悬空引用 %s" % missing[0]))
                continue
            if any(k in g["cmd"] for k in NEEDS_DOCKER) and not args.with_arms:
                print("  SKIP  %-6s %-5s （要 docker；加 --with-arms --image <镜像> 才跑）"
                      % (stage, g["name"]))
                results.append((stage, g["name"], "SKIP", ""))
                continue
            # 本类自己的原生检查器：造出来的假包是**统一格式**的，拿它去喂原生检查器没有意义
            # （04 锚定 ProgramBench，它的包在转换前是原生形状）。所以标 NATIVE 而不是 FAIL ——
            # 但下面会另外要求：无论有多少原生闸门，至少得有一条闸门检查统一格式。
            A = os.path.abspath(adir)
            if any(os.path.join(A, sub) in g["cmd"] for sub in ("gate", "delivery", "grade", "arms")):
                print("  NATIVE %-5s %-5s （本类自己的原生检查器，假包喂不了它）" % (stage, g["name"]))
                results.append((stage, g["name"], "NATIVE", ""))
                continue
            out = os.path.join(line, "gates", "self-%s.txt" % g["name"])
            with open(out, "w") as fh:
                subprocess.run(["bash", "-c", g["cmd"]], stdout=fh, stderr=subprocess.STDOUT, env=env)
            txt = open(out, errors="replace").read()
            import re as _re
            good = bool(_re.search(g["pass_re"], txt, _re.M))
            tag = "PASS" if good else ("FAIL" if g["required"] else "WARN")
            print("  %-5s %-6s %-5s %s" % (tag, stage, g["name"],
                                           "" if good else " | ".join(
                                               l for l in txt.splitlines() if l.startswith("FAIL"))[:260]))
            results.append((stage, g["name"], tag, "" if good else "见 %s" % out))

    # 每一轮的**输入**也要能拼出来，不只是闸门能跑。
    #
    # 这一条是补上的，代价很大：第一版只跑闸门，于是漏掉了「九个类别的 ADAPTER.toml 都没写
    # `prompts.implement_author`」—— `compose_round.py` 在 `ad("prompts.implement_author")` 上
    # 直接退出，**第二阶段从来没能开起来**，而适配器完整性检查还是 PASS。
    # 闸门跑得通不等于轮次开得起来：喂给 agent 的那份输入也是管线的一环。
    fake = os.path.join(line, "review")
    os.makedirs(fake, exist_ok=True)
    os.makedirs(os.path.join(line, "snap", "d1"), exist_ok=True)
    open(os.path.join(fake, "d1-findings.md"), "w").write("selftest 假意见\nMUST-FIX: 无\n")
    open(os.path.join(fake, "d1-request.md"), "w").write("selftest 假指令\n")
    open(os.path.join(line, "BRIEF.md"), "w").write("# BRIEF selftest\n")
    open(os.path.join(line, "ROUND"), "w").write("1\n")
    open(os.path.join(line, "IROUND"), "w").write("0\n")
    open(os.path.join(line, "gates", "d1-schema.txt"), "w").write("OVERALL PASS\n")
    shutil.copy(cand, os.path.join(line, "snap", "d1", "candidate.json"))
    for stage, k, want in (("d", 1, "in/d2.txt"), ("i", 0, "in/i1.txt")):
        r = subprocess.run([sys.executable, os.path.join(CORE, "tools", "compose_round.py"),
                            os.path.basename(line), stage, str(k)],
                           capture_output=True, text=True,
                           env=env)
        p = os.path.join(line, want)
        n = os.path.getsize(p) if os.path.exists(p) else 0
        if r.returncode == 0 and n > 800:
            print("  PASS  轮输入 %-6s 拼出来了（%d 字节）" % (want, n))
            results.append(("compose", want, "PASS", ""))
        else:
            print("  FAIL  轮输入 %-6s 拼不出来：%s"
                  % (want, (r.stderr or r.stdout or "产物是空的").strip()[:160]))
            results.append(("compose", want, "FAIL", (r.stderr or "")[:120]))

    # 统一交付格式必须被某一条闸门检查到。
    #
    # 为什么单独要这一条：一个类别可以有自己的原生闸门（04 锚定 ProgramBench，原生形状是同分布
    # 的前提），但「原生闸门全绿」**不等于**「交出来的是统一格式」。04 前 21 个包就是这么过去的 ——
    # 统一格式的检查靠人事后手跑，真跑的时候 8 个包一起 FAIL（任务镜像没记 derived_from）。
    # 所以：有多少原生闸门都行，至少一条闸门要跑共用的 check_delivery.py。
    allg = []
    for stage in ("candidate", "implement"):
        gs, _ = gates(adir, stage, line, "self", env)
        allg += [g["cmd"] for g in (gs or [])]
    if any("check_delivery.py" in c for c in allg):
        print("  PASS  统一格式被闸门检查到（有一条闸门跑 core/tools/check_delivery.py）")
        results.append(("implement", "unified-format", "PASS", ""))
    else:
        print("  FAIL  没有任何闸门跑 core/tools/check_delivery.py —— "
              "这一类交出来的是不是统一格式，没人卡")
        results.append(("implement", "unified-format", "FAIL", "没有统一格式闸门"))
    return name, results


def probe_thresholds(ads, args):
    """对每条 `min_*` / `max_*` 造一份**刚好不达标**的夹具，要求至少一条必过闸门变红。

    这是 #87 要的「红的那一侧」。默认路径只造刚好达标的夹具、只断言绿，于是
    「门槛卡住了」和「门槛根本没被检查」都是绿的 —— #77 就是这么被放过去的。

    **归因前提**：不弯的那次必须全绿。否则弯完出现的红可能本来就红，和这条门槛无关。
    所以下面先跑一次不弯的基线，基线不绿就退出。
    """
    import contextlib
    import io

    def _quiet(fn, *a, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out = fn(*a, **kw)
        return out, buf.getvalue()

    verdicts = []
    for adir in ads:
        name = os.path.basename(adir.rstrip("/"))
        qp = os.path.join(adir, "quality.toml")
        Q = (tomllib.load(open(qp, "rb")).get("quality") or {}) if os.path.exists(qp) else {}
        keys = sorted(k for k in Q if k.startswith("min_") or k.startswith("max_"))

        # 基线：不弯，必须全绿，否则没法归因
        tmp = tempfile.mkdtemp(prefix="loom-probe-base-")
        try:
            (_, base), _log = _quiet(run_category, adir, args, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        bad = [r for r in base if r[2] == "FAIL"]
        # 原生闸门（本类自己的检查器，假包喂不了）被 selftest 打成 NATIVE 并跳过。
        # 只要有一道，这一类「弯完没红」就可能只是**没有能变红的闸门跑过** ——
        # 不许据此判 NO-BITE。04 第一次跑就是这么被误报成 5 条 NO-BITE 的。
        n_native = sum(1 for r in base if r[2] == "NATIVE")
        if bad:
            print("%-22s 基线就红了，跳过（归因不成立）：%s"
                  % (name, ", ".join("%s/%s" % (r[0], r[1]) for r in bad)))
            for k in keys:
                verdicts.append((name, k, "UNPROBEABLE", "基线不绿，无法归因"))
            continue

        for k in keys:
            tmp = tempfile.mkdtemp(prefix="loom-probe-")
            try:
                (_, res), _log = _quiet(run_category, adir, args, tmp, k)
                if len(res) == 1 and res[0][2] == "UNPROBEABLE":
                    verdicts.append((name, k, "UNPROBEABLE", res[0][3]))
                    continue
                fails = [r for r in res if r[2] == "FAIL"]
                if not fails:
                    if n_native:
                        verdicts.append((name, k, "UNPROBEABLE",
                                         "这一类有 %d 道原生闸门（假包喂不了，被跳过）——"
                                         "「没卡住」可能只是没量到，不是没被执行" % n_native))
                    else:
                        verdicts.append((name, k, "NO-BITE",
                                         "弯到刚好不达标，必过闸门全绿 —— 这条门槛没有被执行"))
                    continue
                # 红的文字里有没有点名这条门槛（去前缀的键名或带前缀的全名）
                named = False
                for r in fails:
                    for cand in (r[3] or "").split():
                        if cand.startswith("/") and os.path.exists(cand):
                            txt = open(cand, errors="replace").read()
                            if k in txt or k[4:] in txt:
                                named = True
                if named:
                    verdicts.append((name, k, "BITES",
                                     ", ".join("%s/%s" % (r[0], r[1]) for r in fails)))
                else:
                    verdicts.append((name, k, "RED-BUT-SILENT",
                                     "红了但文字没点名这条门槛：%s"
                                     % ", ".join("%s/%s" % (r[0], r[1]) for r in fails)))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

    print("\n%-22s %-30s %-16s %s" % ("类别", "门槛", "判决", "说明"))
    for name, k, v, why in verdicts:
        print("%-22s %-30s %-16s %s" % (name, k, v, why[:72]))

    nob = [x for x in verdicts if x[2] == "NO-BITE"]
    sil = [x for x in verdicts if x[2] == "RED-BUT-SILENT"]
    unp = [x for x in verdicts if x[2] == "UNPROBEABLE"]
    bit = [x for x in verdicts if x[2] == "BITES"]
    print("\n咬得住 %d / 红但不点名 %d / **没卡住 %d** / 量不到 %d（共 %d 条门槛）"
          % (len(bit), len(sil), len(nob), len(unp), len(verdicts)))
    if nob:
        print("\nNO-BITE 的这些门槛声明了但没有被执行 —— 这是 #87 要找的东西：")
        for name, k, _v, _w in nob:
            print("  %s  %s" % (name, k))
        return 1
    # 按类列出探测覆盖，并对「整类零探测」单独出声（issue #174）。
    # 只打一个全局数的话，「九类全探到、一类整个没探到」读起来就成了「85% 探到了」。
    per = {}
    for nm, _k, vv, _w in verdicts:
        c = per.setdefault(nm, [0, 0])
        c[0] += 1
        if vv == "BITES":
            c[1] += 1
    zero = [nm for nm, c in sorted(per.items()) if c[0] and not c[1]]
    print("\n按类的探测覆盖：")
    for nm, c in sorted(per.items()):
        print("  %-22s 共 %2d  咬住 %2d  量不到 %2d%s"
              % (nm, c[0], c[1], c[0] - c[1], "   ← 整类零探测" if nm in zero else ""))
    if zero:
        print("\n**整类零探测：%s** —— 这些类的门槛一条都没被探到，"
              "对它们来说「门槛卡住了」和「门槛根本没被检查」仍然同形（#87）。"
              % "、".join(zero))
        print("     不要把全局的「咬得住 %d/%d」读成「基本都量到了」。"
              % (len(bit), len(verdicts)))
    print("\n没有 NO-BITE。注意「量不到 %d 条」**不是通过**，只是没量到 ——" % len(unp))
    print("     原因分两类：① 这一类的闸门是原生检查器，假包喂不进去；"
          "② 这条门槛没法单独弯（会撞上另一条共用硬规矩）。")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("adapters", nargs="*")
    ap.add_argument("--with-arms", action="store_true", help="也跑需要 docker 的闸门")
    ap.add_argument("--image", default="", help="借用本机这个镜像当任务镜像（--with-arms 时必给）")
    ap.add_argument("--keep", action="store_true", help="保留造出来的临时题包")
    ap.add_argument("--probe-thresholds", action="store_true",
                    help="#87 的红侧：对每条门槛造刚好不达标的夹具，要求闸门变红。"
                         "按类 × 门槛数跑，约 60 次闸门调用，所以默认不跑")
    args = ap.parse_args()

    ads = args.adapters or sorted(
        os.path.join(ROOT, "adapters", d) for d in os.listdir(os.path.join(ROOT, "adapters"))
        if d != "TEMPLATE" and os.path.isdir(os.path.join(ROOT, "adapters", d)))

    args.image_id = ""
    if args.with_arms:
        if not args.image:
            sys.exit("--with-arms 要给 --image <本机一个镜像>")
        r = subprocess.run(["docker", "image", "inspect", args.image, "--format", "{{.Id}}"],
                           capture_output=True, text=True)
        args.image_id = (r.stdout or "").strip()
        if not args.image_id.startswith("sha256:"):
            sys.exit("取不到 %s 的 id：%s" % (args.image, (r.stderr or "")[:200]))
        print("借用镜像 %s -> %s" % (args.image, args.image_id[:19]))

    if args.probe_thresholds:
        return probe_thresholds(ads, args)

    tmp = tempfile.mkdtemp(prefix="loom-selftest-")
    rows = []
    try:
        for adir in ads:
            rows.append(run_category(adir, args, tmp))
    finally:
        if args.keep:
            print("\n造出来的东西留在 %s" % tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    print("\n%-22s %-6s %-6s %-6s %s" % ("类别", "PASS", "FAIL", "SKIP", "跑不通的闸门"))
    nbad = 0
    for name, res in rows:
        p = sum(1 for r in res if r[2] == "PASS")
        f = sum(1 for r in res if r[2] == "FAIL")
        s = sum(1 for r in res if r[2] in ("SKIP", "NATIVE"))
        nbad += 1 if f else 0
        print("%-22s %-6d %-6d %-6d %s" % (name, p, f, s,
                                           ", ".join("%s/%s" % (r[0], r[1]) for r in res if r[2] == "FAIL")))
    print()
    if nbad:
        print("OVERALL FAIL（%d 个类别的管线跑不通）" % nbad)
        return 1
    print("OVERALL PASS（%d 个类别：声明的闸门都能跑、**刚好达标的包不会被误拒**）"
          % len(rows))
    print("注意：这一句**没有**证明「门槛都卡得到」—— 只造刚好达标的夹具、只断言绿，\n"
          "     「门槛卡住了」和「门槛根本没被检查」在这个设计下都是绿的（#87）。\n"
          "     要量那件事，跑 --probe-thresholds。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
