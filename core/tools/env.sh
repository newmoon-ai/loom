# Loom engine environment. Source me: `. <core>/tools/env.sh`
#
# Everything host-specific lives in ONE file outside the code -- `$LOOM_ROOT/loom.env`, copied from
# core/loom.env.example. The engine itself must not carry a hostname, a port, an account or an absolute path:
# this code is meant to be published, and the one leak we already paid for (we paid for this once) came from exactly
# that. If you find an internal fact inside core/, it is a bug, and tools/check_adapter.py --core will fail on it.
#
# Required: LOOM_ROOT (campaign root, holds lines/ and EVENTS.log), LOOM_ADAPTER (the task category's adapter dir).
: "${LOOM_ROOT:?set LOOM_ROOT, or source \$LOOM_ROOT/loom.env}"
: "${LOOM_ADAPTER:?set LOOM_ADAPTER to an adapters/<id> directory}"
# `set -a` 很关键：`. loom.env` 只是在当前 shell 里赋值，**不导出**。
# 于是 shell 脚本读得到 `$LOOM_INVENTORY`，而被它们调起来的 python 读 `os.environ` 读不到 ——
# 实测后果：`make_brief.py` 找不到池清单，于是每条线的 BRIEF 第一屏写着
# 「超集镜像归档 … (0.00 GB 压缩)」「repo2env 环境分 None / None」，作者看到的第一组数字就是假的。
# 同类的还有 loomd.py 的 LOOM_MAX_AGENTS。
# ---- 显式传入 > 车道配置 > 内置默认（2026-12-13，issue #136）----
#
# 下面这行会**无条件**重新 source `loom.env`，而部署出来的那份常常是裸赋值
# （`loom.env.example` 教的就是 `LOOM_MODEL=<model-id>`，在 `set -a` 下即 export）。
# 于是调用方显式传入的值被冲掉，而紧接着第 ~40 行的 `${LOOM_MODEL:-}` 再把
# 被冲掉的值「保留」一遍 —— 两行各自都对，组合起来让「显式传入」静默失效。
#
# 实测代价：把一批新线换模型时传了 `LOOM_MODEL=deepseek-v4.1-flash`，
# 9 个守护正常起、9 条线正常跑、`.err` 真错 0，**而轨迹里的 model 是 qwen4-max**。
# 没有任何一处报错 —— 「生效」和「被静默丢弃」在日志、进程表、线状态上全同形。
# 要读轨迹里的 model 字段才看得出来，我因此发了一轮假结论。
#
# 这个机制此前已被记过一次（见下面第 ~26 行注释里的「查了三轮才查明白」），
# 但记下的是那一次的症状、没改写法，所以同一个机制又咬了一次。
#
# 修法：source 之前把**调用方显式设过**的那几个旋钮存起来，source 之后恢复。
# 只覆盖一张明确的白名单 —— 车道配置该管的（路径、docker socket、组织前缀）不动。
_LOOM_KEEP="LOOM_MODEL LOOM_MODEL_URL LOOM_MODEL_KEY LOOM_CAND_ROUND_CAP LOOM_IMPL_CAP LOOM_HARBOR_CAP LOOM_MAX_AGENTS LOOM_ADAPTER"
# 注意写法：**不能**用 `[ cond ] && 赋值` —— 条件为假时整条返回 1，
# 而 `env.sh` 被一堆带 `set -e` 的脚本 source，那就是当场退出。
# 2026-12-13 实测代价：这么写了一版，七道里 **127 个测试红**（`deliver.sh` 等
# 一律 rc=1 而非预期的 2）。而我本地的夹具用 `bash -c '. env.sh; …'`、没开 `set -e`，
# 所以测不出来 —— 假实现没照真调用形状。
for _k in $_LOOM_KEEP; do
  if eval "[ -n \"\${$_k+x}\" ]"; then
    eval "_LOOM_SAVED_$_k=\$$_k"
  fi
done
[ -f "$LOOM_ROOT/loom.env" ] && { set -a; . "$LOOM_ROOT/loom.env"; set +a; }
for _k in $_LOOM_KEEP; do
  if eval "[ -n \"\${_LOOM_SAVED_$_k+x}\" ]"; then
    eval "export $_k=\$_LOOM_SAVED_$_k"
    eval "unset _LOOM_SAVED_$_k"
  fi
done
unset _LOOM_KEEP; unset _k || true

