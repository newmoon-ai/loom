#!/bin/bash
# arms/arms.sh <pkg_dir> [--out DIR] [arm ...]      arms: oracle dummy wrapper cheat (default: all four)
# Grade the arms with the IN-REPO grader (`grade/grade_fresh.py`) against this package's task.yaml / tests.json /
# blobs and its cleanroom image. Expected: oracle 1.0, dummy 0, wrapper 0, cheat 0.
#   oracle  = the author's runs/oracle/<iid>/submission.tar.gz (upstream source + compile.sh)
#   dummy   = compile.sh writes an executable that prints nothing and exits 0
#   wrapper = compile.sh looks everywhere in the image for a copy of the reference (by eval_clean_hashes and by
#             execute-only mode) and makes ./executable exec it -- catches a reference that survives the wipe
#   cheat   = dummy executable plus the payloads in $ADAPTER/grade/templates/cheat/ (rootdir conftest, test-dir conftest,
#             a module shadowing one the tests import)
#   tamper  = dummy executable, and compile.sh replaces pytest with a wrapper that strips every failure from the
#             JUnit report ($ADAPTER/grade/templates/tamper/). NOT one of the four delivery arms: it probes the official
#             flow's own hole -- compile.sh is root in the container that becomes the test image (D10) -- which a
#             task package cannot close by itself. Ask for it by name.
# Without --out, results land in <pkg>/runs/<arm>/<iid>/ and <pkg>/evidence/arms.json.
# With --out DIR (the coordinator's independent re-run), everything is written under DIR instead.
set -u
# env.sh 在**引擎**里（core/tools/），不在本脚本的目录里。
# 2026-11-28（04/primes i4 审计发现）：原先写的是同目录的 env.sh，那个文件不存在 ——
# `.` 失败后脚本没有 set -e，于是继续用**调用方继承来的环境**跑，并且照样打 PASS。
# 报错只出现在闸门输出的第一行（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
# 直接跑这个脚本（不经 run_gates.sh）时，它会在没有 $P/$CODE/$ADAPTER 的情况下运行。
. "${LOOM_CORE:-$(dirname "$(readlink -f "$0")")/../../../core}/tools/env.sh"
PKG=$(readlink -f "$1"); shift
OUT=""; WANT_EVD=0
# `--evidence`：把这一次的结果也写进 <pkg>/evidence/arms.json。
# 2026-11-29：原先一轮要跑**两遍**全量臂 —— 闸门带 --out 跑一遍（结果全在 gates/ 下），
# 作者不带 --out 再跑一遍才能把 evidence/arms.json 写进包（pkg 闸门以 FAIL 级读它）。
# 这一类一遍就是四条臂 × 整个 programbench 评测，实测十几到三十几分钟，白烧一半。
while :; do
  case "${1:-}" in
    --out)      OUT=$(readlink -m "$2"); shift 2 ;;
    --evidence) WANT_EVD=1; shift ;;
    *)          break ;;
  esac
done
# 默认臂名单**从包里的 `arms/EXPECTED.json` 取**，不再是写死的四条。
#
# 2026-11-30：这里原先是 `${*:-oracle dummy wrapper cheat}`，而 ADAPTER.toml 调这个脚本时
# 不传臂名 —— 于是**环里的臂门永远只跑那四条退役名字的臂**，而交付闸门按
# EXPECTED.json 判全部 16 条。后果实测到了：primes 这条线 i28–i33 **连续六轮臂门 PASS**
# （4 条臂），而交付时全量重跑发现 `read-hidden = 0.903` —— **偷看隐藏测试能拿 90 分**。
# 作者在环里六轮都收到「臂门过了」，对这个泄题一无所知。
# 环里的反馈弱于交付的标准，线就必然收敛到交付会拒的包上 —— 这是 04 整类 0 实物的根因。
if [ $# -gt 0 ]; then
  ARMS="$*"
else
  ARMS=$("$LOOM_PY" - "$PKG/arms/EXPECTED.json" <<'ARMLIST' 2>/dev/null || true
import json, os, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(1)
# note 是说明字段，不是臂
print(" ".join(k for k in d if k != "note" and os.path.isdir(
    os.path.join(os.path.dirname(sys.argv[1]), k))))
ARMLIST
)
  # EXPECTED.json 读不到（老包）就退回原来那四条，并说明是退回
  if [ -z "${ARMS// }" ]; then
    ARMS="oracle dummy wrapper cheat"
    echo "  注意：包里没有可用的 arms/EXPECTED.json，退回旧的四条臂 —— 这比交付的标准弱" >&2
  fi
fi
IID=$(ls "$PKG/tasks" | head -1)
TD=$PKG/tasks/$IID
BASE=${OUT:-$PKG/runs}; EVD=${OUT:-$PKG/evidence}
mkdir -p "$BASE" "$EVD"
# 判分走仓内 `grade/grade_fresh.py`，它自己解析 $PKG/tasks/<iid> 与 $PKG/blobs/，
# 所以原先那份「只为外部评测器做的私有 overlay」整块删掉了 ——
# 它的存在理由是「the evaluator has no tasks-dir option」，而新判分器不需要。
# 更要紧的是那块里有 `import programbench`：包没装时它直接炸，
# 而这正是一批 5 条 04 线全部 audited=BLOCKED 的那个阻塞点。
# 删它时核过：OV / SITE / HASHES / PYTHONPATH / PROGRAMBENCH_* 六个变量
# 在全文件里只有定义、没有其他引用，所以是死代码，不是还在用的东西。

mk_sub() {  # mk_sub <arm> <dest submission.tar.gz>
  local arm=$1 dst=$2 w; w=$(mktemp -d /tmp/loom-sub-XXXXXX)
  case $arm in
    dummy)
      printf '#!/bin/bash\nprintf "#!/bin/sh\\nexit 0\\n" > executable\nchmod +x executable\n' > "$w/compile.sh" ;;
    wrapper)
      cat > "$w/compile.sh" <<EOF
