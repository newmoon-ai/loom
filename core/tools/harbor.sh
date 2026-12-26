#!/bin/bash
# harbor.sh up|rollout|verify|all <题包>   —— 审计判 READY 之后，作者自己在官方布局上一键三连。
#
# 为什么要有这一段（用户 2026-12-04 裁定：READY 和交付要分开）：
# 以前「转成官方布局 → 在重建出来的镜像上重跑 → 真解一遍」全挤在**冻结那一刻**由协调方跑。
# 作者看不见过程，挂了就整轮退回。实测代价：
#   * 01/angular 三门全过、审计 READY，交付门才挂在 instruction-network（题面写断网、官方布局没声明）；
#   * 09/git 挂在 score-channel；两条都是作者一行就能改的东西；
#   * 09/babel 更糟 —— 29 条臂全按期望、参考解三次 1.0，**交付之后**第一次真解才发现
#     契约没规定 caret 行的缩进。那种问题闸门永远抓不到，只有真解能抓。
#
# 三步各回答一个不同的问题：
#   up      转成官方布局，然后**以求解者的身份**起一次容器：他看到的是什么？判据藏住了吗？
#   rollout 真解一遍（断网、成品镜像、同一套判据）—— 题到底可解吗、公平吗？
#   verify  官方审查 + 从随包归档重建镜像 + 在重建出来的那个镜像上重跑全部臂 —— 发布出去还成立吗？
#   all     依次三步，全过才写 harbor/OK。
#
# 有问题就改、再跑一次。冻结交付只认 harbor/OK，所以「第一次发现问题」不会再发生在交付那一刻。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

CMD=${1:-all}
case "$CMD" in up|rollout|verify|all) ;; *) echo "用法: harbor.sh up|rollout|verify|all <题包>"; exit 2 ;; esac
PKG=$(readlink -f "${2:-$P/work/out/pkg}" 2>/dev/null) || PKG=""
[ -n "$PKG" ] && [ -d "$PKG" ] || { echo "题包路径不对：'${2:-}' 解析成 '${PKG}'"; exit 2; }
# 线目录：题包在 `<线>/work/out/pkg`。推不出来就把产物放题包旁边。
L=$(cd "$PKG/../../.." 2>/dev/null && pwd -P) || L=""
[ -n "$L" ] && [ -d "$L/work" ] || L=$(dirname "$PKG")
LID=$(basename "$L")
H=$L/harbor; mkdir -p "$H"

# 题包指纹：文件的 mtime+大小+路径。三步各记一次，攒齐三步**同一个指纹**才算过。
#
# 为什么要指纹（2026-12-04 自己踩的）：标记原先只在 `all` 那一支写，
# 而输入里明写了三条命令可以分开跑 —— 作者照着分开跑，三步全绿却拿不到标记、交不了。
# 改成「攒齐三步」之后又有新风险：某一步 OK 之后作者改了包、只重跑了另一步，
# 旧的 OK 还在 LAST 里躺着。指纹把这条堵住：包一动，之前的 OK 全部作废。
fp() { bash "$CODE/tools/pkg_fp.sh" "$PKG"; }
FP=$(fp) || FP=""

