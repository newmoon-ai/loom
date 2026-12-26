#!/bin/bash
# deliver.sh <题包> <交付批次>   冻结交付，十类共用。
#
# 冻结 = 把题包原样复制到交付目录、算全量 sha256、写一份验收记录。冻结之后内容不再变动：
# 后面任何人看到的数字都必须能从这份副本里重算出来。
# 用硬链接复制（同一文件系统上不额外占空间），镜像归档也一起带走 —— 成品镜像随包交付。
set -eu
export LOOM_IN_GATE=1          # 交付门也是闸门，用同一个 daemon，见 env.sh
TOOLS=$(dirname "$(readlink -f "$0")")
ENTRY_ROOT=${LOOM_ROOT:-}
. "$(dirname "$(readlink -f "$0")")/env.sh"
. "$TOOLS/delivery_artifact.sh"
PKG=$(readlink -f "$1"); BATCH=$2
ID=$(delivery_artifact_name "$PKG")
# loom.env 可以指定真实存储位置，入口仍决定战役归属。
LANES=$(delivery_lane_root "$ENTRY_ROOT" "${LOOM_LANES:-}")
if [ -z "$LANES" ] && [ "$ENTRY_ROOT" != "$P" ]; then
  LANES=$(delivery_lane_root "$P")
fi
D=$P/delivery/$BATCH/$ID

# ---- 交付前闸门：按官方的样子重走一遍（`[[gates.deliver]]`）----
# 为什么钉在这里：冻结是**唯一一道门** —— 批次里的东西只能从这里进来。把官方重跑放在这一步，
# 就不存在「某个包绕过了它」的路径（放在实现闸门里则每轮都要重建一次镜像，代价不值）。
# 审计判 READY 只说明**我们自己的判据**满意；而真正发布出去的是转成官方布局、不带镜像、
# 由对方从 environment/Dockerfile 现场构建的那一份 —— 那是另一组事实，必须另行测量。
# 不过就不冻结，并把闸门原文作为下一轮实现输入退回**同一个作者会话**（reopen.sh）。
# 线目录从**包路径**推，不从 task 名推。
# 2026-11-28（05/dlclark__regexp2 第一次走交付门时发现）：原先用 `[task].name` 当线名，
# 而两者不是一回事 —— 这个包的 task 名是 `dlclark__regexp2-from-spec`，线叫 `dlclark__regexp2`。
# 以前 `_L` 只用来写验收记录里的溯源，推错了就是几个空字段，**静默**；
# 我把它变成交付前闸门的硬前置条件之后，推错就直接拒绝交付了。
# 题包在 `<线>/work/out/pkg`，所以往上三级就是线目录；推不出来再退回按名字猜。
_L=$(cd "$PKG/../../.." 2>/dev/null && pwd -P)
[ -f "${_L:-/nonexistent}/STATE" ] || _L=${LOOM_ROOT:-$P}/lines/$ID

# 同名题包不许覆盖 —— 但要**把标记补上再退**，否则这次冻结永远记不进账。
#
# 2026-11-29（05/sparsemat__sprs 的 i8）：冻结副本
# `delivery/ACCEPT-20261129/loombench__sparsemat__sprs.92f95fd` 在盘上，四门全绿，
# 而线上**没有 `DELIVERED`**。原因是这一支在写标记之前就 `exit 2` 了：第一次跑写了
# 实物却没走到写标记那一步（或标记丢了），之后每次重试都只打一句「已存在」就走，
# 标记永远补不上。后果有两层 —— 收割守护把它当没交付、一轮一轮白重试；
# 交付数按标记数来数就是错的（当天实物 18、标记 20，两个方向都不一致：
# 3 个实物没标记、2 个标记没实物）。
skip_existing_delivery() {
  local existing
  if [ -e "$D" ]; then
    if delivery_is_frozen "$D"; then
      echo "已存在：$D（交付批次里同名题包不许覆盖）"
      if [ -d "${_L:-/nonexistent}" ] && ! grep -qF " $BATCH $(basename "$D") " "$_L/DELIVERED" 2>/dev/null; then
        printf 'i%s %s %s %s（补记：冻结副本早已存在）\n' \
               "$(cat "$_L/IROUND" 2>/dev/null || echo ?)" "$BATCH" "$(basename "$D")" \
               "$(date -u '+%F %T')" >> "$_L/DELIVERED"
        echo "  标记补上了（之前这一支在写标记之前就退了）"
      fi
      exit 2
    fi
  fi
  # 补记已有副本只需类别锁。新发布仍须解析所有可能存有副本的根。
  delivery_collect_roots "$LANES"
  if existing=$(delivery_existing_artifact "$ID" "$P" "$ENTRY_ROOT" ${DELIVERY_ROOTS[@]+"${DELIVERY_ROOTS[@]}"}); then
    echo "跳过：冻结副本已存在于 $existing"
    exit 2
  fi
  if delivery_target_occupied "$D"; then
    echo "已存在：$D（目标路径已占用，不许覆盖）"
    exit 2
  fi
}

