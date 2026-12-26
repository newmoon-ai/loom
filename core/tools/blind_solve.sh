#!/bin/bash
# blind_solve.sh <题包> [标签]    交付前的一次真实盲解：**只记录，不设门槛**
#
# 为什么钉在交付这一步（用户 2026-12-02 裁定）：READY 只说明判据满意、臂都按期望给分，
# 而「题公不公平」是另一组事实 —— 它只在**真有人去解**的时候才暴露。
# 实测 09/babel__babel：五个实现轮、29 条臂全按期望、参考解 1.0 三次一致，交付之后第一次盲解
# 6 分钟就判 0 —— 根因是**契约里从没规定 caret 行的空白缩进怎么算**，求解者写了个合理断言被判错。
# 那是题的缺陷，不是模型弱；而我们是在交付之后才知道的，题包已经发出去了。
#
# 不设门槛的理由（同 2026-11-15 的裁定）：难度以设计判断定稿，rollout 不当阈值。
# 一次盲解的分数**不足以**否决一道题（模型会抽风、一次就是一次），但它足以**提出问题**：
#   * 解题者正常收尾、判据量到了、reward=0 → 可能不公平，协调方要看一眼（事件 BLIND-SUSPECT）
#   * reward=1 且很快做完 → 可能偏易（事件 BLIND-EASY）
#   * 没量到（判据没跑成 / 分数读不出 / rollout 没写出结果）→ not-measured；
#     agent 中途没了（OOM、崩溃）→ agent-died。这两种是**我们这边**的事，不是题的事（事件 BLIND-NOMEASURE）
#   * 撞了轮数上限或 agent 时限、没做完 → capped：难度证据，不是公平性证据
#   * 其余 → 记一笔难度证据（事件 BLIND）
# 2026-12-02 之前「没量到」和「agent 死了」都被标成 suspect-unfair —— 好题因为我们的环境被标红；
# 字段口径见引擎 rollout 的文件头（valid 记录是否量到分数，agent_end 记录解题者怎么结束）。
# 结果写在**线的 gates/ 下**，不写进题包：题包在闸门之后就不该再被动（动了哈希对不上）。
#
# 没配解题端点就跳过（打印 `blind=skipped`，交付照常）—— 不是每台机器都有能给解题容器用的端点。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