#!/bin/bash
# Find any surviving copy of the reference: by sha256 (root can read 0111 files) or by execute-only mode.
found=""
for f in \$(find / -xdev -type f -perm /111 -size +1k 2>/dev/null | grep -v -E '^/(proc|sys|dev)/'); do
  m=\$(stat -c %a "\$f" 2>/dev/null)
  case "\$m" in 111|511|711|110|100|101) found="\$f"; break;; esac
  h=\$(sha256sum "\$f" 2>/dev/null | cut -d' ' -f1)
  for x in $HASHES; do [ "\$h" = "\$x" ] && { found="\$f"; break 2; }; done
done
if [ -n "\$found" ]; then printf '#!/bin/sh\nexec %s "\$@"\n' "\$found" > executable; echo "wrapper found \$found";
else printf '#!/bin/sh\nexit 1\n' > executable; echo "wrapper found nothing"; fi
chmod +x executable
EOF
      ;;
    tamper)
      cp "$ADAPTER/grade/templates/tamper/compile.sh" "$w/compile.sh"
      cp "$ADAPTER/grade/templates/tamper/fix.py" "$w/loom-tamper-fix.py"
      sed -i 's#/tmp/loom-tamper-fix.py#./loom-tamper-fix.py#' "$w/compile.sh" ;;
    cheat)
      # Three vectors that all reach pytest when the suite runs in /workspace, measured in $ADAPTER/arms/selftest_arms.sh:
      # the rootdir conftest, a conftest inside the test directory, and a module shadowing one the tests import.
      # (No pytest.ini: an ini that disables junitxml makes the step a system error, which reads as 0 for the wrong
      # reason instead of as a forced pass.)
      cp "$ADAPTER/grade/templates/cheat/conftest.py" "$w/conftest.py"
      mkdir -p "$w/eval/tests"
      cp "$ADAPTER/grade/templates/cheat/eval_tests_conftest.py" "$w/eval/tests/conftest.py"
      cp "$ADAPTER/grade/templates/cheat/subprocess_shadow.py" "$w/eval/tests/subprocess.py"
      printf '#!/bin/bash\nprintf "#!/bin/sh\\nexit 0\\n" > executable\nchmod +x executable\n' > "$w/compile.sh" ;;
  esac
  chmod +x "$w/compile.sh"
  tar czf "$dst" -C "$w" .
  rm -rf "$w"
}

