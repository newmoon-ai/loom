#!/bin/bash
# run_agent.sh <line_dir> <author|reviewer> <prompt_file>
# One Claude Code CLI round against <model-id> on 合成机 (<model-url>, Anthropic API).
# ONE SESSION PER LINE PER ROLE: the first round of a role records its session id in <line>/session.<role>;
# every later round (both stages) resumes it. Never delete these files.
# Client env copied from the validated rollout runner (/root/nl2runner.py on 合成机).
# Writes <line>/rounds/<role>-rN.{jsonl,err,meta}.
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
L=$(readlink -f "$1"); ROLE=$2; PROMPT=$(readlink -f "$3")
[ -f "$PROMPT" ] || { echo "no prompt file $PROMPT"; exit 2; }
case $ROLE in
  author) WD=$L/work ;;
  reviewer) WD=$L/review/ws ;;
  *) echo "role must be author|reviewer"; exit 2 ;;
esac
mkdir -p "$WD" "$L/rounds" "$L/.cc-$ROLE"
SIDF=$L/session.$ROLE
export LINE_DIR=$L LINE_ID=$(basename "$L") REPO_ID=$(cat "$L/REPO_ID" 2>/dev/null)
export CLAUDE_CONFIG_DIR=$L/.cc-$ROLE
# 模型端点的凭据：本机推理服务不校验 key，所以这里原先**硬编码** `sk-local-Loom`。
# 2026-11-29：要让同一套引擎也能跑在**需要鉴权的中转端点**上（`LOOM_MODEL_KEY` 本来就在
# 每类的 loom.env 里，却从来没被读过），改成按环境取。两个变量名都给同一个值 ——
# 不同端点认的头不一样（`x-api-key` vs `Authorization: Bearer`），CLI 按变量决定发哪个。
_mk=${LOOM_MODEL_KEY:-sk-local-Loom}
export IS_SANDBOX=1 ANTHROPIC_BASE_URL=$LOOM_MODEL_URL ANTHROPIC_API_KEY=$_mk ANTHROPIC_AUTH_TOKEN=$_mk
export ANTHROPIC_MODEL=$LOOM_MODEL ANTHROPIC_SMALL_FAST_MODEL=$LOOM_MODEL ANTHROPIC_DEFAULT_HAIKU_MODEL=$LOOM_MODEL
export ANTHROPIC_DEFAULT_SONNET_MODEL=$LOOM_MODEL ANTHROPIC_DEFAULT_OPUS_MODEL=$LOOM_MODEL CLAUDE_CODE_SUBAGENT_MODEL=$LOOM_MODEL
# 上下文窗口：压缩点在有效窗口的 75%，输出留足余量，保证 input + max_tokens 不超窗
#（超了 SGLang 回 400，而 CLI 只是直接结束，看起来像"轮次跑完了"）。
#
# 2026-11-28：这里原先**硬编码 262144**，而每类的 loom.env 里写着 `LOOM_CTX=262144` ——
# 那个变量从来没被读过。于是服务端换成 1M 窗口之后，agent 侧还是按 262k 跑，
# 而实现轮的产物动辄十几 MB（实测 08 的一轮 author jsonl 13.9 MB），**必然触发自动压缩**；
# 压缩之后 agent 会从摘要重写自己的任务简报（这个失败形态我们记过），于是上一轮的约束丢掉、
# 下一轮重新发现一遍同样的问题 —— 返工率高的一部分就在这里。
# 而且这个数**不手工维护** —— 向服务端问它自己的 max_model_len。
# 2026-11-28 同一天就撞到了反面：服务崩溃后被按 `--context-length 262144` 重启，
# 而我刚把配置改成 1048576；两边不一致的后果是 input + max_tokens 超窗 ⇒ SGLang 回 400 ⇒
# **CLI 直接结束，看起来像「这一轮正常跑完了」**。这种错一旦发生，查起来极贵。
# 所以口径是：能问到就用服务端的真实窗口，问不到才退回 LOOM_CTX。
_ctx=$(curl -s --max-time 5 "$LOOM_MODEL_URL/v1/models" 2>/dev/null \
       | tr ',' '\n' | grep -o '"max_model_len":[0-9]*' | head -1 | cut -d: -f2)