export P=$LOOM_ROOT
export CODE=${LOOM_CORE:-$P/code/core}      # the engine; $CODE/tools/* is category-agnostic
export ADAPTER=$LOOM_ADAPTER                # the category; $ADAPTER/{prompts,gate,arms,env,grade,delivery}
export CORE=$CODE
# 共用文档（交付格式、十类定稿、两阶段工作流、原料契约）。campaign 根目录下没有 code/，
# 提示词里按 $P/code/docs 写过一次，agent 根本读不到那份文件。
export DOCS=${LOOM_DOCS:-$(cd "$CODE/.." 2>/dev/null && pwd)/docs}

# The agents' model endpoint. Any OpenAI/Anthropic-compatible server; nothing here assumes a provider.
export LOOM_MODEL=${LOOM_MODEL:-}
export LOOM_MODEL_URL=${LOOM_MODEL_URL:-}
export LOOM_MODEL_KEY=${LOOM_MODEL_KEY:-sk-local-Loom}
export LOOM_CLI=${LOOM_CLI:-claude}
export LOOM_PY=${LOOM_PY:-python3}
export LOOM_VENV=${LOOM_VENV:-}

# **打印实际生效的值，不是打印传入值。**（#136 的第二半，和 #119 同一条纪律：
# 「生效」和「被静默丢弃」必须在输出上长得不一样。）走 stderr、一行、带 [env] 前缀，
# 这样既不污染解析 stdout 的工具，又会落进每轮的 .err 里可事后核。
printf '[env] LOOM_MODEL=%s LOOM_MODEL_URL=%s LOOM_CLI=%s ADAPTER=%s\n' \
  "${LOOM_MODEL:-（空）}" "${LOOM_MODEL_URL:-（空）}" "${LOOM_CLI:-（空）}" \
  "$(basename "${ADAPTER:-（空）}")" >&2

# Our own docker daemon, never the host's: a campaign builds and throws away hundreds of images, and sharing a
# daemon with anything else on the box is how you delete someone else's work.
export DOCKER_HOST=${LOOM_DOCKER_HOST:-unix:///var/run/docker-loom.sock}
# 闸门可以用**另一个** daemon（run_gates.sh / deliver.sh 会设 LOOM_IN_GATE；没配 LOOM_GATE_DOCKER_HOST 就和原来一样）。
# 2026-11-30 实测：一个攒了 14,055 个镜像、八百多个已退出容器的 daemon 上，每次 `docker rm` 都同步触发一遍全量回收，
# 期间连 `docker exec mkdir` 都要 60–180 秒，九条线的闸门 15 分钟出不了一条臂；
# 同一台机器上一个干净的 daemon：起容器 4.7 秒、删 0.9 秒、8 个并发 2.4 秒。
# 闸门要的镜像题包自己带着归档（ensure_image.sh 会装），所以换 daemon 不需要搬任何东西。
if [ -n "${LOOM_IN_GATE:-}" ] && [ -n "${LOOM_GATE_DOCKER_HOST:-}" ]; then
  export DOCKER_HOST=$LOOM_GATE_DOCKER_HOST
fi
# 最后一道：调用方可以用 `LOOM_FORCE_DOCKER_HOST` 把 daemon 钉死，它**盖过上面所有推导**。
#
# 为什么需要它（2026-12-05，查了三轮才查明白）：第 16 行会**重新 source loom.env**，
# 于是调用方在环境里传的 `LOOM_DOCKER_HOST=…` 被文件里的值覆盖回去 ——
# 我为此连做三次实验都被同一组矛盾绕住：`ensure_image` 的日志写
# `image present`（它看的是作者 daemon），同一次运行的 `rollout` 写
# `No such image`（它看的是解题 daemon），而镜像确实只在前者上。
# 传环境变量本来是最自然的办法，但只要被调脚本重读配置文件，这个办法就是无效的 ——
# 所以要有一个**明确约定不被重读覆盖**的名字。
[ -n "${LOOM_FORCE_DOCKER_HOST:-}" ] && export DOCKER_HOST=$LOOM_FORCE_DOCKER_HOST
export LOOM_ORG=${LOOM_ORG:-Loom}             # image namespace for built task images
export LOOM_CPREFIX=${LOOM_CPREFIX:-loom}         # container name prefix; lines clean up their own
export LOOM_EVENTS=$P/EVENTS.log

[ -n "$LOOM_VENV" ] && export PATH=$LOOM_VENV/bin:$PATH
export PATH=$P/bin:$PATH
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy

loom_event() { echo "$(date '+%F %T') $*" >> "$LOOM_EVENTS"; }
loom_line_dir() { echo "$P/lines/$1"; }
loom_adapter_get() { "$LOOM_PY" "$CODE/tools/adapter.py" get "$1"; }
