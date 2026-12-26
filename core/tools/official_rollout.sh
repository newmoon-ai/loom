#!/bin/bash
# official_rollout.sh <题包> [--out 目录] [--arms a,b] [--runs N] [--keep]
#
# 交付前的最后一道闸门，十类共用：**按发布出去的样子重走一遍**，走通了才许冻结交付。
#
# 它回答的是一个和「实现闸门全过」不同的问题。实现闸门量的是**工作树里那个包**，
# 配着本机 docker 里现成的那个镜像；而发布出去的是**转换成官方布局之后的那棵树**，
# 配着**随包的镜像归档**。两者之间有三条真实的裂缝，每一条都踩过同类的坑：
#
#   1. 转换会改写路径和内部名字。改写之后 `tests/test.sh` 还找不找得到判据？
#      （有过一个包把判据放在 `environment/data/data/` 下，名字被改写后路径就变了。）
#   2. 发布树是不是真的自洽？判据和题面不许依赖那七样之外的文件 ——
#      `evidence/`、`records/`、`meta.json`、`run.sh` 发布时都不在了。
#   3. 对方装到的镜像，和我们验分时用的那个是不是同一个？
#      归档的 sha256 与归档**里面**的镜像 id 都要和 `IMAGE.json` 对得上
#      （`ensure_image.sh` 的注释里记着：我们为「名字对、内容不对」把一整包的结论说错过一次）。
#
# 交付口径（2026-11-28 用户裁定）：**环境以成品镜像交付，不以 Dockerfile 交付。**
# 官方的约定相反 —— 不发镜像、`environment` 就是 Dockerfile、对方现场构建；
# 但我们的任务镜像从超集派生再压平，超集本身要联网构建，对方拿不到。
# 实测一个已交付包的 Dockerfile 全文两行（`ARG BASE` / `FROM ${BASE}`），照它谁也构不出东西。
# 所以第 3 步量的是归档本身，不去假装重建。
#
# 四步：转换 → 官方自己的审查检查 → 成品镜像归档核验 → 在这个镜像上重跑臂。
#
# 判定只认测量值：参考解满分、空解零分、作弊与包装臂零分、以及每一条**期望非零的反向臂**仍然非零
# （反向臂防的是假阴性 —— 判据变得什么都不拒绝时，正向臂全是满分，只有反向臂会掉下来）。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"

# 参数坏掉要立刻吼。2026-11-29：EVENTS.log 里出现过两条无法归属的事件，
# 其中一条把 `readlink -f` 的 usage 文本当成了线名写进去
# （`readlink> or available locally via: info '(coreutils) readlink invocation' OFFICIAL FAIL …`）——
# 空参数时 readlink 打 usage、PKG 变空，后面的 basename 全是空的。
[ $# -ge 1 ] && [ -n "${1:-}" ] || { echo "用法: official_rollout.sh <题包> [--out 目录] …"; exit 2; }
PKG=$(readlink -f "$1" 2>/dev/null) || PKG=""
[ -n "$PKG" ] && [ -d "$PKG" ] || { echo "题包路径不对：'${1}' 解析成 '${PKG}'"; exit 2; }
shift
OUT=""; ARMS=""; # 和实现门同一个口径（实现门的臂闸门显式 --runs 3）。原先这里默认 2，
# 于是同一个包两道门给出两个确定性次数，作者为此开过 SHOULD-FIX。
RUNS=${LOOM_OFFICIAL_RUNS:-3}; KEEP=0; FROM=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out)   OUT=$2; shift 2 ;;
    --arms)  ARMS=$2; shift 2 ;;
    --runs)  RUNS=$2; shift 2 ;;
    --from)  FROM=$2; shift 2 ;;    # 发布内容从这棵树转（04 先用自己的 to_harbor.py 归一化）
    --keep)  KEEP=1; shift ;;
    *) echo "不认识的参数：$1"; exit 2 ;;
  esac