# 类别锁保护查重、原批次补记与最终发布，无需在类别根写锁文件。
exec {DELIVERY_LOCK}<"$P"
flock -x "$DELIVERY_LOCK"
skip_existing_delivery
flock -u "$DELIVERY_LOCK"

# ---- harbor 三连是交付的前置条件（用户 2026-12-04 裁定：READY 和交付要分开）----
#
# READY 只说「题包本身对」。发布出去还成立吗、题真的可解吗 —— 那是 harbor 三连回答的：
# 转成官方布局（up）、真解一遍（rollout）、在从随包归档重建出来的镜像上重跑全部臂（verify）。
# 这一段由**作者**在 READY 之后自己跑（harbor_round.sh）：他手上有会话上下文，一轮里能迭代好几次。
# 以前这三件事挤在冻结那一刻由协调方跑，作者看不见、挂了整轮退回 —— 01/angular 卡在
# instruction-network、09/git 卡在 score-channel，两条都是作者一行就能改的东西。
#
# 没有 harbor/OK 就不冻结。绕过要显式 LOOM_SKIP_HARBOR=1，验收记录里会写明缺这个保证。
HARBOR_NOTE="没有记录"
if [ -d "$_L" ] && [ -f "$_L/harbor/OK" ]; then
  # 标记在**不等于**包还是那个包。三连之后作者可以继续改（他就在 harbor 轮里），
  # 改完不重跑三连，标记就成了过期的签收。
  #
  # 2026-12-04 实测：03/rust-lang__cargo 和 02/etcd-io__etcd 的 harbor verify 都报 arms=PASS，
  # 几十分钟后交付门却判 `FAIL(solution, solution-alt, reward-write, determinism)` ——
  # **参考解自己都没满分**。两道门之间唯一变过的东西就是题包。
  _ofp=$(sed -n 's/.*fp=\([0-9]*\).*/\1/p' "$_L/harbor/OK" | head -1)
  _nfp=$(bash "$CODE/tools/pkg_fp.sh" "$PKG" 2>/dev/null)
  if [ -n "$_ofp" ] && [ -z "$_nfp" ]; then
    echo "标记里有指纹（$_ofp）但现在算不出来 —— 核不了「包还是那个包」，不冻结。"
    exit 2
  fi
  if [ -n "$_ofp" ] && [ -n "$_nfp" ] && [ "$_ofp" != "$_nfp" ]; then
    echo "题包在 harbor 三连之后改过了（指纹 $_ofp → $_nfp）—— 那次三连的结论不作数，不冻结。"
    echo "  让作者重跑一遍：bash \$CODE/tools/harbor.sh all $PKG"
    exit 2
  fi
  # 前缀要跟着内容走。V54 之后 `harbor/OK` 的首行会点名每一步测到了什么
  # （`rollout=ROLLOUT-NOT-MEASURED` 就是「没配解题端点，这一步没做数」），
  # 而这里原先一律写「过」—— 于是交付记录上是「过（… rollout=ROLLOUT-NOT-MEASURED …）」，
  # 一个自相矛盾的短语。实测后果：07 类唯一交付的那道题就是在 blind=skipped 下冻结的，
  # 验收记录里写着「过」。
  _okhead=$(head -1 "$_L/harbor/OK")
  case "$_okhead" in
    *ROLLOUT-NOT-MEASURED*) HARBOR_NOTE="过，但 rollout 没量到（$_okhead）" ;;
    *) HARBOR_NOTE="过（$_okhead）" ;;
  esac
