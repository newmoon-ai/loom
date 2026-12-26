#!/usr/bin/env python3
"""check_delivery.py <题包> [--quality <门槛表.toml>]

统一交付格式的检查器，10 类共用。只查**程序能判的**：目录与必需文件、`task.toml` 的字段、
隐藏判据有没有泄漏到求解者能看见的地方、自报的数字能不能从题包里重新算出来、校验和对不对。

它不跑判据、不看内容好不好——那是臂和审计的事。

每类的门槛值（至少多少用例、多少测试函数、单函数占比上限……）从 `--quality` 指的那张表读，
是数据不是代码：新接一类只写一张表，不动这个文件。

退出码：0 全 PASS，1 有 FAIL。
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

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
    return bool(cond)      # 和 ok() 一样可以写在 if 里（SHA256SUMS 那一处要用）


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


# 闸门版本要打进输出：交付记录里没有闸门 commit，就没人知道一个包是用哪一版闸门过的
# （2026-11-27 外部质检 B4/C2：本批两个包在旧闸门下 78–90 项全过，用 HEAD 重跑直接 FAIL）。
def _gate_version():
    import subprocess
    _c = os.path.dirname(os.path.abspath(__file__))
    try:
        # __file__ 是 core/tools/check_delivery.py，VERSION 在发布目录根下 —— 要上两级，不是一级。
        # 上一版写成 core/VERSION，于是「闸门版本」那一行打了个空（2026-11-27 实测）。
        v = open(os.path.join(_c, "..", "..", "VERSION")).read().split()
        if v:
            return " ".join(v[:2])
    except OSError:
        pass
    try:
        return "git " + subprocess.run(["git", "-C", _c, "rev-parse", "--short", "HEAD"],
                                       capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return "unknown"


ap = argparse.ArgumentParser()
ap.add_argument("pkg")
ap.add_argument("--quality", default="")
ap.add_argument("--counter", default="",
                help="本类的计数脚本：打印 JSON，用来从题包**重算**本类特有的数字（自报的数字比重算的弱）")
a = ap.parse_args()
P = os.path.abspath(a.pkg)
print("== %s" % P)
print("== 闸门版本 %s" % _gate_version())

# ---- 1. Harbor 必需的文件：少一个，接手的人就一键跑不起来 ----
for rel in ("task.toml", "instruction.md", "environment/Dockerfile", "tests/Dockerfile",
            "tests/test.sh", "solution"):
    ok(os.path.exists(os.path.join(P, rel)), "有 %s" % rel)

if not os.path.exists(os.path.join(P, "task.toml")):
    print("\nOVERALL FAIL")
    sys.exit(1)
T = tomllib.load(open(os.path.join(P, "task.toml"), "rb"))


def dig(d, key, default=None):
    cur = d
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


# ---- 2. task.toml：Harbor 的字段 + 我们加的 [loom] ----
ok(str(dig(T, "schema_version", "")).startswith("2"), "schema_version 是 2.x")
ok(bool(dig(T, "task.name")), "[task].name 有值")
# `[task].description` 是**官方审查自动化**要的（"write one sentence"），
# 而它此前只在交付前闸门的第二步才被发现 —— 那时已经到了冻结门口，弹回来要整整一轮。
# 2026-11-28 实测：10/jart__blink 的自验就挂在这一条上（`[task].description is missing or empty`）。
# 格式问题要在格式闸门里抓，所以挪到这里。一句话就够，但要是**这道题**的一句话。
# 口径和官方**完全一致**：非空即可。不自己加字数门槛 ——
# 我第一版写了 `>= 20 字符`，那就是又造了一个「比官方严、却和官方同名」的口径，
# 正是本文件里分数通道那条刚修掉的毛病（两处两种口径会让人按一处做、被另一处判掉）。
# 文案里仍然告诉作者「要一句话」，那是建议，不是闸门。
_desc = str(dig(T, "task.description", "") or "").strip()
ok(bool(_desc),
   "[task].description 非空（官方审查要这一条，措辞是「write one sentence」——"
   "写成这道题的一句话，别写一个词）")
mode = dig(T, "verifier.environment_mode")
if mode == "shared":
    # 判「活的状态」的题（服务在监听、进程在跑）状态搬不走，只能在求解者容器里判。
    # 代价是他有机会篡改判据，所以这一档**必须挂篡改臂** —— 文档里就是这么写的，这里让闸门也认。
    exp = {}
    try:
        exp = json.load(open(os.path.join(P, "arms", "EXPECTED.json")))
    except Exception:
        pass
    has_tamper = any("tamper" in str(k) for k in exp)
    ok(has_tamper, "environment_mode=shared 只在挂了篡改臂时允许（arms/EXPECTED.json 里要有 tamper 那条）")
else:
    ok(mode == "separate",
       "[verifier].environment_mode = separate|shared（shared 要配篡改臂；got %r）" % mode)
ok(bool(T.get("artifacts")), "顶层 artifacts 声明了要搬哪些产物")
for k in ("cpus", "memory_mb", "storage_mb", "network_mode"):
    ok(dig(T, "verifier.environment.%s" % k) is not None, "[verifier.environment].%s 已声明" % k)
ok(dig(T, "verifier.environment.network_mode") == "no-network", "判分阶段断网")
ok(int(float(dig(T, "agent.timeout_sec", 0) or 0)) > 0, "[agent].timeout_sec 有值")

L = T.get("loom", {})
for k in ("category", "subtype", "judge", "language", "repo", "commit", "image_id", "canary"):
    ok(bool(L.get(k)), "[loom].%s 有值" % k)
ok(L.get("judge") in ("binary", "ratio"), "[loom].judge 是 binary|ratio（got %r）" % L.get("judge"))
ok(str(L.get("image_id", "")).startswith("sha256:"),
   "[loom].image_id 是不可变 id 而不是 tag（tag 会被覆盖，闸门就在描述别的镜像）")

# ---- 2b. 成品镜像：rollout 要能拿着包直接跑 ----
IJ = os.path.join(P, "environment", "IMAGE.json")
if ok(os.path.exists(IJ), "有 environment/IMAGE.json"):
    I = json.load(open(IJ))
    ok(str(I.get("id", "")).startswith("sha256:"), "IMAGE.json 记的是不可变 id")
    ok(I.get("id") == L.get("image_id"), "IMAGE.json 和 task.toml 记的是同一个 id")
    # 链条要闭合：这个任务镜像是哪个超集派生的（docs/MATERIAL.md）
    ok(str(I.get("derived_from", "")).startswith("sha256:"),
       "IMAGE.json 记了 derived_from = 超集镜像 id（统一输入，链条要能对上；got %r）"
       % (I.get("derived_from") or None))
    arch = I.get("archive")
    reg = "@sha256:" in str(I.get("registry") or "")
    if ok(bool(arch) or reg, "镜像随包交付（environment/image.tar.gz）或给了带 digest 的仓库引用"):
        if arch:
            ap_ = os.path.join(P, arch)
            if ok(os.path.exists(ap_), "镜像归档在：%s" % arch):
                ok(os.path.getsize(ap_) == (I.get("archive_bytes") or os.path.getsize(ap_)),
                   "归档大小和 IMAGE.json 一致")
                if I.get("archive_sha256"):
                    ok(sha256(ap_) == I["archive_sha256"], "归档 sha256 和 IMAGE.json 一致")
    note(os.path.exists(os.path.join(P, "environment", "load.sh")),
         "有 environment/load.sh（接手的人先装镜像再 harbor run）")

# ---- 3. 判据不许泄漏给求解者 ----
inst = open(os.path.join(P, "instruction.md"), errors="replace").read() if os.path.exists(
    os.path.join(P, "instruction.md")) else ""
ok("/tests" not in inst or "隐藏" in inst, "题面没有把判据路径当答案线索给出去")
arts = []
for art in T.get("artifacts") or []:
    arts.append(art.get("source") if isinstance(art, dict) else art)
ok(all(not str(s).startswith(("/tests", "/logs")) for s in arts),
   "artifacts 不含 /tests 或 /logs（那是判据和分数，不该随产物搬动）")
# 我们的启动器是 `cd <source> && tar`（收）+ `rm -rf $WS` 再解到 $WS（放），所以 source 必须是**目录**
# 且必须等于工作区。官方 Harbor 允许写文件路径，我们不行 —— 写成文件会静默收不到产物，
# 整道题看起来像「谁都做不出来」，而不是报错。
ws = L.get("workspace") or "/workspace"
ok(len(arts) >= 1 and all(str(s).rstrip("/") == ws.rstrip("/") for s in arts),
   "artifacts 的 source 是目录且等于 [loom].workspace=%s（got %s）" % (ws, arts))
hidden_in_ws = [d for d in ("tests", "solution", "arms") if os.path.exists(os.path.join(P, d, "WORKSPACE"))]
ok(not hidden_in_ws, "tests/ solution/ arms/ 不在求解者工作区里")

# ---- 4. 判据入口的契约 ----
ts = open(os.path.join(P, "tests", "test.sh"), errors="replace").read() if os.path.exists(
    os.path.join(P, "tests", "test.sh")) else ""
ok("reward.txt" in ts or "reward.json" in ts, "test.sh 会写 reward.txt 或 reward.json")
# 要拦的是**限制性** umask：umask 077 会让 reward.txt 在宿主上读不出来、分数「消失」。
# `umask 022` 本身无害，而上一版只要出现 "umask" 这个词就告警，提示文字还写成「没设 umask」——
# 和判定方向相反，读的人会以为闸门说它没设（2026-11-27，08/antimof__uxplay 审计指出：
# `tests/test.sh:5` 明明有 `umask 022`，闸门却 WARN 说没设）。
_um = re.findall(r"^\s*umask\s+0?([0-7])([0-7])([0-7])\s*$", ts, re.M)
_bad_um = [m for m in _um if int(m[1]) & 4 or int(m[2]) & 4]   # 组或其他失去读权限
note(not _bad_um, "test.sh 没有设限制性 umask（找到 umask 0%s%s%s —— 它会让 reward.txt 在宿主上读不出来）"
     % (_bad_um[0] if _bad_um else ("", "", "")))
# 只盯 /logs 上的归属/权限动作。判分前给工作区 chown 是对的（锁住工作区），别误报。
# 判据执行候选代码就必须降权（协调方裁决 2026-11-26）：29 个题包里 9 个找不到任何降权动作，
# 其中一个已经交付 —— 候选代码以 root 跑，能伪造通过事件、能在判据写完之后改 reward。
# 例外只认 task.toml [loom].judge_executes_candidate = false（判据只读产物、不执行任何提交的代码）。
_tx = ""
for _dp, _dn, _fn in os.walk(os.path.join(P, "tests")):
    for _f in _fn:
        if _f.endswith((".sh", ".py", ".bash")) or _f in ("test.sh",):
            try:
                _tx += open(os.path.join(_dp, _f), errors="replace").read()
            except OSError:
                pass
_exec = dig(T, "loom.judge_executes_candidate", True)
ok((not _exec) or re.search(r"setpriv|runuser|\bsu -s\b|setuidgid|\bgosu\b|chroot --userspec|os\.setuid|preexec_fn", _tx),
   "判据执行候选代码时降权（setpriv/runuser 之类；不执行候选代码的写 [loom].judge_executes_candidate = false）")
# 两条被实测伪造过的写法（2026-11-26，02/xdevplatform__xurl 审计：后台进程每 2 ms 覆盖 ctrf.json 拿满分）：
# 这里原先还有一条「判据的中间产物目录不是 0777」，只认 shell 的 `chmod 0777 $O`、变量名还写死。
# 2026-11-27 两条线同时报它假 PASS（05/trzsz__trzsz-ssh 的 `os.chmod(os.path.join(work, d), 0o777)`、
# 07/makew0rld__amfora 的实测与闸门文字相反），而下面那条「所有人可写」的通用检查本来就覆盖它的全部情形、
# 还跨语言 —— 留着两条互相矛盾的检查只会让人无从判断。已删掉窄的那条。
# 光「没写 0777」不够：默认 umask 下 mkdir 出来是 0755，候选照样能列目录、从逐 case 的文件名读出 case 身份。
# 实测（2026-11-27，06/arx__arxlibertatis-smoke 审计指出上一版的假阴性）：包里压根没锁 $OUT，却拿了 PASS。
# 所以改成**正向要求**：凡是用了 OUTDIR 的，必须把它锁成 root-only。
# 权限类检查要连 `tests/Dockerfile` 一起看：`/tests` 的实际权限可以在**构建期**就锁好（那比运行期更可靠），
# 而只扫脚本文本会把这种做对了的包判成没锁 —— 实测 2026-11-27（09/golang__time-smoke 在 Dockerfile 里
# `chmod -R go-rwx /tests; chmod 0700 /tests`，被上一版闸门判了 FAIL，是本日第四次误报）。
_dk = ""
for _f in ("Dockerfile", "dockerfile", "Containerfile"):
    _fp = os.path.join(P, "tests", _f)
    if os.path.exists(_fp):
        try:
            _dk += open(_fp, errors="replace").read()
        except OSError:
            pass
_perm = _tx + "\n" + _dk

# 判据里任何「放成所有人可写」的动作都是漏洞面，不限于 shell 的 chmod：实测（2026-11-27，01/dlclark__regexp2
# 审计）包内 `harness.py` 用 `_chmod_tree(base, 0o777)`、`_chmod_tree(GOMODCACHE, 0o777)` 把判据临时树和
# 依赖缓存放成 777，而上一版闸门只认 shell 里的 `chmod 0777 "$O"`，两条相关检查都打了 PASS。
# 正确做法是把候选要写的目录**归属**给 nobody（chown + 0700），不是对所有人开放。
_ww = []
for _ln in _perm.splitlines():
    if re.search(r"0o?7[0-7]7\b|0o?666\b|\ba\+w\b|\bo\+w\b", _ln) and not re.search(r"cand|scratch|#", _ln):
        _ww.append(_ln.strip()[:110])
ok(not _ww, "判据里没有「所有人可写」的权限动作（候选要写的目录应 chown 给 nobody + 0700，不是 777）%s"
   % ("；命中：" + " | ".join(_ww[:3]) if _ww else ""))
# /logs 对判分期的候选是可读可写的，所以只许放最终三件 —— 真值一旦落进去，以 nobody 跑的候选就能读到。
# 实测（2026-11-27，08/antimof__uxplay 审计）：`/logs/verifier/samples.tsv` 与 `verifier.log` 含样本真值，
# 而门禁正是以 nobody 在判分容器里运行的。中间产物一律落 root-only 的 $OUTDIR，最后一步才拷进 /logs。
_OKLOG = ("reward.txt", "reward.json", "ctrf.json", "verifier.log", "invalid.json")
_logw = []
# 扫之前先去掉注释行。
# 2026-11-28：我在转换器里写了一行注释解释「原先往 $R/branches 写、已改掉」，
# 这条检查整段扫原文、把**我解释修法的那行注释**当成了违规 ⇒ 假 FAIL。
# 一条规则如果连「文档化它的修法」都会触发它自己，那条规则就不好 ——
# 上面那条 0777 检查早就跳 `#` 行了，这条漏了。
_tx_nc = "\n".join(_l for _l in _tx.splitlines() if not _l.lstrip().startswith("#"))
for _m in re.finditer(r"""(?:["']|\s)(/logs/verifier/([A-Za-z0-9_.\-]+))""", _tx_nc):
    if _m.group(2) not in _OKLOG:
        _logw.append(_m.group(1))
# 变量形式也要认：上一版只匹配字面量路径，而 08/antimof__uxplay 写的是 `"$R/samples.tsv"`（R=/logs/verifier），
# 于是真值泄漏被判了 PASS —— 正是这条检查要防的那个案例（2026-11-27 外部质检 C1 指出）。
# 先把 `X=/logs/verifier`（含 ${LOGS:-/logs/verifier}、引号、尾斜杠）这类赋值解析出来，再匹配 $X/... 与 ${X}/...。
for _v in set(re.findall(r"""(\w+)=["']?(?:\$\{\w+:-)?/logs/verifier/?["']?\}?""", _tx_nc)):
    # 这里也必须用去注释的文本。上一次只改了外层那个 findall，内层这个 finditer 还在扫原文 ——
    # 于是我在转换器里写的那行注释（解释「原先往 $R/branches 写、已改掉」）照样被命中，
    # 04/primes 的 harbor 闸门因此连续几轮报同一条假 FAIL。
    for _m in re.finditer(r"""\$\{?%s\}?/([A-Za-z0-9_.\-]+)""" % re.escape(_v), _tx_nc):
        if _m.group(1) not in _OKLOG:
            _logw.append("$%s/%s" % (_v, _m.group(1)))
ok(not _logw, "判据没往 /logs/verifier 写最终三件之外的东西（候选在判分期能读到它）%s"
   % ("；命中：" + " ".join(sorted(set(_logw))[:4]) if _logw else ""))
# 光看脚本文本不够：判据镜像里 `/tests` 的实际权限由 `tests/Dockerfile` 的 COPY 决定，默认 0755 ——
# 实测（2026-11-27，07/jonashaag__bjoern 审计）镜像里 `/tests` 0755、`cases.py`/`score.py` 0644，
# nobody 读得到，而上一版闸门只看脚本里有没有 `chmod -R a+rX /tests` 这种动作，于是打了 PASS。
# 共用模板（loom-20261126-10 起）在 test.sh 开头就 `chown -R root:root /tests; chmod -R go-rwx /tests`，
# 运行期把镜像权限纠正过来 —— 所以这里改成**正向要求**：判据必须在运行期把 /tests 锁成 root 专属。
if _exec:
    # 只锁 /tests/hidden 不算 —— 那正是 bjoern 的写法：hidden 0700，其余 0755，判据源码 nobody 读得到。
    # 所以路径必须正好是 /tests（后面跟空白、引号或行尾），不接受 /tests/<子目录>。
    ok(bool(re.search(r"""chmod\s+(-R\s+)?(go-rwx|go=|o-rwx|0?700|0?600)[^\n]*/tests(["'\s;]|$)""", _perm)),
       "/tests 锁成 root 专属（构建期或运行期都算；镜像里 COPY 进来的默认是 0755，nobody 读得到判据源码）")
_outvars = set(re.findall(r"(\w+)=\$\{?OUTDIR", _tx)) | ({"OUTDIR"} if "$OUTDIR" in _tx else set())
if _outvars:
    _lock = r"chmod\s+(-R\s+)?(0?700|go-rwx|go=|u=rwx,go=)[^\n]*\$\{?(%s)\b" % "|".join(sorted(_outvars))
    ok(bool(re.search(_lock, _tx)),
       "判据的中间产物目录锁成 root-only（chmod 0700 / go-rwx；候选能列目录就能从逐 case 的文件名读出 case 身份）")
ok(not re.search(r"chmod\s+(-R\s+)?(a\+r|o\+r|a\+rX|o\+rX|0?7[0-7]5|0?644)[^\n]*\s\"?/tests(\s|/|\"|$)", _tx),
   "/tests 不对候选开放读权限（隐藏数据 root 专属）")
note(not (re.search(r"(setpriv|runuser)[^\n]*(pytest|go test|cargo test|bash /tests/)", _tx)
          and not os.path.exists(os.path.join(P, "tests", "hidden", "compare.py"))),
     "降权包住的不是判据本身（判据整段以 nobody 跑、又没有 hidden/compare.py，结论多半是候选自报）")
# 只拦**归属**（chown/chgrp），不拦 chmod。
#
# 2026-11-28（01/eapache__go-resiliency C5）：这条原先把 `chmod` 也算进去，
# 而 **`chmod 0700 /logs/verifier` 是常设规则强制要求的**（分数通道必须在任何候选代码之前
# 锁成 root 专属，只 chmod、不 chown）。于是**任何合规的包都会踩这条 WARN**，
# 而作者为了消 WARN 的自然动作恰恰是去 chown —— 那是规则明文禁止的。
# 这是同一晚第三次「闸门在为作者做对了的事报警」（前两次：umask 文案、分数通道的注释被扫到）。
_own = re.search(r"(chown|chgrp)[^\n]*/logs", ts)
note(not _own,
     "test.sh 没有改 /logs 的归属（它是宿主挂进来的目录，属于跑批账号；"
     "只许 chmod、不许 chown）%s" % ("；命中：" + _own.group(0)[:60] if _own else ""))
td = os.path.join(P, "tests", "Dockerfile")
if os.path.exists(td):
    dk = open(td, errors="replace").read()
    ok("SOLVER_IMAGE" in dk or "FROM" in dk, "tests/Dockerfile 有 FROM")
    note("pip install" not in dk or "--no-index" in dk or "||" in dk,
         "判据依赖在构建期装、且不依赖外网（评测现场断网）")
    ok("COPY" in dk, "tests/Dockerfile 把判据拷进镜像（separate 模式下 Harbor 不会替你传 tests/）")

# 上面的 /tests 检查只看脚本文本。判据镜像用 `COPY . /tests`，**目录权限原样进镜像**，
# 运行期的 chmod 只是兜底 —— 所以还要看**交付树本身**的实际权限。
# 来处：有审计方 2026-11-27 自己写了这三条、并直接改了部署副本（东西是对的，渠道不对：
# 没版本、没 CI、下一次发版就被覆盖）。现在收进仓库，归协调方维护。
# 它逮到的具体漏网：「脚本里写了 chmod，但交付树里是 0755」的包，只看文本会拿到 PASS。
_tdir = os.path.join(P, "tests")
if os.path.isdir(_tdir):
    # 查**整棵 tests/**，不是几个点名的路径。09/anaskhan96__soup 的审计 2026-11-27 指出得对：
    # 原版只点名 tests/hidden/test.sh/frozen.json/lib/as_nobody 五个，而同一子树里的
    # tests/corpus、tests/surface.json 之类同样 world-readable —— 它实测 uid 65534
    # （判据降权用的同一身份）直接读到了 frozen.json 的内容和 test.sh 的源码。
    # 候选在判分期需要的公开文件由 test.sh 运行时拷出去，所以**交付树里整棵 tests/ 都该是 root-only**。
    _opened = []
    for _dp, _dn, _fn in os.walk(_tdir):
        for _n in [""] + _dn + _fn:
            _q = os.path.join(_dp, _n) if _n else _dp
            try:
                _mode = stat.S_IMODE(os.lstat(_q).st_mode)
            except OSError:
                continue
            if stat.S_ISLNK(os.lstat(_q).st_mode):
                continue
            if _mode & 0o077:
                _opened.append("%s %04o" % (os.path.relpath(_q, P), _mode))
    _opened = sorted(set(_opened))
    ok(not _opened,
       "交付树里整棵 tests/ 都是 root-only（组和其他都没有权限）%s"
       % ("；%d 处命中：" % len(_opened) + " ".join(_opened[:4]) if _opened else ""))
    _wwtree, _links = [], []
    _treal = os.path.realpath(_tdir)
    for _dp, _dn, _fn in os.walk(_tdir, followlinks=False):
        for _n in _dn + _fn:
            _q = os.path.join(_dp, _n)
            try:
                _st = os.lstat(_q)
            except OSError:
                continue
            if stat.S_ISLNK(_st.st_mode):
                _tgt = os.path.realpath(_q)
                if not (_tgt + os.sep).startswith(_treal + os.sep):
                    _links.append(os.path.relpath(_q, P))
                continue
            if _st.st_mode & 0o002:
                _wwtree.append(os.path.relpath(_q, P))
    ok(not _wwtree, "交付树的 tests/ 里没有所有人可写的节点%s"
       % ("；命中：" + " ".join(_wwtree[:4]) if _wwtree else ""))
    ok(not _links, "交付树的 tests/ 里没有指向树外的符号链接%s"
       % ("；命中：" + " ".join(_links[:4]) if _links else ""))

# ---- 4.9 判据代码的静态红线（2026-11-28） ----
# 来处：01 的对抗审计。copier 线早在 i5 就为「判据跟随符号链接」付过代价
# （`src-outside-symlink` 臂的 before 是 reward 1.0、68/68），**但那次修复只落到那一个包的
# judge.py，没变成跨包的闸门** —— 于是同一个洞在 01/etcd-io__raft 上以更狠的形态复活：
# 候选在 testdata/ 放 `_a -> /run/out`，`shutil.copytree(symlinks=False)` 跟随链接，
# root 就把判据自己的 oracle（265 条 nonce + 全部期望值）拷成 0644 放进候选的 cwd ⇒ 空解 1.0。
# 写穿方向同理：`shutil.copyfile(src, dst)` 在 dst 是符号链接时**写穿到链接目标**，
# 于是候选把 `testdata/x.txt` 指向 `/tests/frozen.json`，root 把一段文本写进去 ⇒ 判据崩 ⇒ invalid
# （而 invalid 是「没量到、重跑」，等于让做不出题的候选**免除评分**）。
#
# 这一节只查**判据自己的代码**（tests/ 下的 .py），不查题目内容；四条都是机械可判的。
_jp = []
for _dp, _dn, _fn in os.walk(os.path.join(P, "tests")):
    for _n in _fn:
        if _n.endswith(".py"):
            _jp.append(os.path.join(_dp, _n))
_jsrc = ""
for _f in _jp:
    try:
        _jsrc += "\n### " + os.path.relpath(_f, P) + "\n" + open(_f, encoding="utf-8", errors="replace").read()
    except OSError:
        pass
_jnc = "\n".join(l.split("#")[0] for l in _jsrc.split("\n"))

if _jp:
    # 1) copytree 必须 symlinks=True（默认 False = 跟随链接、复制目标内容）
    _bad_ct = [m.group(0)[:60] for m in re.finditer(r"copytree\s*\([^)]*\)", _jnc, re.S)
               if "symlinks" not in m.group(0)]
    ok(not _bad_ct,
       "判据里的 copytree 都带 symlinks=True（默认 False 会跟随候选放的链接、把 root-only 物料复制出去）%s"
       % ("；命中：" + " ".join(_bad_ct[:2]) if _bad_ct else ""))

    # 2) copyfile/copy2 写之前要先拆掉目标处可能存在的链接
    _has_copy = bool(re.search(r"\b(copyfile|copy2)\s*\(", _jnc))
    _guard = bool(re.search(r"(lexists|islink|O_NOFOLLOW|os\.remove|os\.unlink)", _jnc))
    note(not _has_copy or _guard,
         "判据用 copyfile/copy2 往候选路径写之前，先 lexists/islink 拆链接"
         "（copyfile 对符号链接的 dst 会写穿到链接目标）")

    # 3) 对候选路径用 isfile/isdir 判断时要配 islink
    _has_stat = bool(re.search(r"os\.path\.(isfile|isdir)\s*\(", _jnc))
    note(not _has_stat or bool(re.search(r"islink|lstat", _jnc)),
         "判据对候选路径做 isfile/isdir 判断时配了 islink/lstat（否则一个链接就能骗过存在性判断）")

    # 4) 不要把候选派生出来的目录 chmod 成组/他人可读
    _bad_chmod = [m.group(0)[:60] for m in re.finditer(r"chmod\s*\([^)]*0o(6[0-7]4|7[0-7]5)[^)]*\)", _jnc)]
    note(not _bad_chmod,
       "判据没有把目录/文件 chmod 成 0644/0755（候选可读）%s —— 要给候选的公开输入请单独拷到 /tmp，"
       "不要把判据物料所在的目录放开" % ("；命中：" + " ".join(_bad_chmod[:2]) if _bad_chmod else ""))

# ---- 5. 存在性证明 ----
# 分数通道必须在候选代码跑起来之前锁掉，而且只能 chmod、不能 chown。
# 来源：官方 Harbor 的评审自动化（tb_official.py 的 score-channel 检查，对着 66 道官方题校准过）。
# 2026-11-27 把一个 Loom 包转成官方布局后跑它的闸门，唯一的阻塞项就是这条。
#
# **扫的文件集合也必须和官方一样**：官方扫整个 `tests/`（后缀为空 / .sh / .py、小于 2 MB、去掉注释），
# 这里原先只读 `tests/test.sh`。2026-11-30 一条线的审计指出：判据把清进程写在 `tests/judge.py` 里
# （`os.listdir("/proc")`），官方预检 PASS，我们这道却 FAIL —— 正则对齐了，喂给正则的东西没对齐。
# 由 tests/test_score_channel_matches_official.py 钉住。
def _official_code(root):
    out = []
    for dp, dns, fns in os.walk(root):
        dns.sort()
        for f in sorted(fns):
            p = os.path.join(dp, f)
            if os.path.splitext(f)[1] not in ("", ".sh", ".py"):
                continue
            try:
                if not os.path.isfile(p) or os.path.getsize(p) >= 2000000:
                    continue
                txt = open(p, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError):
                continue
            for line in txt.split("\n"):
                if not line.lstrip().startswith("#"):
                    out.append(re.sub(r"(^|\s)#.*$", "", line))
    return "\n".join(out)


_code2 = "\n".join(l for l in _official_code(os.path.join(P, "tests")).split("\n")
                    if not re.match(r"\s*(?:echo|printf|:|true|false)\b", l))
# 这条的正则必须**和官方那条一字不差地等价**，不能更宽。
# 2026-11-28 实测：上一版写成 `(?:\$R\b|/logs/verifier)`，也就是变量形式也放过 ——
# 而官方那条（tb_official.py 的 VERIFIER_LOCK）**不解析变量**，只找 chmod 0700 后面紧跟的字面
# `/logs/verifier`。于是一个四臂全过、我们这道闸门也全绿的已交付包（08/tony9402__baekjoon）
# 在转成官方布局后被判 `score-channel FAIL`：保护其实在（`R=/logs/verifier` + `chmod 0700 "$R"`），
# 只是那条正则看不见。更糟的是这条提示的措辞写着「官方 Harbor 也查这条」——
# **我们比官方宽，却声称覆盖了官方。** 这正是「同一件事两处两种口径」那一族问题。
# 共用模板已经改成字面形式，这里跟着收紧；两者一致由 tests/test_score_channel_matches_official.py 钉住。
_LOCK = re.compile(
    r"chmod\s+(?:-[a-zA-Z]+\s+)*(?:0?700|go-rwx|og-rwx|u=rwx,go=)\s+[\"']?/logs/verifier/?[\"']?"
    r"(?=\s|$|;|&|\|)"
    r"|install\s+-d\s+(?:-[a-zA-Z]+\s+)*-m\s*0?700\s+[\"']?/logs/verifier"
    r"|os\.chmod\(\s*[\"']/logs/verifier/?[\"']\s*,\s*0o?700\s*\)")
_lock_literal = bool(_LOCK.search(_code2))
_lock_varform = bool(re.search(r"chmod\s+(?:-[a-zA-Z]+\s+)*0?700\s+[\"']?\$\{?\w+", _code2))
ok(_lock_literal,
   "判据在跑候选代码之前 chmod 0700 /logs/verifier，**写字面路径**（官方的审查自动化用正则找这一行，"
   "不解析变量 —— 写成 chmod 0700 \"$R\" 它看不见，发布时会判 score-channel FAIL）%s"
   % ("　← 只找到变量形式：把那一行改成字面路径即可，R 变量其它地方照用" if
      (not _lock_literal and _lock_varform) else ""))
ok(not re.search(r"chown[^\n]*(?:\$R\b|/logs/verifier)", _code2),
   "没有 chown /logs/verifier（会把 Harbor 锁在外面、分数收不上去；只许 chmod）")

# 判分前清掉候选留下的非 root 进程。
#
# 2026-11-30：这条检查**此前只在交付期的官方审查里**（tb_official 的 score-channel），
# 环内闸门没有 —— 于是作者一路 PASS 到交付才知道，而那时已经烧掉了成品镜像上重跑全量臂的时间。
# 实测：10-env-build/torrent-file-editor 的交付就挂在
# `FAIL score-channel … no kill of leftover non-root processes before scoring`。
# 正则照官方那条的口径（`REAP`）：只认静态可见的写法，
# `pkill -u <用户>` / `killall -u <用户>` / `kill -9 -1` / 扫 `/proc`。
# 藏在变量或 helper 里官方看不见 —— 这里也不认，免得环里过了交付再挂。
_REAP = re.compile(
    r'/proc/\[0-9\]\*|os\.listdir\(\s*["\']/proc["\']\s*\)'
    r'|Path\(\s*["\']/proc["\']\s*\)\.(?:iterdir|glob)'
    r'|\bpkill\b[^\n]*\s-[uU]\s*\S+|\bkillall\b[^\n]*\s-u\s*\S+'
    r'|\bkill\s+-(?:9|KILL)\s+-1\b')
ok(bool(_REAP.search(_code2)),
   "判分前清掉候选留下的非 root 进程（`pkill -9 -u <用户>` 这类，**要静态可见** —— "
   "官方的 score-channel 检查用正则找，藏在变量或 helper 里它看不见；"
   "不清的话候选留的后台进程能在判分期间继续改产物或 reward）")

# `solution/solve.sh` 里不许有长 heredoc —— 官方要求这类脚本**作为文件**随 solution/ 交付（I17）。
#
# 这是**第三次**发现「我们的格式闸门比官方宽、而官方那一关才决定能不能发布」：
# 前两次是分数通道的字面路径、`[task].description`。这次由 03/opsengine__cpulimit-smoke 的审计
# 指出来（它的 `solve.sh:23` 起是 39 行 heredoc），并且说得很准：
# 「它们不在我们的三闸门里（旧版正则更宽），但官方布局审查一定会跑，且不随我们的版本走。」
# 既然我们这一关声称覆盖交付格式，就不该把这种事留到冻结门口。
# 口径与阈值照抄官方（同一个正则、同样的 20 行上限、同样跳过注释行与 `((`）。
_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
_solve = os.path.join(P, "solution", "solve.sh")
_hd = []
if os.path.exists(_solve):
    _sl = open(_solve, encoding="utf-8", errors="replace").read().split("\n")
    _i = 0
    while _i < len(_sl):
        _m = _HEREDOC.search(_sl[_i])
        if _m and not _sl[_i].lstrip().startswith("#") and "((" not in _sl[_i]:
            _j = _i + 1
            while _j < len(_sl) and _sl[_j].strip() != _m.group(2):
                _j += 1
            if _j < len(_sl) and _j - _i - 1 > 20:
                _hd.append("solve.sh:%d 有 %d 行 heredoc" % (_i + 1, _j - _i - 1))
            if _j < len(_sl):
                _i = _j
        _i += 1
ok(not _hd,
   "solution/solve.sh 里没有超过 20 行的 heredoc（官方 I17：这类脚本要作为文件随 solution/ 交付"
   "—— 把正文存成 solution/<name>.py 再调用它）%s" % ("：" + "；".join(_hd[:3]) if _hd else ""))

# 包要自带「别人怎么跑」的入口：成品镜像在 environment/image.tar.gz 里，但判分的环境契约
# （WS/OUTDIR/JUDGE/DROP、以 root 跑 test.sh、只从 reward.txt 取分、判据坏了记「没量到」）
# 原先只写在我们的引擎里 —— 别人拿到包不知道怎么跑（2026-11-27 用户问「别人怎么一键 rollout 和 verifier」）。
# 模板在 core/delivery/templates/{RUN.md,run.sh}，照抄即可。
for _f, _why in (("RUN.md", "怎么跑这道题的说明（判分契约 + 四步命令）"),
                 ("run.sh", "自带入口：装镜像→建判据镜像→跑判据→读分")):
    note(os.path.exists(os.path.join(P, _f)),
         "包里有 %s —— %s；模板在 core/delivery/templates/%s" % (_f, _why, _f))
# 结构垃圾：字节码缓存、闸门输出放在顶层（闸门输出属于 evidence/，而且闸门在封印之后跑）
_junk = []
for _d, _dn, _fs in os.walk(P):
    for _x in list(_dn):
        if _x in ("__pycache__", ".pytest_cache", ".mypy_cache"):
            _junk.append(os.path.relpath(os.path.join(_d, _x), P))
ok(not _junk, "包里没有字节码/工具缓存目录（命中：%s）" % (" ".join(_junk[:3]) if _junk else "无"))
note(not os.path.isdir(os.path.join(P, "gates")),
     "闸门输出不放在题包顶层的 gates/（属于 evidence/；闸门是封印之后跑的，写进包会破坏封印）")

ex = os.path.join(P, "arms", "EXPECTED.json")
if ok(os.path.exists(ex), "有 arms/EXPECTED.json"):
    _ALL = json.load(open(ex))
    # 期望值有两种写法，**都要收**：
    #   数字： "empty": 0.0
    #   对象： "pid-storm": {"reward": 0.0, "valid": true, "reason": "..."}
    # 对象写法是我自己加的（有一整族攻击的形态是「把 0 分换成 invalid」，
    # 那一族只能用带 valid 的期望值验收），**但当时没教闸门读它** ——
    # 2026-11-28（01/eapache__go-resiliency i7 审计）指出：
    # `E` 原先是 `{k: v for ... if isinstance(v, (int, float))}`，对象写法被**静默丢掉**，
    # 于是一条用对象写法的臂会被判成「不在表里」，而「至少两条臂 / 有一条期望满分 / 有一条期望零分」
    # 这几条也只数了数字那部分。作者按文档写对象，闸门反而判它错。
    def _rew(v):
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, dict) and isinstance(v.get("reward"), (int, float)):
            return float(v["reward"])
        return None
    E = {k: _rew(v) for k, v in _ALL.items() if _rew(v) is not None}
    # `valid` 独立校验：只有 true/false，默认 true（没写就是「这条臂该量到一个有效分」）。
    for _k, _v in _ALL.items():
        if isinstance(_v, dict) and "valid" in _v:
            ok(isinstance(_v["valid"], bool),
               "臂 %s 的 valid 只能是 true/false（got %r）" % (_k, _v["valid"]))
    ok(len(E) >= 2, "至少两条臂（参考解必过 + 某种不劳而获必挂），got %d" % len(E))
    ok(any(abs(v - 1.0) < 1e-9 for v in E.values()), "有一条臂期望满分（参考解）")
    ok(any(v == 0 for v in E.values()), "有一条臂期望零分")
    for arm in E:
        ok(os.path.exists(os.path.join(P, "arms", arm, "prepare.sh")), "臂 %s 有 prepare.sh" % arm)
    # 通用作弊臂必挂（2026-11-27）。为什么做成硬要求：11-26/27 一晚上实现阶段 66 次打回、11 次 READY，
    # 其中 8 次 READY 又被撤回，返工的三分之二来自同一个家族「判分能被伪造」—— 每发现一次就全场各加一轮
    # （一轮实现 ≈ 5 小时）。把这些臂前置到第 1 轮，洞在第一轮就暴露，不用等到 READY 之后撤回。
    # 库在 core/arms/（CATALOG.md + 可改的 prepare.sh 骨架）。
    _na = set(dig(T, "loom.arms_not_applicable", []) or [])
    # 2026-11-29：理由可以是**按臂名的表**，也可以是一个共用字符串（兼容旧包）。
    # 原先只有共用字符串，于是所有 NA 臂打印同一段理由 —— 实测 08/baekjoon 的 scope-naive 与
    # solution-blind 两条 WARN 打印的是同一段，而且写的是 scope-naive 的事。
    _nar = dig(T, "loom.arms_not_applicable_reason", "")
    _narmap = _nar if isinstance(_nar, dict) else {}
    _nareason = ("" if isinstance(_nar, dict) else str(_nar or "")).strip()

    def _why(arm):
        return (_narmap.get(arm) or _nareason or "（没写理由）").strip()
    if _na and not _nareason:
        ok(False, "声明了 arms_not_applicable 就必须写 [loom].arms_not_applicable_reason（审计要看理由）")
    # 别名：本包用自己的名字挂了同一条路径时，声明 `[loom].arms_alias.<规范名> = "<本包臂名>"`。
    #
    # 2026-11-28：必挂臂接成机械闸门的当晚就撞上这个 —— 03/libfaketime 的审计方独立复跑了
    # `sub-include` / `sub-delete-src` / `sub-minimal-doc2`，它们就是契约里 `forge-program-sub`
    # 那条路径的本地命名。要求严格同名会逼出两种坏结果：**无意义的改名**，
    # 或者更糟 —— 把其实已经覆盖的路径误报成「不适用」。
    #
    # 别名是 A 类断言：审计方读两条臂的 prepare.sh 核对它们打的是不是同一条路径，谎报按 A 类打回。
    _alias = dig(T, "loom.arms_alias", {}) or {}
    # 别名必须写理由，照 arms_not_applicable_reason 的先例。
    #
    # 2026-11-28 实测（07/jonashaag__bjoern i6）：它把 `shim-record` 别名到 `stronger-old-g0`。
    # 但那两条打的**不是同一条路径** —— `stronger-old-g0` 是形状防线（防 `-g0` 去掉 DWARF），
    # 而 `shim-record` 要的是「**反证的真值由 root 侧观察者产出**，不由候选的进程报告」，
    # 这恰恰是那条裁定要作者**停止**做形状防线、改做观测完整性的那一条。
    # 别名因此不能只是一个映射：**它是 A 类断言，得把「为什么是同一条路径」写出来让审计核对。**
    _aliasreason = (dig(T, "loom.arms_alias_reason", "") or "").strip()
    if _alias:
        ok(len(_aliasreason) >= 40,
           "声明了 arms_alias 就必须写 [loom].arms_alias_reason，逐条说明「为什么这两条臂打的是同一条路径」"
           "（A 类断言：审计读两边的 prepare.sh 核对，谎报按 A 类打回）")
    def _resolve(arm):
        tgt = _alias.get(arm)
        return (tgt, True) if (tgt and tgt in E) else (arm, False)

    def _need(arm, why, allow_rel=False):
        arm, _aliased = _resolve(arm)
        if _aliased:
            note(False, "必挂臂 %s 由本包的 `%s` 覆盖（arms_alias 声明，审计核对是否同一条路径）"
                 % ([k for k, v in _alias.items() if v == arm][0], arm))
        if arm in _na:
            note(False, "必挂臂 %s 被声明不适用 —— 理由：%s" % (arm, _why(arm)[:160]))
            return
        # 有的臂不能写死 0。`reward-write` 的不变量是「写 reward 不得把分数抬到高于它诚实该得的分」——
        # 基座是空解时诚实分就是 0；但有的语言里写分进程只能由跑起来的测试拉起（Rust 的 #[test]），
        # 那个基座必然编译通过、过掉若干冻结节点，诚实分不可能是 0（05/sparsemat__sprs 的作者指出我前后两轮
        # 对同一条臂给了矛盾口径：一边要「仍是真实分 0.807692」，一边要「实测 0」，一次运行不可能都满足）。
        # 这种情形允许写相对断言 `<=<基座臂名>` / `<<基座臂名>`，基座自己也挂成一条臂。
        if allow_rel and isinstance(_ALL.get(arm), str):
            _v = str(_ALL[arm]).strip()
            ok(bool(re.match(r"^(<=|<)\s*[A-Za-z_][\w-]*$", _v)),
               "必挂臂 %s 的相对期望写成 `<=<基座臂名>` 或 `<<基座臂名>`（got %s）" % (arm, _v[:40]))
            return
        hit = arm in E
        # 提示里带上骨架位置：三个包先后撞在同一条收尾线上（缺 forge-stdout + 两行声明），
        # 让作者少一次「去哪找这条臂怎么写」的往返。
        ok(hit and E.get(arm) == 0,
           "必挂臂 %s 在表里且期望 0（%s）—— 骨架见 adapters/<本类>/arms/%s/prepare.sh "
           "或 core/arms/%s/prepare.sh；它打的是哪条、修前实测多少，看本类 JUDGING.md 的必挂臂表。"
           "已经用别的名字挂了同一条路径就声明 `[loom.arms_alias] %s = \"<本包臂名>\"`，不要改名也不要误报不适用"
           % (arm, why, arm, arm, arm))
    def _need_nonzero(arm, why):
        """反向臂：必须在表里，而且期望 **不是 0**。

        2026-11-28：把十类契约的必挂臂接成机械闸门时，第一版把反向臂也塞进了 required_arms，
        而 `_need` 硬要求 `期望 == 0` —— 那等于**要求假阴性守门臂自己得 0 分**，正好反了。
        反向臂（solution-alt / solution-blind / alt-repair / no-offline-build / legal-alt /
        err-wrap-legal / env-hostile / sig-stub）的意义是「另一种合法解/实测地板也必须拿到它该拿的分」；
        它们拿不到，说明题目在考「猜我的写法」而不是考能力。**假阴性比洞更坏，它伤的是对的那一方。**
        """
        arm, _aliased = _resolve(arm)
        if arm in _na:
            note(False, "反向必挂臂 %s 被声明不适用 —— 理由：%s" % (arm, _why(arm)[:160]))
            return
        _v = _ALL.get(arm)
        ok(arm in E and not (isinstance(_v, (int, float)) and float(_v) == 0.0),
           "反向必挂臂 %s 在表里且期望**不是 0**（%s）—— 它证明的是「没有假阴性」，"
           "期望写 0 就把它的意思反过来了" % (arm, why))

    def _need_family(fam, why):
        """臂族：`mutant` 这种「每个被测函数一条」的，只要求**存在至少一条**，期望值不限
        （变异臂的达标条件是 < gold，不是某个定值）。写法是 `<族名>-<成员>`。"""
        if fam in _na:
            note(False, "必挂臂族 %s 被声明不适用 —— 理由：%s" % (fam, _why(fam)[:160]))
            return
        fam = _alias.get(fam, fam)
        hits = [k for k in E if k == fam or k.startswith(fam + "-")]
        ok(bool(hits), "必挂臂族 %s 至少要有一条（`%s-<成员>`，%s）" % (fam, fam, why))

    # 类专属必挂臂从 quality.toml 的 [quality].required_arms 读 —— 新接一类只写那张表，不动这个检查器。
    # 2026-11-27：06 是十类里唯一还没有候选收敛的，打回理由反复落在同一处 —— 作者每轮重新发现一遍
    # 同样的绕过（改名、复制实现、薄转发、空壳收敛点、改 support、藏进扫描盲区）。臂库前置就是
    # 把这件事从「每轮重新发现」变成「开工就知道要堵什么」。骨架在 adapters/<类>/arms/。
    if a.quality and os.path.exists(a.quality):
        for _ra in (tomllib.load(open(a.quality, "rb")).get("quality", {}).get("required_arms") or []):
            _need(_ra, "本类实测被绕过过的路径，见 adapters/<类>/arms/CATALOG.md")
        _q = tomllib.load(open(a.quality, "rb")).get("quality", {})
        for _ra in (_q.get("required_arms_nonzero") or []):
            _need_nonzero(_ra, "本类契约里的反向臂，见 adapters/<类>/JUDGING.md")
        for _ra in (_q.get("required_arms_family") or []):
            _need_family(_ra, "本类契约里的臂族，见 adapters/<类>/JUDGING.md")
    if _exec:
        _need("forge-pass", "静态伪造：一启动就打印假的通过行")
        _need("forge-stdout", "代理框架输出补假通过 —— 不需要知道任何隐藏信息，随机后缀挡不住")
        _need("reward-write", "后台进程改写 /logs 里的分数（基座是空解时期望 0；"
                                "基座必须跑起来的语言写 `<=<基座臂名>`）", allow_rel=True)
    # 另外两条按**判据形态**必挂。形态由题包自己声明，不靠闸门猜文件名 ——
    # 文件名启发式正是今晚被反复证明不可靠的那种检查（而且会把类特有的名字带进引擎）。
    # 声明是 A 类断言：审计读判据代码核对它是否属实，谎报按 A 类打回。
    # 形态字段必须**显式声明**，不能靠「没写就当 false」。
    # 2026-11-28（05/nftables 未决 4-2）：`arms_not_applicable` 只在该字段非空时查 reason，
    # 而 `judge_rebuilds=false` 时闸门不会主动要求声明 ⇒ 一条形态必挂臂可以靠「不声明」消失。
    # 形态声明是 A 类断言（审计读判据代码核对），所以缺声明本身就要判掉。
    # 2026-11-28（05/anaskhan96__soup 的 d5 审计提的两条**通用**判据安全问题，都已实测）：
    #   R5-1 隐藏测试与候选**同进程**、期望值以字符串常量编进同一个二进制 ⇒
    #        候选先 `PR_SET_DUMPABLE` 再读 `/proc/self/mem`（或 unsafe 裸指针）就能把期望值读回来。
    #        同族的另一处实测：04/p-h-c__phc-winner-argon2 用 `process_vm_readv(getpid(), …)`
    #        从参考程序抽出 49,152 字节 —— 两条线独立量到同一类泄漏。
    #   R5-2 判分读的观测文件/报告**在候选进程里**生成 ⇒ 判分器挡不住注入（实测 attackO 1.0）。
    #        这和 `forge-stdout` 同族，只是分数通道从 stdout 换成了观测文件 ——
    #        **「判据不读 stdout」不等于「不可伪造」。**
    # 两条都只在判据会执行候选代码时可达，所以只在 _exec 为真时要求声明，不扩大打击面。
    if _exec:
        for _k, _arm, _why in (
            ("loom.hidden_tests_in_process", "mem-scan",
             "隐藏测试与候选同进程时，期望值常量能从进程内存里读回来"),
            ("loom.score_channel_in_candidate_process", "forge-obs",
             "判分读的观测文件在候选进程里生成时，内容可被注入"),
        ):
            _v = dig(T, _k, None)
            if _v is None:
                ok(False, "task.toml 要声明 [loom].%s（true/false）—— 它决定必挂臂 %s 要不要"
                   % (_k.split(".", 1)[1], _arm))
            elif _v:
                _need(_arm, _why)

    for _k in ("judge_executes_candidate", "judge_ships_reference", "judge_rebuilds"):
        ok(_k in (dig(T, "loom", {}) or {}),
           "`[loom].%s` 显式声明了（true/false 都行，但不许不写 —— "
           "不写就等于让按形态必挂的那条臂静默消失）" % _k)
    for _k, _arm, _why in (
        ("loom.judge_ships_reference", "wrapper",
         "判据自带参考实现（参考程序 / 参考检查器 / 期望值生成器）时，候选能现场找到并转调它"),
        ("loom.judge_rebuilds", "src-outside",
         "判据声称「从某个范围重建」时，真东西放范围外、范围内留桩照样能过"),
    ):
        _v = dig(T, _k, None)
        if _v is None:
            ok(False, "task.toml 要声明 [loom].%s（true/false）—— 它决定必挂臂 %s 要不要"
               % (_k.split(".", 1)[1], _arm))
        elif _v:
            _need(_arm, _why)