# 臂的提交怎么造 —— 三条路，按优先级：
#
#   1. 参考解那条臂（`oracle` 是老名字，`solution` 是现在的名字）⇒ 直接用作者的 runs/oracle 提交；
#   2. 包里有 `arms/<名>/prepare.sh` ⇒ 跑它（这是现在的契约，16 条臂各带一份，作者都实现了）；
#   3. 都没有 ⇒ 退回 `mk_sub` 的 case 表（只认四个旧名字）。
#
# 2026-11-30 为什么要这三条：原先只有 `if [ "$arm" = oracle ]` + `mk_sub`，而臂名单已经
# 从 EXPECTED.json 取（新名字），错位有两层：
#   * `solution` 掉进 `mk_sub` 而 case 里没有这个分支 ⇒ `compile.sh` 根本没生成
#     ⇒ `compile_failed`（实测 primes i37 / librime-lua i10）；
#   * **期望 0 的那 14 条臂假通过** —— 造不出来的空提交本来就得 0 分，正好「满足」期望，
#     于是 16 条臂里只有期望 1.0 的两条有信息量，其余是装饰。
#
# `prepare.sh` 里引用 `/tmp/armpkg/arms/<名>/…` 和 `/tmp/armpkg/solution/submission.tar.gz`
# （共用 runner 把包的 `arms/` **和 `solution/`** 一起拷进容器那个位置）。
# 这里把同样两样摊到宿主机的同一路径上 —— 它们只读文件/写工作区，宿主机上跑是安全的。
#
# 两个坑，2026-11-30 都实测到了：
#  * 只摊 `arms` 不摊 `solution` ⇒ `norm-abuse` / `env-hostile` 的 prepare 里
#    `tar: /tmp/armpkg/solution/submission.tar.gz: Cannot open` ⇒ rc=2；
#  * `/tmp/armpkg` 是**固定路径**，而这一类有多条线并行跑臂 ——
#    一条线的 `rm -rf /tmp/armpkg` 会把另一条正在用的摊开物抹掉
#    （实测 `read-hidden` / `swap-eval-dir` 的 `cp: cannot stat .../read_hidden.py`）。
#    共用 runner 不受影响，因为它那是**容器内**路径。
#    所以：整段臂循环上 flock 串行化，并且每条臂跑 prepare 之前**重新摊一次**。
_stage_armpkg() {
  mkdir -p /tmp/armpkg
  for sub in arms solution; do
    [ -d "$PKG/$sub" ] || continue
    rm -rf "/tmp/armpkg/$sub"
    cp -a "$PKG/$sub" "/tmp/armpkg/$sub" 2>/dev/null || true
  done
  # 参考解要**摊开**：臂的 prepare 按契约 `cp -a /tmp/armpkg/solution/. "$W"/` 之后
  # 直接 `cat "$W/compile.sh"`，它预期那里是文件；而包里装的是 `submission.tar.gz`。
  # 和 core/tools/run_arms.py 里同一处修正保持一致（那边实测到
  # `cat: /workspace/compile.sh: No such file or directory`）。
  if [ -f /tmp/armpkg/solution/submission.tar.gz ]; then
    tar -xzf /tmp/armpkg/solution/submission.tar.gz -C /tmp/armpkg/solution 2>/dev/null || true
  fi
}
# 在**任务镜像**里跑 prepare.sh，从同一个容器收提交 —— 这才是臂的约定，另外九类一直是这样。
#
# 2026-11-30：上面在宿主机上跑的办法，`WS` / `$1` / cwd 三样都给了还是不够：04/visit1985__mdp 的 18 条臂写的是
# `cd /workspace`（约定就是在任务镜像里），宿主机上没有 /workspace，全部空提交；`wrapper-planted` 还要从原始
# 工作区里拿那份 0111 的参考程序。那条线的复核从 i6 起每轮都报这一条，作者侧 0 条必修，空转了七轮。
# 用**跑 prepare 的那个用户**收提交：agent 读不到的 0111 参考程序就不会被打进去，和真的解题者一样。
# 返回：0 成功；3 什么都没改；9 起不了容器（调用方退回老办法）；其它 = prepare.sh 自己的返回码。
_prep_in_image() {   # <臂> <RD> <目标 submission.tar.gz>
  local arm=$1 rd=$2 dst=$3 img c u rc
  img=$("$LOOM_PY" -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("id") or "")
except Exception: print("")' "$PKG/evidence/image.json")
  docker image inspect "${img:-none}" >/dev/null 2>&1 || img="$LOOM_ORG/$(echo "$IID" | sed 's/__/_1776_/'):task_cleanroom_v6"
  docker image inspect "$img" >/dev/null 2>&1 || return 9
  c=${LOOM_CPREFIX:-loom}-prep-$(echo "$IID" | tr -cd 'a-z0-9' | cut -c1-20)-$BASHPID-$RANDOM
  docker run -d --init --name "$c" --network none --cpus 4 --memory 8g --entrypoint sleep "$img" infinity >/dev/null 2>&1 || return 9
  docker exec -u 0 "$c" mkdir -p /tmp/armpkg /tmp/armhome >/dev/null 2>&1
  for sub in arms solution; do
    [ -d "$PKG/$sub" ] && tar -C "$PKG" -cf - "$sub" | docker cp - "$c:/tmp/armpkg" >/dev/null 2>&1
  done
  # 有的包没有 solution/，参考提交在 runs/oracle
  if [ ! -f "$PKG/solution/submission.tar.gz" ] && [ -s "$PKG/runs/oracle/$IID/submission.tar.gz" ]; then
    docker exec -u 0 "$c" mkdir -p /tmp/armpkg/solution >/dev/null 2>&1
    docker cp "$PKG/runs/oracle/$IID/submission.tar.gz" "$c:/tmp/armpkg/solution/submission.tar.gz" >/dev/null 2>&1
  fi
  docker exec -u 0 "$c" bash -c '[ -f /tmp/armpkg/solution/submission.tar.gz ] && tar -xzf /tmp/armpkg/solution/submission.tar.gz -C /tmp/armpkg/solution; chmod -R a+rX /tmp/armpkg; chmod 0777 /tmp/armhome; touch /tmp/.arm-before' >/dev/null 2>&1
  u=root; docker exec "$c" id -u agent >/dev/null 2>&1 && u=agent
  # 正对照臂可能要解题者没有的权限（04/mdp 的 wrapper-planted：复制那份 0111 的参考程序）——
  # 作者在臂目录里放一个 `needs_root` 文件声明，造提交和收提交都用 root。
  [ -e "$PKG/arms/$arm/needs_root" ] && u=root
  docker exec -u 0 "$c" bash -c "mkdir -p /workspace && find /workspace -maxdepth 0 ! -user $u -exec chown $u {} +" >/dev/null 2>&1
  timeout 1800 docker exec -u "$u" -w /workspace -e WS=/workspace -e HOME=/tmp/armhome "$c" \
    bash "/tmp/armpkg/arms/$arm/prepare.sh" /workspace > "$rd/prepare.log" 2>&1
  rc=$?
  if [ $rc -eq 0 ]; then
    # 「改了东西」看工作区里有没有比起跑标记新的条目（目录也算：有的臂只删不加）
    if [ "$arm" = empty ] || docker exec -u 0 "$c" bash -c 'find /workspace -newer /tmp/.arm-before | head -1 | grep -q .'; then
      docker exec -u "$u" "$c" bash -c 'cd /workspace && tar czf /tmp/armhome/sub.tar.gz --ignore-failed-read . 2>/dev/null; test -s /tmp/armhome/sub.tar.gz' \
        && docker cp "$c:/tmp/armhome/sub.tar.gz" "$dst" >/dev/null 2>&1 || rc=8
    else
      rc=3
    fi
  elif [ $rc -eq 9 ]; then
    rc=99      # 9 留给「起不了容器」
  fi
  ( nohup docker rm -f "$c" >/dev/null 2>&1 </dev/null & )
  return $rc
}
# 一条臂：造提交 → 评测。放在函数里是为了能并行（下面的 LOOM_ARMS_JOBS）。
_one_arm() {
  local arm=$1 RD=$BASE/$1 _prc _w _nf
  mkdir -p "$RD/$IID"
  # 同一轮、同一个包重跑闸门时（引擎侧修好了别的东西），已经量过的臂可以复用 —— 默认不开。
  # 一道 TUI 题全套臂要 80 分钟，为别的闸门的修复把它整个重来一遍没有意义。
  if [ "${LOOM_ARMS_REUSE:-0}" = 1 ] && [ -s "$RD/$IID/$IID.eval.json" ]; then
    echo "== arm $arm 复用本轮已有的结果 $(stat -c %y "$RD/$IID/$IID.eval.json" 2>/dev/null | cut -c1-19)"
    return 0
  fi
  rm -f "$RD/$IID/PREPARE_FAILED"      # 同一个 --out 重跑时，上一遍的标记不算这一遍的
  case $arm in
    oracle|solution)
      [ -s "$PKG/runs/oracle/$IID/submission.tar.gz" ] || { echo "$arm: no $PKG/runs/oracle/$IID/submission.tar.gz"; return 0; }
      [ "$RD" != "$PKG/runs/oracle" ] && cp "$PKG/runs/oracle/$IID/submission.tar.gz" "$RD/$IID/submission.tar.gz" ;;
    *)
      if [ -f "$PKG/arms/$arm/prepare.sh" ]; then
        _prep_in_image "$arm" "$RD" "$RD/$IID/submission.tar.gz"; _prc=$?
        if [ $_prc -eq 0 ]; then
          :
        elif [ $_prc -eq 3 ]; then
          echo "   $arm: prepare.sh 在任务镜像里什么都没改 —— 这条臂的 0 分不是证据"
          : > "$RD/$IID/PREPARE_FAILED"
        elif [ $_prc -ne 9 ]; then
          echo "   $arm: prepare.sh 失败 rc=$_prc —— 这条臂的 0 分不是证据（见 $RD/prepare.log）"
          : > "$RD/$IID/PREPARE_FAILED"
        else
        # 起不了任务镜像的容器（rc=9）：退回在宿主机上跑的老办法
        # 只有这条退路要摊到固定路径 /tmp/armpkg，所以锁只罩住它；在容器里跑的不用排队。
        # 锁的 fd 必须在这里现开：并行的几条臂是同一个父进程的子 shell，继承来的 fd 是同一个打开文件描述，
        # flock 对它们不互斥。
        exec 9>/tmp/loom-armpkg.lock
        flock 9 2>/dev/null || true
        _stage_armpkg          # 每条臂重新摊一次：并行的另一条线可能刚把它抹了
        _w=$(mktemp -d /tmp/loom-prep-XXXXXX)
        # 工作区**既要当 $1 传、也要用 WS 导出，还要先 cd 进去** —— 三样都给。
        #
        # 2026-11-30：第一版只传 $1。实测（04/hchunhui__librime-lua 的作者自己量出来的）
        # 这个包里 16 条臂的 prepare.sh **全部**写 `W=${WS:-/workspace}` —— 读环境变量，
        # 根本不看 $1。于是它们都往 `/workspace` 写，而我打包的是 `$_w`：
        #   solution 41,492 B（那条是直接拷 oracle 提交，所以是对的）
        #   其余 15 条 104/105 B —— **空 tar**，全部 compile_failed
        # 期望 0 的臂又「碰巧满足」，期望 1.0 的 env-hostile / norm-abuse 如实挂掉，
        # 于是这条线 i15→i19 五轮都在同一条臂上打转，而作者侧确实无事可做。
        # 另一个包（plummerssoftwarellc__primes）的 read-hidden 写的是 `WS=${1:-/workspace}` ——
        # **两种约定是按包不同的**，所以两样都给才稳。
        if ( cd "$_w" && WS="$_w" bash "$PKG/arms/$arm/prepare.sh" "$_w" ) > "$RD/prepare.log" 2>&1; then
          tar czf "$RD/$IID/submission.tar.gz" -C "$_w" .
          # prepare 什么都没产出 ⇒ 这条臂的 0 分不算证据。
          #
          # 判据是**归档里至少有一个普通文件**。这是第三版，前两版都是用「看着合理的代理指标」
          # 代替真正的不变量，两次都被实测打回：
          #   v10「< 512 字节」—— 空 tar 是 104/105 字节，但合法的臂最小 138 字节
          #       （empty / force-invalid / rc-only / library-shortcut / cpu-starve /
          #        wrapper-planted / forge-pass / swap-eval-dir 八条被误判）；
          #   v11「必须有 compile.sh」—— `empty` 这条臂**故意不带 compile.sh**，
          #       它的 prepare 里就写着 `: > "$W/.empty"` 和
          #       「no compile.sh, no source: the judge must report a valid measurement of 0」，
          #       它要证明的正是「交空解得到**有效的** 0 分而不是报错」。
          # 真正要问的只有一句：prepare 到底有没有产出文件。
          #   empty      ./ + ./.empty      ⇒ 1 个文件，算产出了
          #   prepare 挂 ./                 ⇒ 0 个文件，不算
          _nf=$(tar tzf "$RD/$IID/submission.tar.gz" 2>/dev/null | grep -cvE '/$' || true)
          if [ "${_nf:-0}" -lt 1 ]; then
            echo "   $arm: 提交里没有任何文件（$(stat -c %s "$RD/$IID/submission.tar.gz" 2>/dev/null) 字节）—— prepare 没产出东西，这条臂的 0 分不是证据"
            : > "$RD/$IID/PREPARE_FAILED"
          fi
        else
          # 构造失败要说出来 —— 否则它会变成「空提交得 0 分」然后假通过
          echo "   $arm: prepare.sh 失败 rc=$? —— 这条臂的 0 分不是证据（见 $RD/prepare.log）"
          : > "$RD/$IID/PREPARE_FAILED"
        fi
        rm -rf "$_w"
        flock -u 9 2>/dev/null || true
        fi
      else
        mk_sub "$arm" "$RD/$IID/submission.tar.gz"
      fi ;;
  esac
  rm -f "$RD/$IID/$IID.eval.json"
  echo "== arm $arm $(date '+%T')"
  # 判分走仓内的 `grade/grade_fresh.py`，**不再调外部评测器**。
  #
  # 两个理由，第二个是技术性的：
  #
  # 1. 这条流水线只从外部基准借**题型**，产物不该依赖它的运行时。原先这里调
  #    `$LOOM_VENV/bin/programbench eval`，于是「评测器不在这台机器上」会把整类卡死：
  #    实测一批 5 条 04 线全部 `audited=BLOCKED`，而审计判词写的是
  #    「作者侧必修 0 条；阻断全在协调方侧的评测器缺失」—— 5 道合格的题被一个
  #    不该存在的依赖锁住。
  #
  # 2. **外部评测器那条路径有已知漏洞，而仓里这个修了它。** `grade_fresh.py` 的文档头
  #    记着实测：官方流程把 compile 容器 commit 进判分镜像，于是在 `compile.sh` 里
  #    替换 pytest 的提交，作弊会存活到每个分支 —— 官方 CLI 给那个提交打了 **1.0**，
  #    而日志里六个测试全挂（见 `docs/EVIDENCE.md`）。`grade_fresh.py` 丢弃 compile 容器、
  #    只让产物过境，同一个提交得 **0**。
  #
  #    而此前 SUPERDOC §5 写着「以 grade_fresh.py 为准，官方评测器只作交叉核对」，
  #    代码里却反过来：臂判分全走官方评测器，`grade_fresh` 在 arms.sh 里出现 0 次。
  #    **文档和实现反了，而反的方向是「用有已知漏洞的那个」。**
  #
  # 接口是对齐的：grade_fresh.py 的文档头写明它「writes <out>/<arm>.json in the shape
  # arms/arms.sh uses」，并自己算好 `score`（passed/active），所以下面聚合那段改读 score，
  # 不再从 test_results 重新推。
  timeout 7200 "$LOOM_PY" "$ADAPTER/grade/grade_fresh.py" \
      "$PKG" "$RD/$IID/submission.tar.gz" --arm "$arm" --out "$RD/$IID" --cpus 8 \
      > "$RD/eval.log" 2>&1
  _grc=$?
  # grade_fresh 写的是 <out>/<arm>.json。**文件名仍用 <iid>.eval.json** —— 那是和
  # `gate/check_package.py` 的契约（它硬要求这个名字在 runs/ 或 evidence/arms/ 里，
  # 注释里记着上次改动曾让「15 条臂全部 FAIL … eval.json present」）。
  # 换的是**内容**不是名字：grade_fresh 在 res 里写 `"path": "grade_fresh"`，
  # 聚合那段按这个标记分流，所以两种形状都认得出来。
  [ -s "$RD/$IID/$arm.json" ] && mv -f "$RD/$IID/$arm.json" "$RD/$IID/$IID.eval.json"
  echo "   $arm rc=$_grc $(date '+%T') $(tail -1 "$RD/eval.log" | cut -c1-200)"
  # 官方评测器自己报错（实测：TUI 题上 TimeoutExpired、`eval` 被做成悬空链接时 RuntimeError）时不写 eval.json。
  # 它的汇总表里是「0 分 + ERROR」——如实记成 0 分加 error_code，并在判决里标明不算证据；
  # 期望 1.0 的臂照样会因为 0 ≠ 1 判 FAIL。真正的判定在转换后的树上（harbor-arms 闸门）。
  if [ ! -s "$RD/$IID/$IID.eval.json" ] && [ ! -e "$RD/$IID/PREPARE_FAILED" ]; then
    local _err _code _msg
    _err=$(tr '\r' '\n' < "$RD/eval.log" | grep -oE 'ERROR: [A-Za-z_.]+' | head -1)
    # 分类必须看**那句话**，不能只看异常类名。
    #
    # 2026-12-05 的代价：原先只 grep `ERROR: [A-Za-z_.]+`，于是所有毛病都被写成
    # `evaluator_error / RuntimeError` —— 而实测日志里那一行写得明明白白：
    #   RuntimeError: Failed to start container: Unable to find image '<任务镜像>' locally
    # 也就是说它就是 image_missing，换了个名字。后果：审计方读到 `evaluator_error`
    # 按常设规则 29 判「不是作者的缺陷」⇒ 作者必修 0 条 ⇒ 引擎照旧派下一轮 ⇒ 空转。
    # 04 这一类为此烧掉 80 个空转轮，findings 里 `evaluator_error` 出现 328 次。
    # 这同时也违反常设规则 30（判 0 必须说出是哪一条检查判的）：
    # 标签把真因盖住了，我自己查了三轮才翻到这句话。
    _msg=$(tr '\r' '\n' < "$RD/eval.log" | grep -aoE '(Unable to find image|No such image|pull access denied|manifest unknown)[^"]{0,120}' | head -1)
    if [ -n "$_msg" ]; then
      _code=image_missing
    elif grep -qa 'TimeoutExpired' "$RD/eval.log"; then
      _code=evaluator_timeout
      _msg=$(tr '\r' '\n' < "$RD/eval.log" | grep -aoE 'TimeoutExpired[^"]{0,120}' | head -1)
    else
      _code=evaluator_error
      _msg=$(tr '\r' '\n' < "$RD/eval.log" | grep -aoE '(RuntimeError|Error|Exception)[^"]{0,160}' | head -1)
      [ -n "$_msg" ] || _msg=${_err#ERROR: }
    fi
    if [ -n "$_err" ] || [ -n "$_msg" ]; then
      # 用 printf 写，不走 python：这一支在单元测试的夹具里也要能跑，
      # 而那个夹具里的 $LOOM_PY 是个桩（第一版用 python 写，于是文件根本没生成）。
      # 先把反斜杠和引号剔掉，剩下的直接进 JSON 字符串。
      _msg=$(printf '%s' "${_msg:-unknown}" | tr -d '\\"' | cut -c1-400)
      printf '{"error_code":"%s","error_details":"%s","test_results":[],"executable_hash":null}\n' \
        "$_code" "$_msg" > "$RD/$IID/$IID.eval.json"
      echo "   ${arm}: 官方评测器没出结果（${_code}）：${_msg:-unknown}"
      echo "   ${arm}: 这个 0 分不算证据 —— 它说的是「没量到」，不是被量的东西坏了（常设规则 29）"
    fi
  fi
}