case "${_ctx:-}" in
  ''|*[!0-9]*) _ctx=${LOOM_CTX:-262144} ;;          # 问不到或答得不像数字
esac
export CLAUDE_CODE_MAX_CONTEXT_TOKENS=$_ctx CLAUDE_CODE_MAX_OUTPUT_TOKENS=${LOOM_MAX_OUTPUT:-32000}
export CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=${LOOM_AUTOCOMPACT:-75}
export API_TIMEOUT_MS=3600000 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_AUTOUPDATER=1 DISABLE_TELEMETRY=1
export DISABLE_ERROR_REPORTING=1 CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1
# Bash 工具的单条命令超时。原先默认 30 分钟、最多 1 小时 —— 实现阶段的大构建、参考解跑三遍、四臂，
# 单条命令超过 1 小时就会被杀，而那不是 agent 做错了什么。用户裁定（2026-11-26）：不给 agent 限时。
# 最大值放到 24 小时（agent 可以自己给任意长的 timeout）；默认值留 2 小时，只是为了一条
# 卡在等输入上的命令不会无声无息地占住一整轮 —— agent 显式要更长随时可以。
export BASH_DEFAULT_TIMEOUT_MS=${LOOM_BASH_DEFAULT_MS:-7200000} BASH_MAX_TIMEOUT_MS=${LOOM_BASH_MAX_MS:-86400000}
N=$(ls "$L/rounds" | grep -c "^$ROLE-r[0-9]*\.jsonl$"); N=$((N+1))
# One-shot coordinator message for this role (in/INBOX-<role>.md): goes first in this round, then is kept as delivered.
# Long-lived sessions never re-read prompt files, so prompt/SUPERDOC changes reach running lines this way.
# 常设规则与本类判据契约按**派发时**的最新版再贴一次。
#
# 2026-11-28 实测 05/dlclark__regexp2：那一轮作者用的是 release 90（常设规则 23 在 85 版就有了），
# **而它的输入里一处都没有** —— 因为 `in/i4.txt` 是上一轮审计结束时拼的（可能几小时前），
# 而 `rounds/*.meta` 记的是**作者轮启动时**的版本。两个时间点差了一整轮，
# 于是「今晚定的规则」最快也要等**下下轮**才到作者手上。
# 这就是那一晚第四次「作者自己写判决标记」的直接原因：规则 23 专门讲这件事，但它没到。
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  # Four Harbor runs share one foreground tool. Keep explicit operator settings.
  if [[ "$ROLE" == author && -f "$L/author-trials/permit.json" && -z "${LOOM_BASH_DEFAULT_MS:-}" ]]; then
    BASH_DEFAULT_TIMEOUT_MS=$("$LOOM_PY" -IB "$CODE/../tools/workspace/foreground.py" "$L" "$ROLE" "$PROMPT") || exit 75
    export BASH_DEFAULT_TIMEOUT_MS
  fi
  P19_TMP=$("$LOOM_PY" -IB "$CODE/tools/p19_scratch.py" "$L" "$ROLE") || exit 75
  export TMPDIR="$P19_TMP" TMP="$P19_TMP" TEMP="$P19_TMP" CLAUDE_CODE_TMPDIR="$P19_TMP"
  export PYTHONDONTWRITEBYTECODE=1 PYTHONPYCACHEPREFIX="$P19_TMP/pycache"
  export LOOM_P19_ROLE="$ROLE"
  "$LOOM_PY" -IB "$CODE/tools/p19_health.py" "$L" entry >> "$L/rounds/transport.log" || exit 75
  "$LOOM_PY" -IB "$CODE/../tools/workspace/prompt.py" "$L" "$ROLE" "$PROMPT" "$N" || exit 75
  PROMPT="$L/in/with-inbox-$ROLE-r$N.txt"