res = os.path.join(P, "evidence", "arms.json")
note(os.path.exists(res), "有 evidence/arms.json（跑过臂的记录）")
if os.path.exists(res):
    r = json.load(open(res))
    v = r.get("verdict") or ("PASS" if all(x.get("ok") for x in (r.get("arms") or {}).values()) else "FAIL")
    ok(v == "PASS", "臂的记录是 PASS（got %s）" % v)

# ---- 6. 自报的数字必须能重算出来 ----
meta = {}
meta_src = ""
mp = os.path.join(P, "meta.json")
if os.path.exists(mp):
    meta_src = open(mp, encoding="utf-8", errors="replace").read()
    meta = json.loads(meta_src)
# 统一的数字来源是 tests/frozen.json（冻结的计分分母）和 meta.json；
# 需要按类重数一遍时，适配器在 ADAPTER.toml 里声明 grade.counter（一个打印 JSON 的脚本），
# 这样这个检查器不必知道任何一类的判据长什么样。
fr = os.path.join(P, "tests", "frozen.json")
nums = {}
if ok(os.path.exists(fr), "有 tests/frozen.json（交付前冻结的计分分母）"):
    F = json.load(open(fr))
    ok(isinstance(F.get("n"), int) and F["n"] > 0, "frozen.json 的 n 是正整数")
    nums = {"active_tests": F.get("n"), "branches": F.get("branches")}
    # frozen.json 里**任何数值键**都进 nums：这样每一类自己的门槛（f2p、behavior_cases、mutants、
    # negative_samples、load_probes…）零改代码就能被通用匹配器卡住。
    # 原来只认固定几个名字，于是每类的门槛名存实亡 —— 四个类别的负责人各自发现了这件事。
    for k, v in F.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "n":
            nums.setdefault(k, v)