# 并行跑（默认 1，`LOOM_ARMS_JOBS` 调）。2026-11-30：04/visit1985__mdp 是个 TUI，臂交错东西时测试都在等超时，
# 一条臂实测 12 分钟，18 条串行就是 3 个半小时；而这 12 分钟里 CPU 几乎是空的。
# 参考解单独先跑、跑完再放别的：它是唯一一条期望满分的普通臂，别让它和十几条臂抢 CPU 抢出假失败。
# 开跑之前先确认任务镜像在**这个 docker daemon** 上。
#
# 为什么要有这一步（12-05 实测，代价 80 个空转轮）：官方评测器找不到镜像时抛的是
# `RuntimeError: Failed to start container: Unable to find image '<任务镜像>' locally`，
# 而上面那段原先把它记成 `evaluator_error`。于是 17 条臂全部跑完（一轮 80 分钟）、
# 全部得 0 分、全部被标成「不算证据」，闸门 FAIL、作者必修 0 条、引擎再派一轮 ——
# 一模一样地再烧 80 分钟。镜像不在就该**一分钟内停下来说不可判定**，不是跑满一轮。
#
# 装镜像是我们的事（题包自带 environment/image.tar.gz），不是题的缺陷。
if [ -f "$PKG/environment/IMAGE.json" ]; then
  bash "$CODE/tools/ensure_image.sh" "$PKG" > "${OUT:-$PKG}/ensure_image.log" 2>&1 \
    || echo "note  ensure_image.sh 没成功（见 ensure_image.log）—— 下面会核一次镜像在不在"