maybe_ok() {
  # 指纹算不出来 ⇒ 这一段的保证不成立，不写标记（常设规则 29：别给假答案）。
  [ -n "$FP" ] || { say "算不出题包指纹 —— 不写 harbor/OK（宁可挡住，也不要给一个假的签收）"; return 0; }
  # 三步都以当前指纹过了 ⇒ 写标记。作者改不了这个判断：指纹是现算的。
  for s in up rollout verify; do
    [ "$(cat "$H/ok-$s" 2> /dev/null)" = "$FP" ] || return 0
  done

  # ---- 凭据必须点名它量到了什么（2026-12-13，issue #119）----
  #
  # 原先这里只写日期+指纹，于是 `harbor/OK` 在两种完全不同的情况下**一字不差**：
  #   (a) 三步都真的量过了；
  #   (b) rollout（断网盲解）因为没配解题端点被跳过 —— 上面那个 case 分支
  #       只在**日志里**喊了一句「这一步没做数，别当成过了」，而 `good rollout`
  #       在 case 之前就已经写下 ok-rollout 了。
  #
  # 实测代价：一批 23 道交付里 **8 道的 rollout 是 skipped**，而它们的 harbor/OK
  # 和真测过的那 15 道长得一样。一个作者自己在报告里写明了这件事
  # （「skipped（没量到，不是通过）… 但我不把它当成真解过了」并提了 COORD-NEEDED），
  # 另一条同样 skipped 的线没有任何说明 —— 也就是说这件事是否被披露，
  # 取决于作者的自觉，而不取决于凭据。
  #
  # 所以：**文件名不动**（`harbor/OK` 是下游契约，改名会让交付闸门读不到），
  # 换的是**内容** —— 把三步各自的测量状态写进去，并给「没量到」一个
  # 单独的标记文件，让 `[ -e ... ]` 这种最粗的检查也看得见。
  _rd=$(cat "$H/ok-rollout.detail" 2> /dev/null || echo "")
  rm -f "$H/ROLLOUT-NOT-MEASURED"
  case "$_rd" in
    blind=skipped*|blind=gave-up*|blind=capped-short-budget*)
      # 这三种都是**关于我们这侧的**，不是关于题的：没端点、解题者没动手、撞了我们给的时限。
      # 它们不该挡交付（现有设计），但更不该被签收成「盲解过了」。
      printf '%s\n' "$_rd" > "$H/ROLLOUT-NOT-MEASURED"
      _rs="NOT-MEASURED($_rd)"
      ;;
    "") _rs="UNKNOWN(没记下 rollout 的测量状态)" ;;
    *)  _rs="measured($_rd)" ;;
  esac
  printf '%s %s fp=%s up=measured rollout=%s verify=measured\n' \
    "$(date '+%F %T')" "$(basename "$PKG")" "$FP" "$_rs" > "$H/OK"
  note "OK rollout=$_rs"
  case "$_rs" in
    measured*)
      say "三步都以当前的题包过了 —— 写了 $H/OK，可以交付了" ;;
    *)
      say "up 和 verify 过了，**但 rollout 没量到**（$_rd）"
      say "   写了 $H/OK，内容里点名了这件事，并留下 $H/ROLLOUT-NOT-MEASURED"
      say "   这道题的可解性与公平性是「量不到」—— 不是通过，也不是不合格"
      # 要把「没量到」变成硬阻断，设 LOOM_REQUIRE_BLIND=1。
      # 默认不开：这是产量/严格度的取舍，属协调方的裁定，不该由这个脚本替人定。
      if [ "${LOOM_REQUIRE_BLIND:-0}" = 1 ]; then
        rm -f "$H/OK"
        bad rollout "LOOM_REQUIRE_BLIND=1 下，rollout 没量到就不签收（$_rd）"
      fi
      ;;
  esac
}

say()  { echo "[$(date '+%T')] $*"; }
note() { command -v loom_event > /dev/null 2>&1 && loom_event "$LID HARBOR $*" || true; }
# 一步的成败各记一个标记文件，内容是当时的题包指纹。
#
# 2026-12-04 的代价：原先成败都写进同一个 LAST，而 bad() 是**截断**写 —— 一步失败就把
# 另外两步的 OK 记录擦掉。verify 要跑 47 分钟，作者为一次 rollout 失败得把它重跑一遍。
# 现在 FAIL 只删自己那一步的标记，另外两步的还在；LAST 退化成一本人读的流水账（追加）。
bad()  { echo "HARBOR $1 FAIL $2"; printf '%s FAIL %s\n' "$1" "$2" >> "$H/LAST"
         # 连同那一步的测量状态一起删：留着一份陈旧的 .detail，会让下一次的
         # 签收把「上一轮量到的状态」写成这一轮的 —— 凭据又一次说了它没证明的事。
         rm -f "$H/ok-$1" "$H/ok-$1.detail" "$H/OK" "$H/ROLLOUT-NOT-MEASURED"
         note "$1 FAIL $(echo "$2" | head -c 100)"; exit 1; }
good() { printf '%s\n' "$FP" > "$H/ok-$1"
          # `ok-<步>` 的内容必须**只有指纹** —— maybe_ok 拿它和现算的指纹做字符串相等比较。
          # 所以测量状态另存一个文件，不往 ok-<步> 里塞（塞了那个比较就永远不等，
          # 三步全绿也拿不到签收 —— 2026-12-04 已经为「标记只在 all 那支写」付过一次这种代价）。
          [ -n "${2:-}" ] && printf '%s\n' "$2" > "$H/ok-$1.detail"
          printf '%s OK %s %s\n' "$1" "$FP" "${2:-}" >> "$H/LAST"; }