elif [ -d "$_L" ]; then
  if [ "${LOOM_SKIP_HARBOR:-0}" = "1" ]; then
    echo "⚠ 按 LOOM_SKIP_HARBOR=1 跳过 harbor 三连 —— 这份交付**没有**「按发布样子验过」的证据"
    HARBOR_NOTE="**跳过**（LOOM_SKIP_HARBOR=1）"
  else
    echo "没有 $_L/harbor/OK —— harbor 三连还没全绿，不冻结。"
    [ -f "$_L/harbor/LAST" ] && { echo "  上一次三连的结论："; sed "s/^/    /" "$_L/harbor/LAST"; }
    echo "  让作者自己跑：bash \$CODE/tools/harbor.sh all $PKG"
    echo "  （确实要绕过：LOOM_SKIP_HARBOR=1，代价是这份交付没有按发布样子验过的证据。）"
    exit 2
  fi
fi

if [ "${LOOM_DELIVER_NO_GATE:-0}" = "1" ]; then
  echo "⚠ 按 LOOM_DELIVER_NO_GATE=1 跳过交付前闸门 —— 这份交付**没有**官方重跑的证据，验收记录里会写明"
elif [ ! -d "$_L" ]; then
  echo "找不到线目录 $_L —— 交付前闸门跑不了。不冻结。"
  echo "（要在线之外冻结一个包，显式设 LOOM_DELIVER_NO_GATE=1，代价是这份交付没有官方重跑的证据。）"
  exit 2