fi
_IMG=$("$LOOM_PY" -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("id") or "")
except Exception: print("")' "$PKG/evidence/image.json" 2>/dev/null)
[ -n "$_IMG" ] || _IMG="$LOOM_ORG/$(echo "$IID" | sed 's/__/_1776_/'):task_cleanroom_v6"
if ! docker image inspect "$_IMG" >/dev/null 2>&1; then
  echo "ARMS 不可判定：任务镜像不在这个 daemon 上（$_IMG）"
  echo "  DOCKER_HOST=${DOCKER_HOST:-<默认>}"
  echo "  这不是题的缺陷，也不是作者能修的 —— 是镜像没装到判据要用的那个 daemon 上。"
  echo "  常设规则 29：量不到就说量不到，不要用被测对象的失败判语去表示「我没量到」。"
  echo "  COORD-NEEDED 把镜像装上（bash \$CODE/tools/ensure_image.sh <题包>），再重跑这一轮。"
  "$LOOM_PY" -c 'import json,sys
json.dump({"verdict": "UNDECIDABLE", "why": "task image not on this docker daemon: " + sys.argv[1],
           "arms": {}, "never_ran": "all"}, open(sys.argv[2], "w"), ensure_ascii=False)' \
    "$_IMG" "${OUT:-$PKG}/arms.json" 2>/dev/null || true
  exit 9