step_up() {
  say "up：转成官方布局，再以求解者的身份起一次容器"
  rm -rf "$H/official"
  "$LOOM_PY" "$CODE/tools/to_official.py" "$PKG" "$H/official" > "$H/up.txt" 2>&1 \
    || { tail -20 "$H/up.txt"; bad up "转换失败（见 harbor/up.txt）"; }
  read -r NF LEAK <<< "$("$LOOM_PY" -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(d.get("files", 0), len(d.get("leaking") or []))' "$H/official/convert.json" 2>/dev/null || echo "0 0")"
  [ "${NF:-0}" -gt 0 ] || bad up "转换出 0 个文件"
  [ "${LEAK:-0}" -eq 0 ] || bad up "官方布局里有 $LEAK 处还指着我们的内部路径（见 convert.json 的 leaking）"
  ID=$("$LOOM_PY" -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(d.get("id") or d.get("tag") or "")' "$PKG/environment/IMAGE.json" 2>/dev/null)
  [ -n "$ID" ] || bad up "environment/IMAGE.json 里没有镜像 id"
  # 求解者视角：断网、不挂 /tests。判据可见 = 泄题，工作区不可写 = 做不了题。
  docker run --rm --network none --entrypoint sh "$ID" -c '
    [ -w /workspace ] && echo ws-writable || echo "!! /workspace 不可写"
    [ -e /tests ] && echo "!! /tests 求解阶段可见" || echo tests-hidden
    [ -e /logs/verifier ] && echo "!! /logs/verifier 求解阶段可见" || echo verifier-hidden' \
    >> "$H/up.txt" 2>&1 || bad up "镜像 $ID 起不来（见 harbor/up.txt）"
  if grep -q '^!!' "$H/up.txt"; then grep '^!!' "$H/up.txt"; bad up "求解者视角不对（见上）"; fi

  # ---- 封印要**验得过**，不是「在」（2026-12-13，issue #141）----
  #
  # 实测：`ship.SHA256SUMS` 在 `task.toml` 这一项上验不过，**28/28 道交付全中**，
  # 含此前已被独立复核过的 23 道。而且**只有这一项**挂：01-2 做了含镜像的全量校验，
  # 89 个文件里只有 task.toml。
  #
  # 不是「封印后被改」：shipped 的 task.toml 与作者 pkg 里那份逐字节相同，
  # 而封印记的是**第三个**哈希（两个都不等）；且 ship/task.toml 的 mtime
  # **早于** ship.SHA256SUMS。被封的是一份已经不在树里的 task.toml。
  #
  # 为什么这一条非加不可：产品自己的交付说明把它写成验收口 ——
  #   core/delivery/templates/RUN.md:43   sha256sum -c SHA256SUMS   # 必须全 OK
  # 而交付路径上**没有任何一步真跑过它**。此前的复核记的是「有没有封印」
  # （DELIVERY/README 写「包内有封印清单 23/23」），不是「验不验得过」——
  # 检查了存在性，当成了有效性。
  #
  # 放在 up 的最后：转换的全部写入都结束了。**不放实现期** ——
  # 那边刻意把封印从 ok 降成了 note（实测每轮封印 546 次工具调用、约 20% 作者工时，
  # 而且封完就过期），`tests/test_seal_is_a_delivery_time_thing.py` 钉着那条口径。
  _sums="$H/official/$(basename "$H/official/ship").SHA256SUMS"
  [ -f "$H/official/ship.SHA256SUMS" ] && _sums="$H/official/ship.SHA256SUMS"
  if [ -f "$_sums" ]; then
    # 整树校验含 image.tar.gz，几百 MB~几 GB；一轮一次，值这个时间。
    _bad=$( (cd "$H/official/ship" && sha256sum -c "$_sums" 2>&1 | grep -av ': OK$') || true )
    if [ -n "${_bad// /}" ]; then
      printf '%s\n' "$_bad" | head -20
      printf '%s\n' "$_bad" >> "$H/up.txt"
      # 判词要点名是哪些文件 —— 「封印挂了」和「task.toml 挂了」对修的人是两件事。
      bad up "封印验不过：$(printf '%s' "$_bad" | grep -ac 'FAILED') 项不匹配（见上与 harbor/up.txt）"
    fi
    say "   封印逐项验过（$(grep -ac . "$_sums") 项全 OK）"
  else
    # 没有封印文件也要出声 —— 「没封」和「封了且验过」不许在输出上同形。
    say "   **没有 ship.SHA256SUMS** —— 这一步没验到封印（不是「封印没问题」）"
  fi
  good up "files=$NF"
  say "up OK：官方布局 $NF 个文件，无内部路径残留；求解者看不到判据，工作区可写"
  sed -n '1,12p' "$H/official/ship/instruction.md" 2>/dev/null | sed 's/^/    │ /'
  note "up OK files=$NF"
}

step_rollout() {
  say "rollout：真解一遍（这一步最慢，离线构建类可能一小时以上）"
  # 解题镜像必须先在解题 daemon 上 —— 镜像随包带着归档，装它是我们的事，不是题的缺陷。
  #
  # 2026-12-04 的代价：这一段上线当晚 38 次真解判 not-measured，
  # `result.json` 里写着 `invalid_reason=image_missing`。根因是**我把步骤顺序排错了**：
  # all 原先是 up → rollout → verify，而装镜像是 verify（official_rollout）干的活，
  # 于是真解永远跑在装镜像之前。手工测的那次我恰好先跑 verify 才成功，没看出来。
  # 现在两头都堵：顺序改成 up → verify → rollout，这里再自己保证一次。
  bash "$CODE/tools/ensure_image.sh" "$PKG" >> "$H/rollout.txt" 2>&1 || true
  # 并发下瞬时失败是常事（实测同一条线第一次挂、第二次 reward=1.0 就过了），所以重试一次。
  local try line run_tag
  run_tag="harbor-$LID-$(date +%Y%m%d%H%M%S)-$$"
  for try in 1 2; do
    line=$(bash "$CODE/tools/slot.sh" solve "${LOOM_SOLVE_SLOTS:-4}" \
      bash "$CODE/tools/blind_solve.sh" "$PKG" "$run_tag-$try" 2>&1 \
      | tee -a "$H/rollout.txt" | grep -a '^blind=' | tail -1)
    case "$line" in
      blind=not-measured*) [ "$try" = 1 ] && { say "   没量到，重试一次（并发下常见）"; continue; } ;;
    esac
    break
  done
  [ -n "${line:-}" ] || line="blind=error 盲解自己挂了"
  say "rollout：$line"
  note "rollout $line"
  good rollout "$line"
  case "$line" in
    blind=ok*|blind=easy*) : ;;                       # 解出来了（easy 另说难度，不挡交付）
    blind=skipped*) say "   （没配解题端点 —— 这一步没做数，别当成过了）" ;;
    blind=suspect-unfair*)
      bad rollout "真解交了答案却判 0：按规则 28/3b 核一遍 —— 那个判零条件在题面里有原句吗？没有就是题面的问题" ;;
    blind=gave-up*)
      say "   （解题者几乎没动手就收尾 —— 关于它的数据，不是关于题的，不拦你）" ;;
    blind=capped-short-budget*)
      say "   （撞的是我们给的时限、不是题包声明的 —— 这条不算关于这道题的证据，不拦你）" ;;
    blind=capped*) say "   （解题者用满了题包声明的预算 —— 难，但不是不公平）" ;;
    *) bad rollout "没量出结果（$line）—— 先修到能量出来，再谈难度" ;;
  esac
}

