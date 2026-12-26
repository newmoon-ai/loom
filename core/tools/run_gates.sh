#!/bin/bash
# run_gates.sh <line_dir> <candidate|implement> <tag>
#
# Run every gate the adapter declares for this stage, in order, and print one summary line:
#   check=PASS|FAIL  <name>=PASS|FAIL ...  [extra json one-liners]
# Each gate's full output lands in <line>/gates/<tag>-<name>.txt, which is what the reviewer is handed.
#
# Two things here are load-bearing:
#   * The engine does not know what a gate IS. It gets the command, the pass pattern and whether it is required
#     from ADAPTER.toml. That is what lets category #11 arrive without touching this file.
#   * A gate may hand back a correction prompt (`fix` in the manifest). If it does, the prompt is fed to the SAME
#     author session and the gate is re-run, up to LOOM_FIX_MAX times. RepoQA's citation pass needs this; the
#     program-rebuild adapter does not use it. Fix passes are agent rounds, so they are numbered as such.
set -u
export LOOM_IN_GATE=1          # 闸门可以用单独的 daemon，见 env.sh
. "$(dirname "$(readlink -f "$0")")/env.sh"
L=$(readlink -f "$1"); STAGE=$2; TAG=$3
mkdir -p "$L/gates"
# 用了单独的 daemon，就先把题包的任务镜像装进去：臂闸门自己会装，但 leakscan 这类只按 id 找。
if [ -n "${LOOM_GATE_DOCKER_HOST:-}" ] && [ "$STAGE" != candidate ]; then
  _pkg=$L/work/$("$LOOM_PY" "$CODE/tools/adapter.py" get artifact.package 2>/dev/null)
  [ -f "$_pkg/environment/IMAGE.json" ] && bash "$CODE/tools/ensure_image.sh" "$_pkg" > "$L/gates/$TAG-image.txt" 2>&1