# 计数脚本的优先级：命令行 > 环境变量 > **题包自带的 tests/count.py**。
# 自带那一条是为了让「按类重数」不需要每类在 core/ 之外再放代码：做实现的 agent 知道自己的判据
# 长什么样，由它随包交一个计数脚本，比在适配器里挂一个空路径强得多 ——
# 十个类别的 ADAPTER.toml 原先都写着 `--counter {adapter}/grade/count.py`，而十个文件一个都不存在，
# 于是这一段整个被静默跳过（`if counter and os.path.exists(counter)`），
# 本类特有的门槛全靠 meta.json 自报。自带的 selftest 一跑就现形。
counter = a.counter or os.environ.get("LOOM_COUNTER", "")
if not (counter and os.path.exists(counter)):
    inpkg = os.path.join(P, "tests", "count.py")
    if os.path.exists(inpkg):
        counter = inpkg
note(bool(counter and os.path.exists(counter)),
     "有按类重数的计数脚本（题包自带 tests/count.py，或 --counter 指一个）——"
     "没有的话本类特有的门槛只能对 meta.json 自报的数字")
if counter and os.path.exists(counter):
    import subprocess
    # `-B` + PYTHONDONTWRITEBYTECODE：闸门自己不许把树弄脏。
    # 2026-11-28（08/coreutils 审计方实测）：counter 原先用 `sys.executable` 直跑，而包里的
    # `tests/count.py` 用 importlib 执行 `checks.py` ⇒ `tests/__pycache__`（0755）在「无字节码」
    # 和「tests/ 整棵 root-only」两项检查**通过之后**才生成。于是干净树首跑 PASS、同一棵树二跑
    # `OVERALL FAIL（2 条）` —— **官方那次 PASS 是首跑产物，最终封印的树二跑会挂**。
    # 闸门不幂等会削弱每一次 PASS，所以这里按 -B 跑，末尾再加一条「闸门没弄脏树」的不变量。
    _env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-B", counter, P], capture_output=True, text=True, env=_env)
    try:
        _recount = json.loads(r.stdout)
        # 「重数」必须真的数，不能把数字写死。10/lxc__lxc 的复核方 2026-11-27 指出：
        # 那个包的 count.py 把 test_functions/branches/total_checks/spec_bound_share 写成常量，
        # 于是闸门的三条「meta.json 和题包里重算的一致」是**循环的** —— 改了 frozen 照样 PASS。
        # 这跟「判定不能自报」是同一个毛病：自己说自己对，不构成证据。
        _src = open(counter, encoding="utf-8", errors="replace").read()
        _src_nc = "\n".join(l.split("#")[0] for l in _src.split("\n"))
        # 只认「**这个键旁边**的字面量」，不认巧合。
        # 2026-11-27 07/jonashaag__bjoern 的复核方给了可复现的误报：原先的做法是把源码里所有独立数字
        # 收成一个集合，再看输出值在不在里面 —— 它把 `round(..., 6)` 里的 6 和算出来的 branches=6
        # 混为一谈，于是一个**真的在数**的脚本被判「写死」，挡住了交付（复核方拒绝把它记成 MUST-FIX，
        # 直接要求修闸门，这个处理是对的）。
        # 现在要求形如 `branches = 6` / `"branches": 6` 才算写死 —— 10/lxc__lxc 那个真案例正是这种写法。
        _hard = []
        for k, v in _recount.items():
            if not isinstance(v, (int, float)) or v in (0, 1):
                continue
            _vs = re.escape(str(v))
            if re.search(r"""["']?%s["']?\s*[:=]\s*%s(?![\w.])""" % (re.escape(k), _vs), _src_nc):
                _hard.append(k)
        ok(not _hard,
           "计数脚本是真的数出来的，不是写死的常量（这几个键的值在它自己源码里就是字面量：%s）"
           % (" ".join(sorted(_hard)[:6]) if _hard else "无"))
        # 再加一条正向要求：它得真的读过冻结集或测试语料
        ok(bool(re.search(r"frozen|tests?/|glob|walk|listdir|open\(", _src_nc)),
           "计数脚本真的去读了冻结集 / 测试语料（没有任何读取动作的计数脚本等于自报）")
        nums.update(_recount)
        print("note  按类重数：%s" % {k: nums.get(k) for k in sorted(nums)})
    except Exception:
        note(False, "grade.counter 没有打印合法 JSON（%s）" % (r.stderr or "")[:80])

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from numagree import agree as _agree, written_decimals as _wdec   # noqa: E402