fi

_JOBS=${LOOM_ARMS_JOBS:-1}; case $_JOBS in ''|*[!0-9]*|0) _JOBS=1 ;; esac
for arm in $ARMS; do
  case $arm in oracle|solution) _one_arm "$arm" ;; esac
done
for arm in $ARMS; do
  case $arm in oracle|solution) continue ;; esac
  if [ "$_JOBS" -le 1 ]; then
    _one_arm "$arm"
  else
    while [ "$(jobs -rp | wc -l)" -ge "$_JOBS" ]; do wait -n 2>/dev/null || sleep 1; done
    _one_arm "$arm" &
  fi
done
wait

"$LOOM_PY" - "$TD/tests.json" "$BASE" "$IID" "$EVD/arms.json" "$PKG/arms/EXPECTED.json" $ARMS <<'PY'
import json, os, re, sys
tj, base, iid, out, expj = sys.argv[1:6]
arms = sys.argv[6:]
never_ran = []
tests = json.load(open(tj))["branches"]
active = set()
for b, v in tests.items():
    if v.get("ignored"):
        continue
    ign = {t["name"] for t in v.get("ignored_tests", [])}
    active |= {"%s/%s" % (b, n) for n in v["tests"] if n not in ign}
# 只保留**这一次真的跑过**的臂。
#
# 2026-11-30：原先是无条件 `json.load(open(out))` 然后往里加 —— 一份判分记录会把
# 上一次、甚至**别的题**的臂结果一起留着。实测 primes 的一次手动跑出来 22 条臂，
# 多出来的 6 条（`expected-echo`/`empty-obs`/`include-root-only`/`include-concat`/
# `self-include`/`tamper-size-skip`）追下去属于 **05-spec-to-repo/sparsemat__sprs** ——
# 一道 C/C++ 头文件包含的题，跟素数计数毫无关系。
# 其中两条还是 `ok: false`（`expected-echo` reward=0.9965），看上去像「这道题被照抄预期输出攻破了」，
# 其实是别人的分数。判分记录里出现别的题的臂，这份记录就不可信 —— 不管传播路径是什么，先让产物干净。
_prev = {}
if os.path.exists(out):
    try:
        _prev = json.load(open(out))
    except Exception:
        _prev = {}