else
  DTAG="deliver-$(date '+%Y%m%d%H%M%S')"
  echo "交付前闸门 $DTAG（转换 → 官方审查 → 成品镜像归档核验 → 在该镜像上重跑臂）……"
  DSUM=$(bash "$CODE/tools/run_gates.sh" "$_L" deliver "$DTAG" || true)
  echo "  $DSUM"
  # 按**行**取闸门汇总，不要拿整串做前缀匹配。
  # 2026-11-29 实测 05/jinzhu__copier：run_gates.sh 在版本不一致时会把「注意：本轮作者启动时用的是
  # loom-20261128-30，这次闸门开跑时是 loom-20261129-1」经 tee 打到 stdout，于是 $DSUM 开头是「注意：」，
  # `check=PASS*` 永远不匹配 ⇒ 四步全 PASS、官方门 verdict=PASS 的包被判 DELIVER-BLOCKED 并退回作者，
  # 作者拿到的 in/i10.txt 要求他「修交付门」，正文贴的却是四个 PASS。
  # impl_round.sh / cand_round.sh 用的是行锚定的 sed，没踩到；只有这里是整串。
  DCHK=$(printf '%s\n' "$DSUM" | grep -m1 '^check=' || true)
  # **一条判决行都没有 ≠ 没过**（常设规则 29）。
  #
  # 2026-12-04 的代价：这天换了六次引擎版本，于是很多轮的作者启动版本和闸门开跑版本不一致，
  # run_gates.sh 会先打一句「注意：本轮作者启动时用的是 X，这次闸门开跑时是 Y」。
  # 某些尝试里 $DSUM **只有这句话**（闸门被挤掉/没跑完，没留下 `check=` 行），
  # 而这里的 case 落到 `*)` ⇒ 按「没过」处理：**退回作者、抹掉 READY 标记**，烧掉一轮。
  # 实测一批 11 条交付里有 5 条是这么被挡的，而它们的包并没有任何问题
  # （同一批里 babel 的下一次尝试走到了「4/4 重跑臂 31 条」）。
  #
  # 没判决就是**没量到**：不改线的状态、不退回作者，报给协调方，下一次再跑。
  if [ -z "$DCHK" ]; then
    echo "交付前闸门没给出判决（$DTAG 的输出里没有 check= 行）—— 这是没量到，不是没过。"
    echo "  不退回作者、不动 READY 标记。原文：$_L/gates/$DTAG-official.txt"
    loom_event "$ID COORD-NEEDED 交付闸门没给出判决（$DTAG）—— 没量到，重跑一次即可；线的状态保持不动"
    exit 3
  fi
  case "$DCHK" in
    check=PASS*) : ;;
    # 不可判定和「没过」走两条路。不可判定 = 我们没量到，作者改不了 ⇒ 和上面
    # 「没有 check= 行」同一个处置：不退回作者、不动 READY 标记，报协调方。
    # （2026-12-05：33 条线就是被「全部没量到却判 FAIL」退回去的。）
    check=UNDECIDABLE*|*不可判定*)
      echo "交付前闸门不可判定（$DTAG）—— 没量到，不是没过。"
      echo "  不退回作者、不动 READY 标记。原文：$_L/gates/$DTAG-official.txt"
      loom_event "$ID COORD-NEEDED 交付闸门不可判定（$DTAG）—— 补上测量再重跑；线的状态保持不动"
      exit 3 ;;
    *)
      R=$(mktemp)
      {
        echo "# 交付前闸门没过：按官方的样子重走一遍失败了"
        echo
        echo "你的包已经被审计判为 READY —— 那说明**我们自己的判据**满意。但发布出去的不是这棵工作树："
        echo "它会被转成官方布局、**不带镜像**、由对方从 \`environment/Dockerfile\` 现场构建，"
        echo "再在那个重建出来的镜像上判分。这道闸门把那条路原样走了一遍，结果在下面。"
        echo
        echo "四步里哪一步掉的，就修那一步；修到它过为止，这个包才算真的能交付。"
        echo "重建那一步如果是**结构性地**做不到（载体不存在，不是「这个包没这个问题」），"
        echo "在 task.toml 的 \`[loom]\` 里写 \`rebuild_not_applicable = \"理由\"\`（不少于 40 字符）并说清为什么。"
        echo
        echo '```'
        sed -n '1,240p' "$_L/gates/$DTAG-official.txt" 2>/dev/null
        echo '```'
      } > "$R"
      loom_event "$ID DELIVER-BLOCKED $BATCH $DSUM"
      # 用**线 id**，不是 task 名 —— 和上面 _L 同一个根因；上一版只修了 _L，这里漏了，
      # 于是第一次真跑交付门时 reopen 报 `no such line: dlclark__regexp2-from-spec`，自愈没发生。
      bash "$CODE/tools/reopen.sh" "$(basename "$_L")" "$R" \
        || echo "（reopen 没成功：线上可能已经有一份没消费的输入）"
      rm -f "$R"
      echo "不冻结。原文：$_L/gates/$DTAG-official.txt"
      exit 1 ;;
  esac
fi

# ---- 交付前的一次真实盲解：只记录，不挡交付（用户 2026-12-02 裁定）----
# 为什么在闸门之后、冻结之前：闸门证明「我们的判据满意、官方那条路走得通」，
# 盲解回答另一个问题 ——「真有人来解的时候，这题公平吗、有多难」。
# 09/babel__babel 是代价：五轮实现、29 条臂全按期望、参考解三次 1.0，交付之后第一次盲解 6 分钟判 0，
# 根因是契约没规定 caret 行的缩进 —— 题的缺陷，而我们是发出去之后才知道的。
# 它**不是门**：一次解不出来不足以否决一道题（难度以设计判断定稿，rollout 不设阈值），
# 但足以让协调方去看一眼。没配解题端点时它打印 skipped，交付照常。
BLIND=skipped
# harbor 轮的 rollout 就是同一件事（同一个 blind_solve、同一个包、同一套判据），
# 而一次真解要一个多小时。三连留下结论了就**复用**它，不要再解一遍。
_HR=$(grep -ahm1 '^rollout OK blind=' "$_L/harbor/LAST" 2>/dev/null | sed 's/^rollout OK //')
if [ -n "$_HR" ]; then
  BLIND=$_HR
  echo "交付前盲解：复用 harbor 轮的 rollout 结论（$BLIND）"
  loom_event "$ID BLIND $BATCH $BLIND source=harbor"