fi
# 闸门也要能读到**线一级**的文件。`run_agent.sh` 早就导出了这三个，而这里没有 ——
# 于是闸门跑的时候 $LINE_DIR 是空的。
#
# 2026-11-29（04/visit1985__mdp 的审计把它定位为「框架 A」）：04 的 leakscan 从
# `${LINE_DIR}/SAME-FUNCTION-NAMES` 读同功能名单，闸门里读不到 ⇒ 名单为空。
# 以前那是**假 PASS**（没名字可扫 → 0 命中 → 通过）；我 11-28 把它改成「没量到不是通过」之后，
# 它变成了硬 FAIL —— 实测 04 的 37 个实现轮里 leak 挂了 36 个，整类交付被堵死。
# 作者那份 7 个名字的文件一直都在，闸门只是看不见它。
export LINE_DIR=$L LINE_ID=$(basename "$L") REPO_ID=$(cat "$L/REPO_ID" 2>/dev/null)
# 作者是按**本轮启动时**那一版写的，而闸门用的是**现在**这一版。中间发了新版，就会出现「作者不可能知道」的 FAIL
# （实测 2026-11-27：08/coreutils 的 i2 被 loom-20261127-18 新加的必挂臂与两个声明判了 FAIL）。
# 两个版本不同就明说，省得作者和审计各自猜这条 FAIL 算谁的。A 类无论如何要在 READY 前满足，
# 但「这是本轮开始后才加的规则」这件事得写在脸上。
# 闸门版本取**跑闸门这一刻**的，并把它写进注记的措辞里。
# 2026-11-28（03/tobert__pcstat i5 审计）：注记说「作者 80 / 闸门 86」，
# 而包内 evidence/gates/VERSION.txt、evidence/logs-perms.txt 和 i5-pkg.txt 首行都是 **87**。
# 两个数都「不假」，只是指的时刻不同（注记写在闸门跑之前，中间部署又前进了一版）——
# 但读的人会以为闸门用的是 86。所以措辞里写明每个数字对应哪个时刻。
GV=$(cut -d" " -f1 "$CODE/../VERSION" 2>/dev/null); GV=${GV:-untagged}
# 取**本轮**那份 meta，不是 glob 排最后的那份。
# 2026-11-28（04/primes 审计）：原先 `grep -oh ... *.meta | tail -1` 取的是「字典序最后一个文件的最后一行」，
# 于是 i1 轮打出 `loom-20261127-37`（那是 d2 轮的尾项），而本轮作者其实用的是 `-60`。
# 版本注记读错会误导下一轮 —— 作者会以为某条规则「本轮开始后才加」从而不处理。
# 改成按 mtime 取最新的那份；优先用本阶段的 round.log（引擎写的权威值）。
# round.log 在**线根**，不在 rounds/ 下（2026-11-29 实测：那条「引擎写的权威值优先」从没走过，
# 一直落到下面的 *.meta 兜底）。
AV=$(grep -ohE "loom=[^ ]+" "$L/round.log" 2>/dev/null | tail -1 | sed "s/^loom=//")
if [ -z "$AV" ]; then
  _newest=$(ls -t "$L"/rounds/*.meta 2>/dev/null | head -1)
  AV=$([ -n "$_newest" ] && grep -ohE "loom=[^ ]+" "$_newest" 2>/dev/null | tail -1 | sed "s/^loom=//")
fi
if [ -n "$AV" ] && [ "$AV" != "$GV" ]; then
  echo "注意：本轮作者**启动时**用的是 $AV，这次闸门**开跑时**是 $GV —— 下面可能有本轮开始之后才加的规则。" \
    "（包内 evidence/ 里的版本可能更新：那是作者最后一次自跑闸门的版本。以 gates/ 里各份输出的首行为准。）" \
    | tee "$L/gates/$TAG-version-note.txt"
fi
SUM=""; OVERALL=PASS; NGATE=0
# 先把闸门清单取出来：取不到（清单坏了、adapter.py 挂了）**不是「没有闸门所以全过」**。
# 单元测试抓到过这个：路径错了之后这里打印 check=PASS 且零个闸门 —— 那是一次会让分数变高的失败，
# 按同一条规矩必须致命。
LIST=$(mktemp); trap 'rm -f "$LIST"' EXIT
if ! "$LOOM_PY" "$CODE/tools/adapter.py" gates "$STAGE" "$L" "$TAG" > "$LIST" 2>"$LIST.err"; then
  echo "check=FAIL gatelist=UNREADABLE $(head -c 200 "$LIST.err" | tr -d '\n')"
  exit 0
fi
if [ ! -s "$LIST" ]; then
  echo "check=FAIL gatelist=EMPTY（ADAPTER.toml 的 [[gates.$STAGE]] 一条都没有）"
  exit 0
fi
while IFS=$'\t' read -r NAME CMD PASSRE JSON REQ FIX; do
  [ -z "${NAME:-}" ] && continue
  [ "${JSON:-}" = "-" ] && JSON=""
  [ "${FIX:-}" = "-" ] && FIX=""
  OUT=$L/gates/$TAG-$NAME.txt
  for try in $(seq 0 "${LOOM_FIX_MAX:-0}"); do
    # 每份闸门输出的**首行**都打上闸门版本。
    # 2026-11-29（03/opsengine__cpulimit 的 i8→i13 六轮逐字相同）：审计要求作者包内的证据副本与
    # 闸门原文 `cmp=0`，而只有 check_delivery.py 自己打版本行，run_arms.py / leakscan.sh 不打 ——
    # 于是 arms/leak 的 cmp 永远是 1，这个要求**不可满足**。作者去手工回填又总是晚一轮
    # （他在第 N+1 轮回填第 N 轮的号，而引擎用 i(N+1) 重跑的闸门又没有版本行）。
    # 三个 pass_re 都走 grep -qE 全文匹配、不锚首行，所以多一行是安全的。
    _t0=$(date +%s)
    { echo "== 闸门版本 $GV"; eval "$CMD" 2>&1; } > "$OUT"
    RC=$?
    if grep -qE "$PASSRE" "$OUT"; then R=PASS; else R=FAIL; fi
    # 闸门声明了 `json =` 时，**那份 json 才是判决**，stdout 只是日志。
    #
    # 2026-11-29（04/p-h-c__phc-winner-argon2 的 i4）：臂闸门把四条臂全跑完、
    # `arms.json` 里写着 oracle 1.0 / dummy 0.0 / wrapper 0.0 / cheat 0.0、
    # `verdict: PASS`、341 条有效测试 —— 然后进程在打印总结行**之前**被打断，
    # `i4-arms.txt` 只剩一行 `== arm cheat 11:20:54`。其余三门全绿，于是这一道
    # 实际满绿的题包被记成 FAIL，收割放弃（`.harvest-tried`），04 这一类当天
    # 看起来「零交付」。同一形状的事故此前已经让 10/vstgui 丢过一次交付。
    #
    # 两个方向都认，但都要守住「这份 json 是**这一次**写的」：
    #   * stdout 没匹配上而 json 说 PASS  → 判 PASS（测量完整，只是日志被截断）
    #   * stdout 匹配上了而 json 说 FAIL  → 判 FAIL（宁可挡住，不许放过）
    # 陈旧的 json（上一轮留下的）一律不认 —— 那比没有判决更坏。
    if [ -n "${JSON:-}" ] && [ -s "$JSON" ] && [ "$(stat -c %Y "$JSON" 2>/dev/null || echo 0)" -ge "$_t0" ]; then
      _jv=$("$LOOM_PY" -c 'import json,sys
try:
    v = json.load(open(sys.argv[1])).get("verdict")
except Exception:
    v = None
print(v if v in ("PASS", "FAIL", "UNDECIDABLE") else "")' "$JSON" 2>/dev/null)
      if [ "$_jv" = PASS ] && [ "$R" != PASS ]; then
        echo "verdict=PASS（判决取自 $JSON；stdout 被截断，pass_re 没匹配上）" >> "$OUT"
        R=PASS
      elif [ "$_jv" = FAIL ] && [ "$R" = PASS ]; then
        echo "verdict=FAIL（判决取自 $JSON；stdout 看着像过了，结构化结果说没过）" >> "$OUT"
        R=FAIL
      elif [ "$_jv" = UNDECIDABLE ]; then
        # 「没量到」既不是过也不是不合格。此前这里把 UNDECIDABLE 过滤成空串，于是 R 保持
        # stdout 匹配出来的 FAIL —— 作者拿到一个他改不了的失败（见 run_arms.py 的判决行注释）。
        echo "verdict=UNDECIDABLE（判决取自 $JSON：全部是没量到，没有一条不符期望）" >> "$OUT"
        echo "  这不退回作者 —— 要协调方把测量补上再重跑（最常见：任务镜像不在闸门用的那个" >> "$OUT"
        echo "  docker daemon 上，或者盘满了）。" >> "$OUT"
        R=UNDECIDABLE
      fi
    fi
    [ "$R" = PASS ] && break
    # 不可判定也要跳出：fix 循环是让**作者**改东西，而没量到他改不了。
    # 再提示一轮只会白烧一轮配额（这一类损耗有记录：见 run_arms.py 的判决行注释）。
    [ "$R" = UNDECIDABLE ] && break
    [ -z "${FIX:-}" ] && break
    [ "$try" -ge "${LOOM_FIX_MAX:-0}" ] && break
    # the gate writes a correction prompt; same session, same round, gate re-runs after it
    eval "$FIX" > "$L/in/fix-$TAG-$NAME-$try.txt" 2>/dev/null || break
    [ -s "$L/in/fix-$TAG-$NAME-$try.txt" ] || break
    loom_event "$(basename "$L") GATE-FIX $TAG $NAME try=$try"
    env -u LOOM_IN_GATE bash "$CODE/tools/run_agent.sh" "$L" author "$L/in/fix-$TAG-$NAME-$try.txt" >/dev/null 2>&1
  done
  if [ "$R" = FAIL ]; then
    if [ "$REQ" = 1 ]; then OVERALL=FAIL; else R=FAIL-advisory; fi
  elif [ "$R" = UNDECIDABLE ] && [ "$REQ" = 1 ]; then
    # 真 FAIL 优先：一条实打实的「量到了但不符期望」比「没量到」硬，所以只在 OVERALL
    # 还是 PASS 时才降成不可判定。`deliver.sh:159` 已经在匹配 `check=UNDECIDABLE*`，
    # 两个 finisher 也是原样抽 `check=` 后面那个词，所以这个状态能一路传下去。
    [ "$OVERALL" = PASS ] && OVERALL=UNDECIDABLE
  fi
  NGATE=$((NGATE+1))
  SUM="$SUM $NAME=$R"
  if [ -n "${JSON:-}" ] && [ -s "$JSON" ]; then
    cp "$JSON" "$L/gates/$TAG-$NAME.json" 2>/dev/null
    SUM="$SUM $(head -c 300 "$JSON" | tr -d '\n')"
  fi
done < "$LIST"
[ "$NGATE" = 0 ] && { echo "check=FAIL gatelist=NONE_RAN"; exit 0; }
echo "check=$OVERALL$SUM"