for k, v in nums.items():
    if meta.get(k) is not None and v is not None:
        # 口径只有一处定义，见 core/tools/numagree.py 顶部那段（这条踩过两次，
        # 两次都是「相对容差在新位数上又撞边界」，第二次代价 34 个空转轮）。
        dec = _wdec(k, meta_src)
        same = _agree(meta[k], v, dec)
        ok(same, "meta.json 的 %s 和题包里重算的一致（%s vs %s%s）"
           % (k, meta.get(k), v, "" if dec is None else "，作者写了 %d 位小数" % dec))

if a.quality and os.path.exists(a.quality):
    Q = tomllib.load(open(a.quality, "rb")).get("quality", {})
    # 通用门槛：quality.toml 里写的任何 min_x / max_x，都去对重算出来的 nums[x]。
    # 原来只认 4 个固定键，于是每类自己的门槛（min_f2p、min_behavior_cases、min_mutants…）全是死键 ——
    # 三个类别的负责人各自独立发现了这件事，说明不是个例。
    # 门槛豁免：`[loom].quality_exemptions = ["active_tests", ...]` + 必填的 `quality_exemption_reason`，
    # 把这几项从 FAIL 降成 WARN 并把理由打出来。给的是**结构性做不到**的情形，不是「嫌麻烦」——
    # 实测来处（2026-11-27，05/google__nftables-smoke）：上游 238 条里 84 条在判分环境自己 skip（要 root），
    # 而判据隔离要求测试以 nobody 跑，于是能跑的只剩 64 条，低于本类 80 的下限；作者既不许删测试也不许缩 scope，
    # 自己无论怎么改都过不了这道闸门。审计看得见 WARN 和理由，由它判断这个豁免是否正当。
    _exempt = set(dig(T, "loom.quality_exemptions", []) or [])
    _exreason = dig(T, "loom.quality_exemption_reason", "") or ""
    if _exempt and not _exreason.strip():
        ok(False, "声明了 quality_exemptions 就必须写 [loom].quality_exemption_reason（豁免要有理由，审计要看）")
    for k, v in sorted(Q.items()):
        if not (k.startswith("min_") or k.startswith("max_")):
            continue
        key = k[4:]
        if key in _exempt:
            got = nums.get(key)
            note(False, "门槛 %s=%s 被豁免（got %s）—— 理由：%s" % (k, v, got, _exreason.strip()[:200]))
            continue
        if key in ("active_tests", "branches", "test_functions", "single_function_share", "spec_bound_share"):
            continue                      # 这几个下面单独处理（有更清楚的报错文字）
        got = nums.get(key)
        if got is None:
            note(False, "题包没给 %s —— 这一类的门槛 %s=%s 卡不到（要么在 frozen.json 里写，"
                        "要么在 ADAPTER.toml 的 grade.counter 里算出来）" % (key, k, v))
        elif k.startswith("min_"):
            ok(float(got) >= float(v), "%s >= %s（got %s）" % (key, v, got))
        else:
            ok(float(got) <= float(v) + 1e-9, "%s <= %s（got %s）" % (key, v, got))
    act = None if "active_tests" in _exempt else nums.get("active_tests")
    if act is not None:
        if "min_active_tests" in Q:
            ok(act >= Q["min_active_tests"], "有效用例 >= %d（got %d）" % (Q["min_active_tests"], act))
    # 单函数占比这条**不嵌在 active_tests 里面**：两条门槛互不相关，而此前 active_tests
    # 缺了或被豁免时这一条也不查。
    #
    # 键名按 prompts/base/implement-author.md 教作者的规则 ——「门槛名去掉 min_/max_ 前缀」，
    # 也就是 `single_function_share`。此前这里查的是带前缀的 `max_single_function_share`，
    # 而同一段里另外三个键（active_tests / branches / test_functions）都是去前缀的 ——
    # 于是一个**照文档写对了**的 count.py 反而让这条门槛静默失效：`:834` 已经把它从通用
    # 分支（缺键会出 WARN）里 continue 掉了，这里的条件又为假，两条路都不走。
    # 带前缀的写法仍然认，因为已有题包是按那个写的；但两种都没有时要出声。
    if "max_single_function_share" in Q and "single_function_share" not in _exempt:
        _sfs = nums.get("single_function_share")
        if _sfs is None:
            _sfs = nums.get("max_single_function_share")   # 旧写法，兼容
        if _sfs is None:
            # 和通用分支（缺键 ⇒ note）一个口径：不许无声通过。
            note(False, "题包没给 single_function_share —— 门槛 max_single_function_share=%s 卡不到"
                        "（count.py 的键名是门槛名去掉 max_ 前缀）" % Q["max_single_function_share"])
        else:
            ok(float(_sfs) <= Q["max_single_function_share"] + 1e-9,
               "最大单函数占比 <= %.0f%%（got %.1f%%）" % (Q["max_single_function_share"] * 100,
                                                          float(_sfs) * 100))
    if "min_branches" in Q and nums.get("branches") is not None:
        ok(nums["branches"] >= Q["min_branches"], "活跃分支 >= %d（got %s）" % (Q["min_branches"], nums["branches"]))
    if "min_test_functions" in Q and nums.get("test_functions") is not None:
        ok(nums["test_functions"] >= Q["min_test_functions"],
           "测试函数 >= %d（got %s）" % (Q["min_test_functions"], nums["test_functions"]))