else
STANDING_NOW=$ADAPTER/$("$LOOM_PY" "$CODE/tools/adapter.py" get prompts.standing 2>/dev/null || echo ../../prompts/base/STANDING.md)
JUDGING_NOW=$ADAPTER/JUDGING.md
FRESH="$L/in/fresh-rules-$ROLE-r$N.md"
: > "$FRESH"
if [ -s "$STANDING_NOW" ] || [ -s "$JUDGING_NOW" ]; then
  {
    echo "# 最新的常设规则与判据契约（派发时取的，**取代下面可能存在的旧副本**）"
    echo
    echo "下面两节是**现在**这一版。本轮输入是上一轮结束时拼的，里面那份可能更旧 ——"
    echo "**两处冲突时以这里为准**。"
    echo
    [ -s "$JUDGING_NOW" ] && { echo "## 这一类的判据契约（JUDGING.md）"; echo; cat "$JUDGING_NOW"; echo; }
    [ -s "$STANDING_NOW" ] && { echo "## 常设规则（STANDING.md）"; echo; cat "$STANDING_NOW"; echo; }
    echo "---"
    echo
  } > "$FRESH"
fi

if [ -s "$L/in/INBOX-$ROLE.md" ] || [ -s "$FRESH" ]; then
  C="$L/in/with-inbox-$ROLE-r$N.txt"
  {
    if [ -s "$L/in/INBOX-$ROLE.md" ]; then
      echo "# 协调方消息(先读)"; echo; cat "$L/in/INBOX-$ROLE.md"; echo; echo "---"; echo
    fi
    [ -s "$FRESH" ] && cat "$FRESH"
    cat "$PROMPT"
  } > "$C"
  [ -s "$L/in/INBOX-$ROLE.md" ] && mv "$L/in/INBOX-$ROLE.md" "$L/in/INBOX-$ROLE-delivered-r$N.md"
  PROMPT=$C
fi
fi
ARGS=(-p --model "$LOOM_MODEL" --dangerously-skip-permissions --output-format stream-json --verbose)
# **不设轮内步数上限。** 原先是 `--max-turns 500` —— 实现轮现在就走到了 300–390 步，
# 撞上 500 这一轮就在没写报告的情况下被截断（引擎会续同一个会话重来，但那是白白多一次中断）。
# 用户裁定（2026-11-26）：不给 agent 限时。真要临时加上限，在 loom.env 里设 LOOM_MAX_TURNS。
[ -n "${LOOM_MAX_TURNS:-}" ] && ARGS+=(--max-turns "$LOOM_MAX_TURNS")
# 思考强度（CLI 的 --effort）：不设就是 CLI 默认（实测是 high）。可以按角色分开设：LOOM_EFFORT_author / LOOM_EFFORT_reviewer，
# 或者统一设 LOOM_EFFORT。实测（2026-11-26，60 分钟 2310 次调用）：每次调用中位 23 秒，其中思考占全部 API 时间的 75% ——
# 这是一轮要几个小时的最大头。降强度是用推理深度换速度，由用户决定怎么分。
EFF_VAR=LOOM_EFFORT_$ROLE
EFF=${!EFF_VAR:-${LOOM_EFFORT:-}}
[ -n "$EFF" ] && ARGS+=(--effort "$EFF")
SID=""
if [ -s "$SIDF" ]; then SID=$(cat "$SIDF"); ARGS+=(--resume "$SID"); fi
ARGS+=(--disallowedTools ScheduleWakeup CronCreate CronDelete RemoteTrigger PushNotification Monitor)
T0=$(date '+%F %T')
cd "$WD"
P19_RELAY=()
if [[ "${LOOM_BATCH:-}" == P19-checkpoint && -S "$P/.p19-role.sock" ]]; then
  P19_RELAY=("$LOOM_PY" -IB "$CODE/tools/p19_role_relay.py" "$L" "$ROLE")
fi
P19_SCOPE=()
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  ARGS+=(Agent Task EnterWorktree ExitWorktree)
  if [[ -n "${LOOM_LINE_SCOPE:-}" ]]; then
    P19_SCOPE=("$LOOM_PY" -IB "$LOOM_LINE_SCOPE" "$L")
  fi