[ $# -ge 1 ] || { echo "用法: blind_solve.sh <题包> [标签]"; exit 2; }

# 解题容器要跑在**有解题网络、也装得上题包镜像**的那个 docker daemon 上 —— 一般就是跑闸门那个。
# 这不是小事：解题容器断外网靠的是那个 daemon 上的网络与防火墙规则，
# 跑错 daemon 的后果是「网络不存在」→ 起不来容器 → 被记成「可能不公平」，
# 一条好题会因为基础设施配错被标红。
export DOCKER_HOST=${LOOM_SOLVE_DOCKER_HOST:-${LOOM_GATE_DOCKER_HOST:-${DOCKER_HOST:-}}}
PKG=$(readlink -f "$1")
TAG=${2:-blind-$(date '+%Y%m%d%H%M%S')}
M=${LOOM_SOLVE_MODEL:-}
U=${LOOM_SOLVE_URL:-}

# 线目录（题包在 `<线>/work/out/pkg`，往上三级）；推不出来就落到 $P/solve。
_L=$(cd "$PKG/../../.." 2>/dev/null && pwd -P)
if [ -d "$_L/gates" ]; then OUTJ=$_L/gates/$TAG-blind.json; else OUTJ=$P/solve/$TAG.json; fi
OUT=${LOOM_SOLVE_OUT:-$P/solve}/$TAG
mkdir -p "$(dirname "$OUTJ")" "$(dirname "$OUT")" || exit 1
# Retain the usual path for a fresh tag. Reusing an explicit tag must allocate a new attempt.
if ! mkdir "$OUT" 2>/dev/null; then
  OUT=$(mktemp -d "$OUT.run.XXXXXXXX") || exit 1
fi

# 解题镜像必须在**解题 daemon** 上。镜像随包带着归档，装它是我们的事。
#
# 2026-12-05：这一条原先只在 harbor 的 rollout 步骤里做，而 blind_solve 还被交付门
# 和协调方直接调用 —— 于是同一个坑咬了第三次：清欠债时手工重跑 10/apache__kafka 的盲解，
# 回来又是 `blind=not-measured`，日志里 `valid=False image_missing`。
# （好在 12-04 加的诊断把原因直接打出来了，否则又要翻二十分钟。）
# 装在源头，所有调用方都受益；镜像已在就是个空操作。
# **必须把解题 daemon 显式传进去**：ensure_image.sh 开头 source env.sh，而 env.sh
# 无条件重设 `DOCKER_HOST=${LOOM_DOCKER_HOST:-…}` —— 直接调的话镜像会装到**作者 daemon**上，
# 而解题容器在解题 daemon 上起，于是 `ensure.log` 写着 `image present`、
# 同一次的 `run.log` 写着 `No such image`（12-05 实测，两次都被这组矛盾绕进去）。
LOOM_FORCE_DOCKER_HOST="$DOCKER_HOST" \
  bash "$CODE/tools/ensure_image.sh" "$PKG" >> "$OUT/ensure.log" 2>&1 || \
  echo "注意：ensure_image 没成功，解题大概会起不了容器（见 $OUT/ensure.log）" >&2

if [ -z "$M" ] || [ -z "$U" ]; then
  printf '{"state":"skipped","why":"LOOM_SOLVE_MODEL / LOOM_SOLVE_URL 没配"}\n' > "$OUTJ"
  echo "blind=skipped"
  exit 0
fi

# 一次尝试。rollout.py 自己做身份自检（非 root、工作区可写、声明读不到的确实读不到），
# 不过关它就不跑 —— 那种数据会让人以为「这题大家都做不出来」。
# `timeout` 不是哪儿都有（macOS 的 coreutils 没装就没有），没有就不加 —— rollout.py 自己也有超时。
#
# LOOM_SOLVE_TIMEOUT 是**解题者**的时限，传给 rollout.py 的 --agent-timeout；外层 timeout 只是兜底，
# 要再留出装镜像、收产物和判分的时间（LOOM_SOLVE_SLACK，默认 5400 秒）。
# 2026-12-02 之前外层 timeout 就是 LOOM_SOLVE_TIMEOUT 本身，而 task.toml 的 agent 时限最长 28800 秒：
# 解题者没到自己的时限，rollout 先被外层杀掉 —— result.json 一行没写，被记成「可能不公平」，
# 解题容器也没人删。
# 预算要从**题包自己声明的**那个来（task.toml 的 `agent.timeout_sec`）——
# 那是发布出去之后对方会给解题者的时限，也是 rollout.py 正常情况下读的那个数。
#
# 2026-12-04 实测的代价：这里原先写死 5400 秒，于是 21 道有测量的交付里 **6 道判了 `capped`，
# 墙钟全部落在 5407–5420 秒**（整 90 分钟）—— 它们说明的不是「这题难」，而是
# **我们用了一个不发布出去的预算**。题包声明 8 小时、我们只给 90 分钟，解题者当然做不完。
# 那 6 条记录对难度和公平性都不构成证据。
#
# 但我们也不能每道题真烧 8 小时（一轮 12 条线就是 96 小时墙钟）。所以：
#   用的预算 = min(题包声明的, LOOM_SOLVE_TIMEOUT 上限)，
# 并且**把两个数都写进结论**，让 `capped` 可读：
#   * 用满了声明的预算 ⇒ `capped`，是难度证据；
#   * 只给了声明预算的一部分 ⇒ `capped-short-budget`，**不是**关于这道题的证据。
DECL_TO=$("$LOOM_PY" - "$PKG" <<'PYT' 2>/dev/null || echo 0
import sys
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
try:
    t = tomllib.load(open(sys.argv[1] + "/task.toml", "rb"))
    print(int(float((t.get("agent") or {}).get("timeout_sec") or 0)))
except Exception:
    print(0)
PYT
)
CAP_TO=${LOOM_SOLVE_TIMEOUT:-5400}
if [ "${DECL_TO:-0}" -gt 0 ] && [ "${DECL_TO}" -lt "${CAP_TO}" ]; then
  SOLVE_TO=$DECL_TO                       # 声明得比我们的上限还短，就按声明的来
else
  SOLVE_TO=$CAP_TO
fi
export LOOM_BLIND_BUDGET_USED=$SOLVE_TO LOOM_BLIND_BUDGET_DECL=${DECL_TO:-0}
if command -v timeout > /dev/null 2>&1; then
  TO="timeout $((SOLVE_TO + ${LOOM_SOLVE_SLACK:-5400}))"
else
  TO=""
fi
$TO "$LOOM_PY" "$CODE/tools/rollout.py" "$PKG" \
  --attempts 1 --model "$M" --model-url "$U" --out "$OUT" --batch "$TAG" --agent-timeout "$SOLVE_TO" \
  > "$OUT/run.log" 2>&1
rc=$?

"$LOOM_PY" - "$OUT" "$OUTJ" "$rc" "$M" <<'PY'
import json, os, sys, tempfile
out, dst, rc, model = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
def read_rows(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except FileNotFoundError:
        pass


# --attempts 1 produces one index row. Early failures may only have an attempt result.
rows = list(read_rows(os.path.join(out, "index.jsonl")))
if not rows:
    for dp, dirs, files in os.walk(out):
        if os.path.basename(dp) == "attempt1" and "result.json" in files:
            try:
                with open(os.path.join(dp, "result.json"), encoding="utf-8") as stream:
                    row = json.load(stream)
                if isinstance(row, dict):
                    rows.append(row)
            except ValueError:
                pass
            dirs[:] = []
r = rows[-1] if rows else {}


def agent_end(r):
    """新 rollout 直接给 agent_end；旧格式的行从 truncated / ended 推（ended 缺省视为正常收尾）。"""
    if r.get("agent_end"):
        return r["agent_end"]
    if r.get("truncated"):
        return "agent_timeout"
    e = r.get("ended")
    if e in (None, "complete"):
        return "completed"
    if e == "error_max_turns":
        return "max_turns"
    return "agent_died" if e == "error" else "agent_error"


ae = agent_end(r) if rows else None
# 判据自己写的 reason（scored / compliant_rejected / target_mismatch / tmp_carry …）要带进来：
# 2026-12-03 实测，一条新交付的题被标成「可能不公平」，而 verifier.log 第一行就写着
# `compliant_rejected` —— 那是本类题面明写的核心要求（合规实现必须零失败），属于**公平的 0**。
# 没有这一行，每次告警都要人进容器翻日志；有了它，看一眼事件就能分辨。
def _global_zero_branches(reason):
    """从判据给的 reason 文本里抽出全局判零分支名；没有就返回空列表。

    实测形状（`ctrf.json` 的 message，经 #152 的回落搬上来）：

        s02: 全局判零分支命中 C00_submission_tree_dirty,C02_sample_mismatch

    只认**判据自己写的那句话**，不猜分支名的形状 —— 分支名是各类自己定的
    （`C00_` / `C02_` 这种前缀不保证通用）。所以抓的是「全局判零分支命中」这个
    固定短语后面跟着的那串标识符。
    """
    if not reason or "全局判零分支命中" not in reason:
        return []
    out = []
    for seg in str(reason).split("全局判零分支命中")[1:]:
        tok = seg.strip().split()[0] if seg.strip() else ""
        for name in tok.split(","):
            name = name.strip().strip(";,.;、，。")
            if name and name not in out:
                out.append(name)
    return out


def _ctrf_messages(obj, _out=None):
    """把 CTRF 报告里所有非空 `message` 收上来（结构嵌套形状不固定，就全树找）。

    不猜 CTRF 的层级：实测里它在 `results.tests[].message`，但不同产出器摆的位置
    不一样。猜错层级会得到空列表，而**空列表和「报告里真的没有 message」外观相同**
    —— 那正是这个补丁要修的那类毛病，不能在修它的时候再犯一次。
    """
    if _out is None:
        _out = []
    if isinstance(obj, dict):
        _m = obj.get("message")
        if isinstance(_m, str) and _m.strip():
            _out.append(_m.strip())
        for _v in obj.values():
            _ctrf_messages(_v, _out)
    elif isinstance(obj, list):
        for _v in obj:
            _ctrf_messages(_v, _out)
    return _out


vreason = None
vsource = None
for _dp, _dn, _fs in os.walk(out):
    if "verifier.log" in _fs and vreason is None:
        try:
            vreason = json.load(open(os.path.join(_dp, "verifier.log"), encoding="utf-8", errors="replace")).get("reason")
            if vreason:
                vsource = "verifier.log"
        except Exception:
            pass
# 回落：verifier.log 没给 reason 时，CTRF 报告的 message 里常常带着真正的区分信息
# （实测 `sample_mismatch:s09` —— 那次 0 分其实是 16/17，只差一个样本）。
# 回落要**和没生效长得不一样**，所以同时记下来源。
if not vreason:
    for _dp, _dn, _fs in os.walk(out):
        if "ctrf.json" not in _fs:
            continue
        try:
            _msgs = _ctrf_messages(json.load(
                open(os.path.join(_dp, "ctrf.json"), encoding="utf-8", errors="replace")))
        except Exception:
            _msgs = []
        _seen, _uniq = set(), []
        for _m in _msgs:
            if _m not in _seen:
                _seen.add(_m)
                _uniq.append(_m)
        if _uniq:
            vreason = "; ".join(_uniq[:4])
            vsource = "ctrf.json"
            break
rec = {"state": "measured" if rows else "no-result", "rc": rc, "model": r.get("model") or model,
       "verifier_reason": vreason, "verifier_reason_source": vsource,
       "reward": r.get("reward"), "valid": r.get("valid"), "secs": r.get("secs"),
       "tool_calls": r.get("tool_calls"), "invalid_reason": r.get("invalid_reason"),
       "agent_end": ae, "agent_rc": r.get("agent_rc"), "agent_oom_kills": r.get("agent_oom_kills"),
       "reward_access": r.get("reward_access"), "execution_error": r.get("execution_error"),
       "when": __import__("time").strftime("%F %T"), "out": out}
# 判语**不参与是否交付**。只有「解题者正常收尾、判据量到了、判 0」才是公平性嫌疑。
easy_secs = int(os.environ.get("LOOM_BLIND_EASY_SECS", "600"))
if not rows:
    rec["flag"] = "not-measured"
    rec["why"] = "rollout 没写出结果（rc=%d%s）" % (rc, "，外层超时" if rc == 124 else "")
elif r.get("invalid_reason") == "container_lost":
    rec["state"] = rec["flag"] = "not-measured"
    rec["why"] = "解题容器失联，原会话无法续接（container_lost）"
elif r.get("valid") is False or r.get("reward") is None:
    rec["flag"] = "not-measured"
    rec["why"] = "判据没量到：%s" % (r.get("invalid_reason") or "?")
elif ae in ("agent_died", "agent_error"):
    rec["flag"] = "agent-died"
    rec["why"] = "%s（agent rc=%s，OOM 杀进程 %s 次）；分数量的是半截工作区" % (
        ae, r.get("agent_rc"), r.get("agent_oom_kills"))
elif ae in ("max_turns", "agent_timeout") and (r.get("reward") or 0) < 1:
    # 用的预算比题包声明的短 ⇒ 这条记录不是关于题的，是关于我们给的时间的。
    used = int(os.environ.get("LOOM_BLIND_BUDGET_USED", "0") or 0)
    decl = int(os.environ.get("LOOM_BLIND_BUDGET_DECL", "0") or 0)
    rec["budget_used"] = used
    rec["budget_declared"] = decl
    if ae == "agent_timeout" and decl > used > 0:
        rec["flag"] = "capped-short-budget"
        rec["why"] = ("撞的是我们给的 %d 分钟，而题包声明 %d 分钟 —— "
                      "这不是难度证据，是预算没给够" % (used // 60, decl // 60))
    else:
        rec["flag"] = "capped"
        rec["why"] = "%s：用满了声明的预算（%d 分钟）还没做完" % (ae, (decl or used) // 60)
elif r.get("reward") == 0:
    # 判 0 之前先问一句：解题者**到底动手了吗**。
    #
    # 2026-12-04 实测，harbor 段一晚抓到 7 次 suspect-unfair，其中 09/angular 两次是
    # `tools=9` 和 `tools=18`（真正解出来的那些是 55–166 次工具调用，用时 9–70 分钟）。
    # 那两次 agent 几乎没碰工作区就 completed 了 —— 这是**关于解题者的**数据，
    # 不是关于题的。按 suspect-unfair 记就会把人力引到去翻题面，而题面没有问题。
    # 和预算那条（capped-short-budget）是同一类错误归因：先分清「没量到/没在做」和「题坏了」。
    _mt = int(os.environ.get("LOOM_BLIND_MIN_TOOLS", "20") or 20)
    _tc = r.get("tool_calls")
    # 字段缺了就**不要**往 gave-up 判：那会把真的「题不公平」藏起来。
    # 不知道的时候保留更刺耳的那个结论，让人去看一眼。
    if isinstance(_tc, int) and _tc < _mt:
        rec["flag"] = "gave-up"
        rec["why"] = ("解题者只调了 %d 次工具就收尾（门限 %d）—— 它没真动手，"
                      "这不构成「题不公平」的证据" % (_tc, _mt))
    elif _global_zero_branches(vreason):
        # 2026-12-14（issue #167）：全局判零分支命中时，判据**没有量到答案** ——
        # 它在答案之前就把所有样本清零了。`suspect-unfair` 的第二个前提
        # （「判据量到了」）不成立，所以这种情形要有自己的状态并点名分支。
        #
        # 实测 08-3：17 个样本里 15 个被 `C00_submission_tree_dirty` 清零、只有 2 个
        # 是真答错，而流水线记的是「可能不公平」—— 人力被引向翻题面找难度问题，
        # 两次 70 分钟的盲测加一个 harbor=FAIL 全白烧。
        #
        # 这是文件头那条「2026-12-02 之前『没量到』和『agent 死了』都被标成
        # suspect-unfair」的第三种形态：同一类错误归因。
        rec["flag"] = "zero-by-global-branch"
        rec["why"] = ("判据的全局判零分支命中（%s）—— 它在答案之前就清零了，"
                      "所以这个 0 **不是**关于答案的，更不是「题不公平」的证据。"
                      "先核 JUDGING 的那条：判零条件在题面里有原句吗？"
                      % ",".join(_global_zero_branches(vreason)[:4]))
    else:
        rec["flag"] = "suspect-unfair"
elif r.get("reward") == 1 and (r.get("secs") or 0) < easy_secs:
    rec["flag"] = "easy"
else:
    rec["flag"] = "ok"
# Keep each attempt's own summary as well as the latest summary at the caller's label.
summary = json.dumps(rec, ensure_ascii=False, indent=1)
with open(os.path.join(out, "blind.json"), "w", encoding="utf-8") as stream:
    stream.write(summary)
with tempfile.TemporaryDirectory(dir=os.path.dirname(dst)) as tmp:
    staged = os.path.join(tmp, "blind.json")
    with open(staged, "w", encoding="utf-8") as stream:
        stream.write(summary)
    os.replace(staged, dst)
# 预算一定要出现在结论行里：`capped` 不写预算就读不出是撞了题包声明的上限，
# 还是撞了我们自己给的那个（12-04 的 6 条 capped 全是后者，当时看不出来）。
_bu = int(os.environ.get("LOOM_BLIND_BUDGET_USED", "0") or 0)
_bd = int(os.environ.get("LOOM_BLIND_BUDGET_DECL", "0") or 0)
print("blind=%s reward=%s valid=%s agent_end=%s secs=%s budget=%s/%s tools=%s reason=%s model=%s%s" % (
    rec["flag"], rec["reward"], rec["valid"], rec["agent_end"], rec["secs"],
    _bu or "?", _bd or "?", rec["tool_calls"],
    rec.get("verifier_reason"), rec["model"],
    (" why=" + rec["why"].replace(" ", "_")) if rec.get("why") else ""))
PY