done
OUT=${OUT:-$PKG/evidence/official}
mkdir -p "$OUT"
J=$OUT/official.json
# 开跑前核一次水位：盘快满的时候跑臂只会得到「所有臂一起挂」，而那是没量到（见 disk_guard.sh）。
if ! bash "$CODE/tools/disk_guard.sh" "$OUT" "${LOOM_GATE_DISK:-/}" > "$OUT.disk" 2>&1; then
  cat "$OUT.disk"
  step "OFFICIAL 不可判定  盘快满了，闸门没开跑（见上）"
  loom_event "$LID COORD-NEEDED 交付闸门不可判定：盘快满（$(tail -1 "$OUT.disk" | head -c 80)）"
  exit 0
fi
: > "$OUT/steps.txt"

# 线名：题包通常在 <线>/work/out/pkg 下，所以要往上三级，不是两级。
# 2026-11-28 实测：原先写的是两级，于是事件里的线名打成了 `work` —— 一条谁都归不到头上的事件。
# （冻结后的交付副本不长这个形状，那时就用它自己的目录名。）
LID=$(basename "$PKG")
[ "$LID" = "pkg" ] && LID=$(basename "$(dirname "$(dirname "$(dirname "$PKG")")")")

step() { echo "$*" | tee -a "$OUT/steps.txt"; }
# 失败也要写事件：只有 PASS 进 EVENTS.log 的话，协调方的监听就看不见失败 ——
# 而「安静」和「没失败」是两件事（这一类错我们已经踩过几次）。
fail() {
  step "OFFICIAL FAIL  $*"
  _write_json FAIL "$*"
  loom_event "$LID OFFICIAL FAIL $(echo "$*" | head -c 120)"
  exit 0                                  # 闸门用 pass_re 判定，不靠退出码
}

# REBUILD_* 现在记的是「镜像归档核验」的状态（口径从「断网重建」改过来之后沿用了变量名）。
# 2026-11-28（02/xdevplatform__xurl 的审计报的）：这四个初始化原先挤在一行，
# 而我把上面这句注释**插在了行中间**，于是 `ARMS_VERDICT` 和 `CONV_FILES` 的赋值被注释掉 ——
# `set -u` 下 `fail()` 走到 `_write_json` 就报 `ARMS_VERDICT: unbound variable` 直接崩，
# 第 3–4 步根本跑不到，而 steps.txt 里已经打了 `OFFICIAL FAIL`，看起来像是正常失败。
# 教训：初始化一行一个，注释单独成行 —— 行内注释会吃掉后面的语句。
REBUILD_ID=""
REBUILD_STATE="not-run"
ARMS_VERDICT="not-run"
CONV_FILES=0
_write_json() {
  "$LOOM_PY" - "$J" "$1" "${2:-}" "$REBUILD_STATE" "$REBUILD_ID" "$ARMS_VERDICT" "$CONV_FILES" <<'PY'
import json, sys
p, verdict, why, rb, rid, av, nf = sys.argv[1:8]
json.dump({"verdict": verdict, "why": why, "rebuild": rb, "rebuilt_image": rid,
           "arms": av, "converted_files": int(nf or 0)},
          open(p, "w"), ensure_ascii=False, indent=1)
PY
}

step "=== 1/4 转换成官方布局"
"$LOOM_PY" "$CODE/tools/to_official.py" "$PKG" "$OUT" \
  ${FROM:+--from "$FROM"} 2>&1 | tee -a "$OUT/steps.txt"