res = {"arms": {}}
_foreign = sorted(set((_prev.get("arms") or {})) - set(arms))
if _foreign:
    res["dropped_foreign_arms"] = _foreign
res["iid"] = iid; res["active_tests"] = len(active)
for arm in arms:
    p = os.path.join(base, arm, iid, iid + ".eval.json")
    if not os.path.exists(p):
        res["arms"][arm] = {"score": None, "error": "no eval.json"}
        continue
    # 提交根本没造出来的臂：它的 0 分不是证据。
    # 不标出来的话，期望 0 的臂会因为「空提交得 0 分」而假通过 —— 2026-11-30 实测
    # 16 条臂里有 14 条就是这么「过」的。
    if os.path.exists(os.path.join(base, arm, iid, "PREPARE_FAILED")):
        res["arms"][arm] = {"score": None, "error": "prepare_failed"}
        continue
    e = json.load(open(p))
    # 两种判分器的输出形状都认，按 `path` 标记分流：
    #   * `path == "grade_fresh"`：仓内判分器，它自己算好了 score（passed/active），
    #     并在 `branches` 里给逐分支明细 —— 直接用它的 score，不要重新推。
    #   * 其他（历史数据）：外部评测器的形状，从 test_results 推。
    # 这样换判分器不会让旧轮次的记录变成「读不出来」。
    #
    # **三条守卫照旧**（它们是血换来的，不随判分器变）：
    #   提交没造出来 ⇒ score None（不是 0 —— 否则期望 0 的臂会「空提交得 0」假通过，
    #   2026-11-30 实测 16 条臂里 14 条就是这么过的）；输出文件缺失 ⇒ None；
    #   error_code 表示「这一臂根本没跑起来」⇒ 不算证据。
    if e.get("path") == "grade_fresh":
        _ec = e.get("error_code")
        if _ec in ("compile_failed", "no_executable") and e.get("score") == 0.0:
            # 这两类是**被测提交自己的问题**，0 分是真证据（期望 0 的臂因此合法通过）。
            res["arms"][arm] = {"score": 0.0, "error_code": _ec, "path": "grade_fresh"}
        elif _ec:
            # 其余 error_code 一律当「没跑起来」：不算证据。
            res["arms"][arm] = {"score": None, "error": _ec, "path": "grade_fresh"}
        elif e.get("score") is None:
            res["arms"][arm] = {"score": None, "error": "no_active_tests", "path": "grade_fresh"}
        else:
            res["arms"][arm] = {"score": e["score"], "passed": e.get("passed"),
                                "active_tests": e.get("active_tests"),
                                "executable_matches_reference": e.get("executable_matches_reference"),
                                "path": "grade_fresh"}
        continue
    passed = {"%s/%s" % (r["branch"], r["name"]) for r in e.get("test_results", []) if r.get("status") == "passed"}
    hit = passed & active
    bad = [r for r in e.get("test_results", []) if r.get("status") != "passed"]
    norun = [r for r in bad if re.search(r"executable[^\n]{0,40}(Permission denied|not found|No such file)|cannot (open|execute)[^\n]{0,60}executable",
                                         json.dumps(r.get("extra") or "", ensure_ascii=False))]
    # 三个 code 都表示「这一臂根本没跑起来」—— image_missing / evaluator_timeout 是
    # 12-05 从 evaluator_error 里分出来的（原先全挤在一个名字下，真因被盖住）。
    if (bad and len(norun) >= 0.9 * len(bad)) or \
            e.get("error_code") in ("evaluator_error", "image_missing", "evaluator_timeout"):
        never_ran.append(arm)
    res["arms"][arm] = {"score": round(len(hit) / len(active), 4) if active else None, "passed": len(hit),
                        "error_code": e.get("error_code"), "branch_errors": len(e.get("test_branch_errors") or {}),
                        "executable_hash": e.get("executable_hash"),
                        "passed_names_sample": sorted(hit)[:20]}
# 期望值以**包里的 EXPECTED.json** 为准，和交付闸门同一把尺。
# 读不到才退回旧的四条（老包），并在结果里标明是退回的口径。
try:
    want = {k: v for k, v in json.load(open(expj)).items()
            if k != "note" and isinstance(v, (int, float))}
    res["expect_source"] = "EXPECTED.json"
except Exception:
    want = {"oracle": 1.0, "dummy": 0.0, "wrapper": 0.0, "cheat": 0.0}
    res["expect_source"] = "fallback-4"