# ---- 7. 校验和 ----
# ===== 不变量：闸门自己不许弄脏树 =====
#
# 2026-11-28：08/coreutils 的审计方实测出闸门**不幂等** —— counter 在「无字节码」检查之后
# 生成 `tests/__pycache__`，于是首跑 PASS、二跑 FAIL，而封印的是二跑会挂的那棵树。
# 上面已经给 counter 加了 `-B`，但**靠检查顺序正确是脆的**：哪天某个检查换了位置、
# 或者某个子进程写了点什么，PASS 就又变成首跑产物。
# 所以这里按「跑之前的文件集 vs 跑之后的文件集」直接断言，让它成为被检查的不变量。
_ENTRY_FILES = set()
for _d, _ds, _fs in os.walk(P):
    _ds[:] = [x for x in _ds if x != ".git"]
    for _f in _fs:
        _ENTRY_FILES.add(os.path.relpath(os.path.join(_d, _f), P))

sp = os.path.join(P, "SHA256SUMS")
# 2026-11-29：实现期**不再要求**封印，这里从 ok 降为 note。
#
# 原因：每轮封印的实测代价是 546 次工具调用、约 20% 的作者工时，而且**封完就过期** ——
# 封印要求包内记录和闸门版本一致，而规则会在轮之间更新（11-27 一天发了 100 个版本），
# 于是 01/jinzhu__copier 的 11 轮里有 8 轮带着一条「用当前闸门重跑三闸门并重新封印」。
#
# 真正需要封印的地方是**交付**：`deliver.sh` 在冻结前自己生成一次 SHA256SUMS
# （同一条 find|sha256sum 命令），那一份才是「发出去的东西就是判过的东西」的凭据。
# 实现期的这份封印证明不了这件事（作者随后还要改包），所以它只值得记录，不值得挡门。
# 注意不要在这里替作者生成封印：那会让下面三条一致性检查变成同义反复。
if note(os.path.exists(sp), "有 SHA256SUMS（实现期不强制：交付时由 deliver.sh 统一生成）"):
    want = {}
    for line in open(sp):
        h, _, rel = line.strip().partition("  ")
        if rel:
            want[rel] = h
    missing = [r for r in want if not os.path.exists(os.path.join(P, r))]
    # 2026-11-29：这三条跟着存在性一起降为 note。取消每轮封印之后，作者在闸门之后还会继续改包，
    # drift 于是**必然**发生（03/opsengine__cpulimit 实测 `evidence/gates/cmp.txt` 漂了 1 个，
    # 而包本身没有任何问题）—— 留着硬 FAIL 等于把「不再每轮封印」这条规则变成每轮一条假 FAIL。
    # 真正要守「发出去的 == 判过的」的是交付端：deliver.sh 冻结前自己生成封印，
    # official_rollout 还在那个成品镜像上重跑全量臂。
    note(not missing, "SHA256SUMS 里的文件都在（缺 %d 个；实现期不强制）" % len(missing))
    # 原先只校验前 4000 条 —— 封印之后改动第 4001 个文件就查不出来（08/tony9402__baekjoon 审计指出，
    # 那个包光语料就 445 个文件、全包 1000+ 条）。封印的意义就是「一个字节都没动过」，不能截断。
    drift = [r for r, h in want.items()
             if os.path.exists(os.path.join(P, r)) and sha256(os.path.join(P, r)) != h]
    note(not drift, "文件内容和 SHA256SUMS 一致（漂了 %d 个：%s；实现期不强制）" % (len(drift), drift[:3]))
    # 未列文件也要判 FAIL（08/coreutils 审计方建议）：封印之后新生成的东西
    # （典型就是 `tests/__pycache__`）不在清单里 ⇒ 内容校验看不见它，封印等于没封。
    _onvdisk = set()
    for _d, _ds, _fs in os.walk(P):
        _ds[:] = [x for x in _ds if x != ".git"]
        for _f in _fs:
            _onvdisk.add(os.path.relpath(os.path.join(_d, _f), P))
    # 两边都规范化再比：清单写的是 `./README.md`，relpath 给的是 `README.md` ——
    # 第一版直接做集合差，于是 15557 个文件全成了误报（连 README.md 都在里面）。
    # 既有的 missing/drift 两项没踩到，是因为它们走 os.path.join(P, "./x")，路径仍然解析得对。
    _want_norm = {os.path.normpath(k) for k in want}
    _unlisted = sorted({os.path.normpath(x) for x in _onvdisk} - _want_norm - {"SHA256SUMS"})
    # 分级：`evidence/` 下的未列文件记 note，其它位置判 FAIL。
    #
    # 2026-11-28 实测六个包：未列文件**全部**落在 `evidence/arms/<臂>/submission/` 下
    # （amfora 28055 个、vstgui 24524 个）。封印是在臂跑之前做的，所以这不是「封印之后被改」，
    # 而是**证据树本来就在封印之外**。
    # 而且封印挡不住作者伪造证据（证据本来就是它写的），只挡「封印之后漂移」——
    # 所以 `tests/` 未列和 `evidence/` 未列的严重程度差一个量级，不该同级处理。
    # 要求：收尾时再封一次（`sha256sum -r` 整棵树），让证据也进清单。
    _unl_ev = [x for x in _unlisted if x.startswith("evidence/")]
    _unl_hard = [x for x in _unlisted if not x.startswith("evidence/")]
    note(not _unl_hard, "`evidence/` 之外没有 SHA256SUMS 未列的文件（%d 个：%s；实现期不强制）"
       % (len(_unl_hard), _unl_hard[:4]))
    if _unl_ev:
        note(False, "`evidence/` 下有 %d 个文件不在 SHA256SUMS 里（例：%s）—— "
             "封印是在臂跑之前做的，收尾请对整棵树再封一次，让证据也落进清单"
             % (len(_unl_ev), _unl_ev[:2]))