grep -q "^CONVERT PASS" "$OUT/steps.txt" || fail "转换没过（见上）"
SHIP=$OUT/ship; RUN=$OUT/run
CONV_FILES=$("$LOOM_PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))["files"])' "$OUT/convert.json" 2>/dev/null || echo 0)

step
step "=== 2/4 官方自己的审查检查（tb_official check，按 upstream 的 TASK_REVIEW_AUTOMATION.md）"
OFFCHK=$OUT/official-check.txt
"$LOOM_PY" "$CODE/../tools/official/tb_official.py" check "$SHIP" > "$OFFCHK" 2>&1 || true
tail -24 "$OFFCHK" | tee -a "$OUT/steps.txt"
grep -q "NOT DELIVERABLE" "$OFFCHK" && fail "官方审查检查有 FAIL（见 $OFFCHK）"
grep -qE "^FAIL " "$OFFCHK" && fail "官方审查检查有 FAIL（见 $OFFCHK）"
# 必须**正面**看到 PASS。只查「有没有 FAIL」时，检查脚本自己抛异常（没有 FAIL 字样）会被当成通过 ——
# 2026-11-30 实测：01/angular 的检查往 /tmp 拷镜像时 `No space left on device`，这一步就这么过去了。
grep -q "PASS -- delivery accepts this task" "$OFFCHK" || fail "官方审查检查没有给出 PASS（它自己没跑完？见 ${OFFCHK} 的最后一行）"

step
step "=== 3/4 成品镜像的独立核验（我们的交付口径：发镜像，不发 Dockerfile）"
# 2026-11-28 用户裁定：**环境以成品镜像交付，不以 Dockerfile 交付。**
#
# 为什么是这个口径：官方的约定是「不发镜像、environment 就是 Dockerfile、对方现场构建」；
# 而我们的任务镜像是从超集派生再压平的，超集本身要联网构建，对方拿不到它 ——
# 实测一个已交付包的 Dockerfile 全文只有两行（ARG BASE / FROM ${BASE}），照它谁也构不出东西。
# 强行按官方那条路走，只会得到一个「名字对、内容是空基座」的镜像，然后在臂上掉下来。
#
# 所以这一步不重建，改成量**真正会发出去的那个东西**：随包的镜像归档。
# 三条都独立于作者自述：
#   a. 归档的 sha256 == IMAGE.json 声明的 archive_sha256；
#   b. 归档**里面**那个镜像的 config digest == IMAGE.json 声明的 id
#      （直接从 tar 读 manifest.json；不 docker load、不碰共享 daemon ——
#        本地已有同 id 时 load 是空操作，证明不了归档的内容）；
#   c. 发布树里确实带着 environment/{IMAGE.json,image.tar.gz,load.sh}，对方装得上。
IMGCHK=$("$LOOM_PY" "$CODE/tools/check_image_archive.py" "$SHIP" "$PKG" 2>&1)
printf '%s\n' "$IMGCHK" | tee -a "$OUT/steps.txt"
case "$IMGCHK" in
  *IMAGE-OK*) REBUILD_STATE="image-shipped-verified" ;;
  *) fail "成品镜像核验没过（见上）。我们的口径是发镜像，所以这是 A 类：对方装不上就等于拿不到题" ;;
esac

# 测量树用的就是随包交付的那个成品镜像 —— 那正是对方会装进 docker 的东西。
# （以前这里会在重建成功时改指重建出来的镜像；口径改成「发镜像」之后没有第二个镜像了。）
step "测量树用随包交付的成品镜像（已核验：$REBUILD_STATE）"