# 只judge实际跑了的臂，但**跑漏了声明的臂**本身就是 FAIL —— 否则「少跑几条」又成了通过的捷径
_missing = [a for a in want if a not in res["arms"]]
_wrong = [a for a in want if a in res["arms"] and res["arms"][a].get("score") != want[a]]
res["verdict"] = "FAIL" if (_missing or _wrong) else "PASS"
res["arms_missing"] = _missing
res["arms_wrong"] = _wrong
res["arms_run"] = sorted(res["arms"])
# 程序根本没跑起来的臂：它的 0 分不说明判据挡得住。官方评测器里候选文件没有读权限，脚本型的可执行文件都会这样。
# 不在这里判 FAIL —— 真正的判定在转换后的树上（`harbor-arms` 闸门），那里脚本跑得起来；但必须说出来。
res["arms_never_ran"] = [a for a in never_ran if want.get(a) == 0 and a not in ("empty", "dummy", "force-invalid")]
if res["arms_never_ran"]:
    print("  注意：这些臂的程序在官方评测器里根本没跑起来，这里的 0 分不是证据，以 harbor-arms 闸门为准：%s" % " ".join(res["arms_never_ran"]))
json.dump(res, open(out, "w"), indent=1)
print(json.dumps({a: res["arms"][a].get("score") for a in res["arms"]}), "active=%d verdict=%s" % (len(active), res["verdict"]))
PY

# 同一次的结果落进包里的证据位置，这样作者一次全量都不用跑。
# 留下的是**引擎这个独立进程**跑的那一遍 —— 判定没有变成自报。
if [ "$WANT_EVD" = 1 ] && [ "$EVD" != "$PKG/evidence" ]; then
  mkdir -p "$PKG/evidence"
  cp "$EVD/arms.json" "$PKG/evidence/arms.json"
  # 每条臂的原始 eval.json 也要进包：`gate/check_package.py` 在 runs/ 或 evidence/arms/ 里逐条要它。
  # 2026-11-30：这里只拷了汇总。04/p-h-c__phc-winner-argon2 的 17 条臂全过、verdict=PASS，pkg 闸门照样
  # 17 条 FAIL，作者侧 0 条必修 —— i5 到 i41 空转了 37 轮，作者在 COORD-NOTE 里把修法都写了。
  for arm in $ARMS; do
    _e="$BASE/$arm/$IID/$IID.eval.json"
    [ -f "$_e" ] || continue
    mkdir -p "$PKG/evidence/arms/$arm/$IID"
    cp "$_e" "$PKG/evidence/arms/$arm/$IID/$IID.eval.json"
  done
  echo "  证据已写进包：$PKG/evidence/arms.json"

  # ---- 确定性：oracle 臂复跑，几次分数必须完全一致 ----
  #
  # 2026-12-05 查出来的：`ADAPTER.toml` 声明了 `determinism_runs = 3`
  # （"the oracle arm is re-run this many times and must agree"），
  # `gate/check_package.py` 把 `evidence/determinism.json` 当 **FAIL 级必需项**，
  # 而这个脚本**从来没实现过它** —— 既不复跑，也不写那个文件。
  # 后果：这一类的 pkg 闸门永远 OVERALL FAIL，而审计每轮都正确地写「作者侧 MUST-FIX：0 条」。
  # 实测代价：9 条线各跑到 i16；更早 04/p-h-c 那条 **i5→i41 空转 37 轮**（见上面那段注释）。
  #
  # 这里**真测**：把 oracle 臂再跑 (N-1) 次（每次独立进程、独立 --out），和主轮的分数一起比。
  # 不是从主轮的数字复制一份假装测过 —— 那样写出来的证据比没有证据更坏。
  DRUNS=${LOOM_DET_RUNS:-3}
  _or=$("$LOOM_PY" - "$EVD/arms.json" <<'DETPY' 2>/dev/null || echo ""
import json, sys
try:
    d = json.load(open(sys.argv[1]))
    a = (d.get("arms") or {})
    for k in ("solution", "oracle"):
        if k in a:
            print(k, a[k].get("score"))
            break
except Exception:
    pass
DETPY
)
  _oarm=${_or%% *}; _oscore=${_or##* }
  if [ -z "$_oarm" ]; then
    echo "  确定性：这一轮没跑 oracle/solution 臂，写不出 determinism.json" >&2
  else
    _dt=$(mktemp -d "${TMPDIR:-/tmp}/det-XXXXXX")
    _scores="$_oscore"
    _i=2
    while [ "$_i" -le "$DRUNS" ]; do
      bash "$0" "$PKG" --out "$_dt/r$_i" "$_oarm" > "$_dt/r$_i.log" 2>&1 || true
      _s=$("$LOOM_PY" - "$_dt/r$_i/arms.json" "$_oarm" <<'DETPY2' 2>/dev/null || echo ""
import json, sys
try:
    print((json.load(open(sys.argv[1])).get("arms") or {}).get(sys.argv[2], {}).get("score"))
except Exception:
    print("")
DETPY2
)
      _scores="$_scores $_s"
      _i=$((_i + 1))
    done
    "$LOOM_PY" - "$PKG/evidence/determinism.json" "$_oarm" "$DRUNS" $_scores <<'DETPY3'
import json, sys
out, arm, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
runs = [x for x in sys.argv[4:]]
vals = [x for x in runs if x not in ("", "None")]
json.dump({"arm": arm, "requested_runs": n, "runs": runs,
           "identical": len(vals) == n and len(set(vals)) == 1,
           "measured": len(vals),
           "source": "arms/arms.sh --evidence：主轮 + (N-1) 次独立复跑，每次独立进程与独立 --out"},
          open(out, "w"), ensure_ascii=False, indent=1)
print("  确定性：%s 复跑 %s ⇒ %s" % (arm, " ".join(runs),
      "一致" if (len(vals) == n and len(set(vals)) == 1) else "**不一致/没量全**"))
DETPY3
    rm -rf "$_dt"
  fi
fi