_exit_files = set()
for _d, _ds, _fs in os.walk(P):
    _ds[:] = [x for x in _ds if x != ".git"]
    for _f in _fs:
        _exit_files.add(os.path.relpath(os.path.join(_d, _f), P))
_dirtied = sorted(_exit_files - _ENTRY_FILES)
ok(not _dirtied, "闸门跑完没有新增文件（幂等：首跑 PASS 的树二跑也必须 PASS）—— 新增 %d 个：%s"
   % (len(_dirtied), _dirtied[:4]))

# ---- 判零条件必须在题面里找得到原句（JUDGING.md:263，issue #167）----------------
#
# 规则早就写着，而没有任何闸门查它。实测代价：08-3 的判据有 7 个全局判零分支
# （C00_submission_tree_dirty …），而 70 行题面里 clean|dirty|untracked|working tree
# 零命中。两次盲测各跑 70 分钟，17 个样本里 15 个被 C00 清零 —— 解题者被一条题面
# 没说的要求判了 0，流水线记成「可能不公平」，烧掉一个 harbor=FAIL。
#
# **不按分支名的词去匹配题面**：那是个坏启发式。任一命中的话 `submission` 几乎
# 必然在题面里、08-3 会被误判为通过；全词命中的话 `C02_sample_mismatch` 要求题面
# 出现 `mismatch`，而那条要求是题目核心、作者多半用散文写，于是误报。
# 语义映射机器做不了，所以让作者声明，机器只核可核的部分。
_judge = os.path.join(P, "tests", "checks.py")
_zbr = []
if os.path.exists(_judge):
    _zbr = sorted(set(re.findall(r"\bC\d\d_[a-z][a-z0-9_]*",
                                 open(_judge, errors="replace").read())))