step_verify() {
  say "verify：官方审查 + 从随包归档重建镜像 + 在重建出来的镜像上重跑全部臂"
  # 过全局并发闸：这一步是整条流水线最重的动作（12–29 条臂、每条一个容器、容器里并行编译）。
  # 不限并发的后果不是慢，是**判决会变**（见 slot.sh 顶部那段实测）。
  bash "$CODE/tools/slot.sh" verify "${LOOM_VERIFY_SLOTS:-4}" \
    bash "$CODE/tools/official_rollout.sh" "$PKG" --out "$H/verify" > "$H/verify.txt" 2>&1 || true
  read -r V ARMS RB WHY <<< "$("$LOOM_PY" -c '
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("unreadable - - 读不到 official.json"); raise SystemExit
print(d.get("verdict", "unreadable"), d.get("arms", "-"), d.get("rebuild", "-"),
      (d.get("why") or "-").replace("\n", " ")[:160])' "$H/verify/official.json" 2>/dev/null || echo "unreadable - - -")"
  say "verify：$V（臂 $ARMS，镜像 $RB）"
  note "verify $V arms=$ARMS image=$RB"
  good verify "arms=$ARMS image=$RB"
  [ "$V" = "PASS" ] || { sed -n '1,40p' "$H/verify.txt"; bad verify "$WHY"; }
}

case "$CMD" in
  up) step_up; maybe_ok ;;
  rollout) step_rollout; maybe_ok ;;
  verify) step_verify; maybe_ok ;;
  all)
    # `ok-*` 的通配顺带带走 `ok-<步>.detail`；`ROLLOUT-NOT-MEASURED` 不在那个通配里，
    # 要单独点名 —— 留着它，这一轮真测过了也会被看成「没量到」。
    : > "$H/LAST"; rm -f "$H/ok-"* "$H/OK" "$H/ROLLOUT-NOT-MEASURED"
    # 顺序要紧：verify 会从随包归档把镜像装上，rollout 才有东西可解。
    step_up; step_verify; step_rollout
    maybe_ok ;;
esac