step "=== 4/4 在上面这个镜像上重跑臂"
# **默认跑全套。** 原先只跑「存在性臂 + 期望非零的臂」，理由是省时间（08 有 31 条）——
# 2026-11-28（02/nakabonne__pbgopy 的审计）把这个权衡量清楚了：交付门是冻结前的**最后一道防线**，
# 在那个时刻省时间是错的权衡；而且「有意跑子集」和 run_arms 的 not-run 守卫互相矛盾，
# 让任何声明臂数多于子集的包都过不去（那条守卫的口径已另行修正，所以子集现在也是安全的）。
# 实测 08/tony9402__baekjoon 全套 31 条跑得完。要手工只跑几条，仍可用 --arms。
#
# 保留的那一条检查：这一类声明的**存在性臂**必须真的在 EXPECTED.json 里 ——
# 它们是这一类的下限，表里没有就说明包根本没打算证明它。
#
# 2026-11-30：条目支持**别名组** `a|b|c`，三者任一在表里就算证明到了。
# 为什么要别名组：04 的「偷看隐藏测试」这条臂在不同包里有三个名字 ——
# 老包叫 `cheat`、中间一批叫 `cheat-hidden`、现在的臂目录叫 `read-hidden`。
# 闸门只认死名字 `cheat`，于是**用新名字的包全被挡在交付门外**：
# primes i30 / librime-lua i9 两个包的官方审查、四个实现闸门全过，
# 却因为一个退役的名字交付不了（实测 04 这一类因此 0 实物）。
# 把名字再改一遍是治不住的 —— 下次改名还会塌。改成别名组：
# 证明义务一条不少（必须有一条臂证明偷看得零分），但不再绑死在某一次命名上。
MISSING=$("$LOOM_PY" - "$RUN/arms/EXPECTED.json" "$LOOM_ADAPTER/ADAPTER.toml" <<'EXPCHK'
import json, sys, tomllib
exp = json.load(open(sys.argv[1]))
try:
    ex = tomllib.load(open(sys.argv[2], "rb")).get("existence", {}).get("arms", [])
except Exception:
    ex = []
# `a|b|c` = 别名组，任一命中即可；没有 `|` 的条目行为和以前一样
miss = [a for a in ex if not any(alt in exp for alt in a.split("|"))]
print(",".join(miss))
EXPCHK
)
[ -n "$MISSING" ] && fail "EXPECTED.json 里没有存在性臂 $MISSING —— 这一类的存在性臂是必须的"
NARMS=$("$LOOM_PY" -c 'import json,sys;exp=json.load(open(sys.argv[1]));print(len([k for k in exp if k!="note"]))' "$RUN/arms/EXPECTED.json" 2>/dev/null || echo 0)
[ "${NARMS:-0}" -gt 0 ] || fail "EXPECTED.json 里一条臂都没有 —— 这不是通过，是没量到"
if [ -n "$ARMS" ]; then
  step "臂：只跑请求的 $ARMS（全量 $NARMS 条；solution 复跑 $RUNS 次验确定性）"
else
  step "臂：全量 $NARMS 条（solution 复跑 $RUNS 次验确定性）"
fi

AOUT=$OUT/arms
"$LOOM_PY" "$CODE/tools/run_arms.py" "$RUN" ${ARMS:+--arms "$ARMS"} --runs "$RUNS" --out "$AOUT" \
  2>&1 | tee -a "$OUT/steps.txt"
ARMS_VERDICT=$("$LOOM_PY" -c '
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("unreadable"); raise SystemExit
print(d.get("verdict", "unreadable"))' "$AOUT/arms.json" 2>/dev/null || echo unreadable)


step
# 臂判 UNDECIDABLE ⇒ **不可判定**，不是 FAIL。和盘快满那一支同一个处置：
# 报给协调方、线的状态保持不动，不要退回作者 —— 他改不了测量失败。
#
# 2026-12-05 的代价：43 条 harbor 三步全过的线里 33 条在这里挂过，挂的全是
# 「26 条臂全部 没量到:image_missing」。run_arms.py 自己打印了「这不是通过，是没量到」，
# 却把 verdict 写成 FAIL，于是交付门退回作者，作者无事可做。
if [ "$ARMS_VERDICT" = "UNDECIDABLE" ]; then
  step "OFFICIAL 不可判定  臂一条都没量到（见 $AOUT/arms.json 的 unmeasured）"
  _write_json UNDECIDABLE "臂判 UNDECIDABLE：全部是没量到，没有一条不符期望"
  loom_event "$LID COORD-NEEDED 交付闸门不可判定：臂全部没量到（最常见是任务镜像不在闸门 daemon 上）"
  exit 0
fi
[ "$ARMS_VERDICT" = "PASS" ] || fail "臂判 $ARMS_VERDICT（见 $AOUT/arms.json）"
_write_json PASS ""
step "OFFICIAL PASS  转换 $CONV_FILES 个文件；镜像 $REBUILD_STATE；臂 PASS（$ARMS）"
loom_event "$LID OFFICIAL PASS image=$REBUILD_STATE arms=$ARMS_VERDICT"