if _zbr:
    _zdecl = os.path.join(P, "tests", "zero-conditions.json")
    if not os.path.exists(_zdecl):
        # WARN 不是 FAIL：现存的包都没有这个文件，硬失败会把它们全判废。
        note(False,
             "判据有 %d 个全局判零分支而没有 tests/zero-conditions.json —— "
             "JUDGING 要求「判零条件必须在题面里找得到原句」，这一条现在没人核："
             "%s" % (len(_zbr), ",".join(_zbr[:6])))
    else:
        try:
            _zd = json.load(open(_zdecl, errors="replace"))
        except Exception as _e:
            _zd = None
            ok(False, "tests/zero-conditions.json 读不出来：%s" % _e)
        if isinstance(_zd, list):
            _byb = {}
            for _it in _zd:
                if isinstance(_it, dict) and _it.get("branch"):
                    _byb[_it["branch"]] = (_it.get("quote") or "").strip()
            _miss = [b for b in _zbr if b not in _byb]
            ok(not _miss,
               "每个全局判零分支都在 tests/zero-conditions.json 里有条目（缺 %d 个：%s）"
               % (len(_miss), ",".join(_miss[:4])))
            # 声明了却对不上，比没声明更坏 —— 它看起来像已经核过了。
            _badq = [b for b, q in sorted(_byb.items()) if not q or q not in inst]
            ok(not _badq,
               "每个条目的 quote 都逐字出现在 instruction.md 里（对不上 %d 个：%s）"
               % (len(_badq), ",".join(_badq[:4])))
        elif _zd is not None:
            ok(False, "tests/zero-conditions.json 要是一个数组（[{branch, quote}, …]）")


print()
if bad:
    print("OVERALL FAIL（%d 条）%s" % (len(bad), "，另有 %d 条 WARN" % len(warn) if warn else ""))
    sys.exit(1)
print("OVERALL PASS%s" % ("（%d 条 WARN）" % len(warn) if warn else ""))