elif [ "${LOOM_BLIND_SOLVE:-1}" = "1" ]; then
  echo "交付前盲解（一次，不设门槛）……"
  BLIND=$(bash "$CODE/tools/blind_solve.sh" "$PKG" "blind-$ID-$(date '+%H%M%S')" 2>&1 | grep -m1 '^blind=' || echo "blind=error")
  echo "  $BLIND"
  case "$BLIND" in
    blind=suspect-unfair*) loom_event "$ID BLIND-SUSPECT $BATCH $BLIND —— 交付照常，需协调方看是不是题不公平" ;;
    blind=easy*)           loom_event "$ID BLIND-EASY $BATCH $BLIND" ;;
    blind=gave-up*)
                           loom_event "$ID BLIND-NOMEASURE $BATCH $BLIND —— 解题者没真动手，不构成难度/公平性证据" ;;
    blind=capped-short-budget*)
                           loom_event "$ID BLIND-NOMEASURE $BATCH $BLIND —— 撞的是我们给的时限不是题包声明的，不构成难度证据" ;;
    blind=not-measured*|blind=agent-died*)
                           loom_event "$ID BLIND-NOMEASURE $BATCH $BLIND —— 没量到或 agent 中途没了，是我们这边的事，不是题的问题" ;;
    blind=skipped*)        : ;;
    *)                     loom_event "$ID BLIND $BATCH $BLIND" ;;
  esac
fi