fi
"${P19_RELAY[@]+"${P19_RELAY[@]}"}" "${P19_SCOPE[@]+"${P19_SCOPE[@]}"}" "$LOOM_CLI" ${ARGS[@]+"${ARGS[@]}"} < "$PROMPT" > "$L/rounds/$ROLE-r$N.jsonl" 2> "$L/rounds/$ROLE-r$N.err" &
CLIPID=$!
# 会话 id 要**一出现就落盘**，不能等 CLI 正常退出。
# 实测：一次降 WIP 停掉 17 条在跑的线，17 条里 0 条有 session.<role> —— 因为这个文件原先是在
# CLI 退出之后才写的。于是任何半路被打断的轮次（模型服务重启、OOM、pod 重调度、人手停线）
# 都会变成「下一轮开全新会话」，这一轮几个小时的上下文直接作废。
# 这里后台等最多 120 秒：jsonl 的第一条事件就带 session_id，正常几秒内就有。
if [ ! -s "$SIDF" ]; then
  (
    for _ in $(seq 1 120); do
      [ -s "$L/rounds/$ROLE-r$N.jsonl" ] && {
        S=$("$LOOM_PY" - "$L/rounds/$ROLE-r$N.jsonl" <<'PY'
import json, sys
for ln in open(sys.argv[1], errors="replace"):
    try: e = json.loads(ln)
    except Exception: continue
    if e.get("session_id"):
        print(e["session_id"]); break
PY
)
        [ -n "$S" ] && { echo "$S" > "$SIDF"; exit 0; }
      }
      kill -0 "$CLIPID" 2>/dev/null || exit 0
      sleep 1
    done
  ) &
fi
wait "$CLIPID"
RC=$?
NEWSID=$("$LOOM_PY" - "$L/rounds/$ROLE-r$N.jsonl" <<'PY'
import json, sys
for ln in open(sys.argv[1], errors="replace"):
    try: e = json.loads(ln)
    except Exception: continue
    if e.get("session_id"): print(e["session_id"]); break
PY
)
[ -z "$SID" ] && [ -n "$NEWSID" ] && echo "$NEWSID" > "$SIDF"
RES=$("$LOOM_PY" - "$L/rounds/$ROLE-r$N.jsonl" <<'PY'
import json, sys
last = None
for ln in open(sys.argv[1], errors="replace"):
    try: e = json.loads(ln)
    except Exception: continue
    if e.get("type") == "result": last = e
if last:
    print("result=%s turns=%s secs=%.0f" % (last.get("subtype"), last.get("num_turns"), (last.get("duration_ms") or 0) / 1000))
else:
    print("result=none")
PY
)
# 这一轮用的是哪一版：发版目录里的 VERSION（tools/release.sh 写的 tag）。没有就是发版机制之前的代码。
LOOM_TAG=$(cut -d' ' -f1 "$CODE/../VERSION" 2>/dev/null); LOOM_TAG=${LOOM_TAG:-untagged}
LOOM_TAG="$LOOM_TAG${EFF:+ effort=$EFF}"
printf 'role=%s round=%s rc=%s start=%s end=%s session=%s resumed=%s %s loom=%s prompt=%s\n' \
  "$ROLE" "$N" "$RC" "$T0" "$(date '+%F %T')" "$NEWSID" "${SID:-no}" "$RES" "$LOOM_TAG" "$PROMPT" | tee "$L/rounds/$ROLE-r$N.meta"
# Only resume the role after a terminal transport error, never an unknown tool.
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]] && [ "$RC" = 1 ] && [ -s "$SIDF" ] && [ ! -e "$L/STOP" ] && [ "${LOOM_TRANSPORT_RETRY:-0}" -lt 2 ]; then
  if "$LOOM_PY" -IB "$CODE/tools/transport_check.py" "$L/rounds/$ROLE-r$N.jsonl" "$SIDF"; then
    export LOOM_TRANSPORT_RETRY=$(( ${LOOM_TRANSPORT_RETRY:-0} + 1 ))
    echo "TRANSPORT group=$ROLE-r$N retry=$LOOM_TRANSPORT_RETRY" >> "$L/rounds/transport.log"
    sleep $((15 * LOOM_TRANSPORT_RETRY))
    "$LOOM_PY" -IB "$CODE/tools/p19_health.py" "$L" retry >> "$L/rounds/transport.log" || exit 75
    if [ ! -e "$L/STOP" ] && [ ! -e "$P/PAUSE" ]; then
      cd "$P" && exec bash "$CODE/tools/run_agent.sh" "$L" "$ROLE" "$3"
    fi
  fi
fi
exit $RC
