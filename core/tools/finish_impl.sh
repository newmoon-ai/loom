#!/bin/bash
# finish_impl.sh <ID> <N|K> <RC> <HASREP>
#
# impl_round.sh 的尾巴：闸门 → 快照 → 轮号 → STATE → 事件。
# 单独成一个脚本是为了让 loomd 的 reap() 在「agent 跑完了但尾巴丢了」时只补这一段。
# impl_round.sh 自己也调它，所以只有一份实现。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; L=$P/lines/$ID; N=$2; RC=${3:-0}; HASREP=${4:-1}
if [[ "${LOOM_BATCH:-}" == P19-checkpoint ]]; then
  exec "$LOOM_PY" -IB "$CODE/../tools/workspace_coordinator.py" finish "$L" "$N" "$RC"
fi
PKGDECL=$L/work/$("$LOOM_PY" "$CODE/tools/adapter.py" get artifact.package)
if [ ! -f "$PKGDECL/task.toml" ]; then
  FOUND=$(find "$L/work" -maxdepth 3 -name task.toml -not -path "*/snap/*" 2>/dev/null \
            | xargs -r -n1 dirname | while read -r d; do [ -f "$d/tests/test.sh" ] && echo "$d"; done)
  if [ -n "$FOUND" ]; then
    {
      echo "FAIL 题包放错了位置"
      echo "     闸门只检查声明的产物路径：${PKGDECL#$L/}"
      echo "     那里没有 task.toml。但下面这些目录里有一个像样的题包："
      echo "$FOUND" | sed "s#^$L/#       #"
      echo "     把它挪（或整体拷）到 ${PKGDECL#$L/}，再自己跑一遍闸门。不要两边各留一份。"
    } > "$L/gates/i$N-location.txt"
    loom_event "$ID PKG-MISPLACED i$N found=$(echo "$FOUND" | head -1 | sed "s#^$L/##")"
  fi
fi
GSUM=$(bash "$CODE/tools/run_gates.sh" "$L" implement "i$N")
CK=$(echo "$GSUM" | sed -n 's/^check=\([A-Za-z-]*\).*/\1/p')
[ $HASREP -eq 0 ] && CK="$CK-NO_REPORT"
PKG=$L/work/$("$LOOM_PY" "$CODE/tools/adapter.py" get artifact.package)
rm -rf "$L/snap/i$N"; mkdir -p "$L/snap/i$N"
# images are tens of GB and are rebuilt from the package, so the snapshot keeps everything but them
# 快照：全量拷一份（和交付门的 cp -al 不同，这里必须是独立副本 —— 审计方会拿它和工作树比）。
rsync -a --exclude 'images/' "$L/work/out/" "$L/snap/i$N/" 2>/dev/null || cp -a "$L/work/out/." "$L/snap/i$N/"
# 只留最近 5 份快照（外加已交付那一轮的）。
# 2026-11-29 实测：共享盘 50T 用了 87%、剩 6.9T；最大的一条线快照树 28G（06/arx-smoke），
# 而审计方实际引用的只有本轮和上一轮。留 5 份对长线是 2–3 倍的节省，且不加任何 IO。
# 试过 rsync --link-dest 对上一份做硬链接，放弃了：为了省一个不紧的资源，给每轮加了
# 「两棵树各读一遍」的 IO（--checksum 必带，否则同大小同秒的改动会被误链成上一轮的内容，自检实测到了）。
# 自动跑的 rm -rf 先确认自己在一条线里 —— 这个脚本被别处以别的 $L 调用时不许删东西。
_keep=$(cat "$L/DELIVERED" 2>/dev/null | grep -oE '^i[0-9]+' | tr -d i | tr '\n' ' ')
[ -f "$L/STATE" ] && [ -d "$L/snap" ] || _keep=SKIP
for _d in "$L"/snap/i*; do
  [ "$_keep" = SKIP ] && break
  _n=$(basename "$_d" | tr -d 'i')
  case "$_n" in ''|*[!0-9]*) continue ;; esac
  [ "$_n" -gt "$((N-5))" ] && continue
  case " $_keep " in *" $_n "*) continue ;; esac
  rm -rf "$_d" && echo "  清掉旧快照 snap/i${_n}（只留最近 5 份 + 已交付轮）"
  # 上面的 ${} 不是必须的，但别去掉：全角标点紧跟变量名时，**bash 3.2 + zh_CN.UTF-8**（Mac）会把
  # 「（」的第一个字节吃进变量名，set -u 下报「未绑定的变量」。合成机是 bash 5.2 + C.UTF-8，不受影响 ——
  # 所以引擎里另外 34 处同样写法**不是生产 bug**，不要去批量「修」它们；只是本机自检时会炸。
done
# 本轮的闸门原文也进快照 —— 审计方被要求核对「本轮闸门副本」，而快照只拷 work/out/，
# 闸门写在 $L/gates/ 且在作者结束之后才存在，于是那个要求结构上拿不到
# （2026-11-29：03/opsengine__cpulimit 的 snap/i13/gates/ 里只有 11-27 的 i1-*）。
# 各臂的 `submission/` 整树**不进**快照：它就在 gates/ 下，审计要看的是结果文件。
# 2026-11-30 实测（01 的一条线）：一轮的臂目录 9.9 GB / 124 万个文件，除掉 submission 只有 2 MB ——
# 每轮为这份没人看的副本多花 8 分钟，还占满盘的元数据操作。
mkdir -p "$L/snap/i$N/gates"
rsync -a --exclude 'submission' --exclude 'submission.tar.gz' "$L"/gates/i$N-* "$L/snap/i$N/gates/" 2>/dev/null \
  || cp -a "$L"/gates/i$N-*.txt "$L"/gates/i$N-*.json "$L/snap/i$N/gates/" 2>/dev/null || true
# 更早轮次的 submission 树也没人再看：只留本轮和上一轮的（已交付那一轮不动），后台删。
if [ "$_keep" != SKIP ]; then
  for _d in "$L"/gates/i*-arms; do
    [ -d "$_d" ] || continue
    _n=$(basename "$_d"); _n=${_n#i}; _n=${_n%-arms}
    case "$_n" in ''|*[!0-9]*) continue ;; esac
    [ "$_n" -gt "$((N-2))" ] && continue
    case " $_keep " in *" $_n "*) continue ;; esac
    ( nohup find "$_d" \( -name submission -o -name submission.tar.gz \) -prune -exec rm -rf {} + >/dev/null 2>&1 </dev/null & )
  done
fi
echo "$N" > "$L/IROUND"
# 用 CK 替掉 $GSUM 里的 check= 那个词再写状态（#84）。此前 CK 算出来一次没用过，
# 于是「作者这一轮没写报告」（HASREP=0）这个标注在实现期被丢掉 —— 而候选期
# （finish_cand.sh:24）是落进状态的，同一个参数两边待遇不同。
# HASREP=1 时 CK 就等于原值，所以那种情况下这是空操作；字段个数和顺序都不变。
# 消费者都兼容：deliver.sh 用的是 check=PASS* / check=UNDECIDABLE* 带尾通配，
# loomd.py 和 campaign_health.py 不解析 check=。
GSUM_STATE=$(echo "$GSUM" | sed "s/^check=[A-Za-z-]*/check=$CK/")
echo "IDONE i$N $GSUM_STATE rc=$RC $(date '+%F %T')" > "$L/STATE"
loom_event "$ID AUTHOR-END i$N rc=$RC $GSUM"