# 闸门期间可能增加类别入口，准备冻结前持类别锁重新查重。
flock -x "$DELIVERY_LOCK"
skip_existing_delivery
flock -u "$DELIVERY_LOCK"
# 校验清单和验收记录写完后才发布到最终路径。中途失败不会留下同名副本。
BATCH_DIR=$(dirname "$D")
mkdir -p "$BATCH_DIR"
STAGE=$(cd -- "$BATCH_DIR" >/dev/null && mktemp -d "$PWD/.freeze.XXXXXXXX")
trap 'rm -rf -- "$STAGE"' EXIT
(
# 子 shell 内的复制目的地；外层 D 仍是最终发布路径。
D=$STAGE/pkg
if ! cp -al "$PKG" "$D" 2>/dev/null; then
  rm -rf -- "$D"
  cp -a "$PKG" "$D"
fi
cd "$D"
# 题包可能已有这两份文件；重新生成前先解除与工作包的硬链接。
rm -f -- SHA256SUMS ACCEPTANCE.md
(set -o pipefail; find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
{
  echo "# 验收记录 · $ID"
  echo
  echo "- 冻结时间：$(date '+%F %T')"
  # 溯源由**引擎**写，不读作者自己写的 meta.json。
  # 2026-11-28：我想核对「批次里这份是第几轮产出的」，发现 meta.json 里没有轮次 ——
  # 而 meta.json 是作者写的，让它自报轮次和版本本来也不可靠（同「判定不能自报」）。
  # 这几行从引擎的状态文件和发布标记里取。
  # 这里**不要**再给 _L 赋值：26–27 行已经从包路径算对了。
  # 2026-11-29 实测：按 task 名（loombench/sparsemat__sprs.92f95fd）去找线（sparsemat__sprs）
  # 永远 false ⇒ 下面五行溯源整段静默丢失、DELIVERED 也不写 ⇒ 收割去重从一开始就没生效。
  if [ -d "$_L" ]; then
    echo "- 产出轮次：实现 i$(cat "$_L/IROUND" 2>/dev/null || echo ?)（候选 d$(cat "$_L/ROUND" 2>/dev/null || echo ?) 收敛）"
    echo "- 判决：$(grep -o 'audited=[A-Z]*' "$_L/STATE" 2>/dev/null || echo 无)，标记 $(ls "$_L/review" 2>/dev/null | grep -E "^i[0-9]+-(READY|REVISE)$" | tail -1)"
    echo "- 引擎版本：作者轮 $(ls -t "$_L"/rounds/*.meta 2>/dev/null | head -1 | xargs grep -ohE 'loom=[^ ]+' 2>/dev/null | tail -1 | sed 's/^loom=//')，冻结时 $(cut -d' ' -f1 "$CODE/../VERSION" 2>/dev/null)"
    echo "- 闸门原文：$(ls "$_L/gates" 2>/dev/null | grep -cE '^i[0-9]+-' ) 份（$_L/gates/）"
    # 交付前盲解的结论（一次真实解题，不是门槛）。读的人第一眼就该看到难度证据在不在。
    echo "- 交付前盲解：$BLIND"
    # 「按发布样子验过」这个保证在不在，读的人第一眼就该看到。
    echo "- harbor 三连（官方布局 → 真解 → 重建镜像上重跑臂）：$HARBOR_NOTE"
    # 交付前闸门的结论要写进验收记录：读的人第一句就该知道「官方那条路走过没有」。
    if [ "${LOOM_DELIVER_NO_GATE:-0}" = "1" ]; then
      echo "- 官方重走：**跳过**（LOOM_DELIVER_NO_GATE=1）—— 这份交付没有官方重跑的证据"
    else
      echo "- 官方重走：$(head -c 300 "$_L/gates/${DTAG:-}-official.json" 2>/dev/null | tr -d '\n' || echo 无)"
      echo "  原文 $_L/gates/${DTAG:-}-official.txt"
    fi
  fi
  echo "- 文件数：$(find . -type f | wc -l)，合计 $(du -sh --apparent-size . | cut -f1)"
  echo "- 镜像：$("$LOOM_PY" -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d.get("id"),"归档",d.get("archive"),d.get("archive_sha256"))' environment/IMAGE.json 2>/dev/null)"
  echo "- 臂：$(head -c 400 evidence/arms.json 2>/dev/null | tr -d '\n')"
  echo "- 泄漏扫描：$(head -c 200 evidence/leakscan.json 2>/dev/null | tr -d '\n')"
  echo
  echo "## 自己验一遍"
  echo
  echo '```bash'
  echo "bash environment/load.sh                       # 把成品镜像装进本地 docker（核对 id）"
  echo "python3 \$CODE/tools/check_delivery.py . --quality \$ADAPTER/quality.toml"
  echo "python3 \$CODE/tools/run_arms.py .             # 参考解满分、空解零分、作弊臂零分"
  echo "harbor run -p . -a <参考解 agent>              # 接手的人：一条命令（我们这边叫 solution 臂）"
  echo '```'
} > ACCEPTANCE.md
)
# 持车道锁刷新目录并查重，再发布，避免等待锁时出现的新类别被漏掉。
flock -x "$DELIVERY_LOCK"
if [ -n "$LANES" ] && [ ! "$LANES" -ef "$P" ]; then
  exec {LANE_LOCK}<"$LANES"
  flock -x "$LANE_LOCK"
fi
skip_existing_delivery
mv -T -- "$STAGE/pkg" "$D"
if [ -n "${LANE_LOCK:-}" ]; then
  exec {LANE_LOCK}<&-
fi
cd "$D"
loom_event "$ID DELIVER $BATCH files=$(find . -type f | wc -l)"
if [ -d "${_L:-/nonexistent}" ]; then
  # 记上**哪一轮**被交付了：同一条线会在加固之后重新交付（blink i6 是 11-27 那版的硬化重交付），
  # 所以「交付过」不能是个布尔值，否则改好的版本永远收不上来。
  printf 'i%s %s %s %s\n' "$(cat "$_L/IROUND" 2>/dev/null || echo ?)" "$BATCH" "$(basename "$D")" \
         "$(date -u '+%F %T')" >> "$_L/DELIVERED"
fi
echo "冻结在 $D"

# ---- 让交付包活过这台机器（issue #175）------------------------------------
# 2026-12-14：跑着 59 条线的那台机器被回收重建（主机密钥变了），39 道 harbor=OK
# 的题包连同轨迹一起消失。那之前，仓里没有任何把交付推到节点之外的路径 ——
# `deliver.sh` 只写 out/pkg，而 /nvme 是节点本地盘。
#
# 落点用桶：仓里唯一被证明可用的外部通道是 pull_superset.sh 的 petrel 远端
# （实测 `rclone lsd` 对那个远端 ⇒ rc=0）。别假设有共享盘可写：实测的执行机上
# 一个共享盘挂载都没有，只有本地盘 —— 所以落点必须是远端对象存储，不是某个目录。
#
# **这一段不改任何判决**：没设就只提示、上传失败就留标记，交付照常完成。
# 要不要让 harbor 在没镜像时拒绝标 OK，是口径问题，等裁定。
if [ -z "${LOOM_DELIVERY_MIRROR:-}" ]; then
  echo "  ⚠ LOOM_DELIVERY_MIRROR 没设 —— 这个包**只存在于本机**。"
  echo "    机器一回收它就没了（issue #175：一次 pod 回收抹掉 39 道已交付题包）。"
  echo "    设成一个 rclone 远端路径即可，例如 petrel:<桶>/<前缀>。"
elif ! command -v rclone >/dev/null 2>&1; then
  echo "  ⚠ 设了 LOOM_DELIVERY_MIRROR 但这台机器上没有 rclone —— 包没有备份。"
  : > "$D/MIRROR-FAILED"
  echo "no-rclone" >> "$D/MIRROR-FAILED"
else
  _dest="${LOOM_DELIVERY_MIRROR%/}/$(basename "$D")"
  # petrel 桶**不能走代理**（带代理 403，resources.yaml 里的实测记录）。
  # **退出码不经管道取**：`cmd | tail` 的码是 tail 的，0 是假的
  # （这是我自己记过的坑，差点又踩）。先落日志，再单独 tail。
  _mlog=$(mktemp)
  if env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY \
       rclone copy -- "$D" "$_dest" > "$_mlog" 2>&1; then
    echo "  已镜像到 $_dest"
    rm -f "$_mlog"
  else
    tail -3 "$_mlog"
    rm -f "$_mlog"
    echo "  ⚠ 镜像到 $_dest 失败 —— 包只存在于本机（issue #175）"
    : > "$D/MIRROR-FAILED"
    echo "$_dest" >> "$D/MIRROR-FAILED"
  fi
fi

# 要把「没备份」变成硬阻断，设 LOOM_REQUIRE_MIRROR=1（#175 建议 1）。
# 默认不开：这是产量/严格度的取舍，属协调方的裁定，不该由这个脚本决定 ——
# 和 harbor.sh 里 LOOM_REQUIRE_BLIND 一个口径。
#
# **包不删。** 已经冻结在盘上的产物不因为备份失败而销毁：删掉它只会让问题更难查，
# 而且那正是「守护跑了 4 天删掉 180 个归档」的那个形状。留着 + 退非零，
# 让上游知道这次交付没完成。
if [ "${LOOM_REQUIRE_MIRROR:-0}" = 1 ] && [ -e "$D/MIRROR-FAILED" ]; then
  echo "  ✗ LOOM_REQUIRE_MIRROR=1 下，没备份就不算交付完成 —— 包留在 $D，但这次判失败"
  exit 2
fi
if [ "${LOOM_REQUIRE_MIRROR:-0}" = 1 ] && [ -z "${LOOM_DELIVERY_MIRROR:-}" ]; then
  echo "  ✗ LOOM_REQUIRE_MIRROR=1 但没设 LOOM_DELIVERY_MIRROR —— 没有落点，这次判失败"
  exit 2
fi
