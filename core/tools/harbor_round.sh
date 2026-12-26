#!/bin/bash
# harbor_round.sh <line_id>   审计判 READY 之后的一轮：作者在官方布局上跑一键三连，自己修到全绿。
#
# 为什么是**作者**而不是协调方（用户 2026-12-04 裁定）：
# 这三件事以前由协调方在冻结那一刻跑，作者看不见、挂了就整轮退回。
# 作者手上有会话上下文（他知道判据为什么那么写），让他自己跑、自己修，一轮里能迭代好几次，
# 比「协调方发现 → 写成必修 → 作者重开一轮」快一个数量级。
#
# 退出状态写进 STATE：`HDONE h<N> harbor=OK|FAIL`。只有 harbor/OK 在，才许交付。
set -u
. "$(dirname "$(readlink -f "$0")")/env.sh"
ID=$1; L=$P/lines/$ID
N=$(( $(cat "$L/HROUND" 2>/dev/null || echo 0) + 1 ))
PKG=$L/work/out/pkg
mkdir -p "$L/in"
IN=$L/in/h$N.txt

{
  cat <<TXT
# 第 $N 轮：按发布出去的样子过一遍（harbor 三连）

审计已经判你的题包 READY。现在做最后一段：**以官方布局、以求解者的身份、以发布出去的那个镜像**，
把这道题自己走一遍。三条命令，跑完看输出：

    bash \$CODE/tools/harbor.sh up      $PKG
    bash \$CODE/tools/harbor.sh rollout $PKG
    bash \$CODE/tools/harbor.sh verify  $PKG

或者一次跑完三步：\`bash \$CODE/tools/harbor.sh all $PKG\`

三步各问一个不同的问题：

* **up** —— 转成官方布局之后，判据还藏得住吗？求解者进去看到的是什么？
  （转换会改写路径和内部名字。有过一个包把判据放在 environment/data/data/ 下，改写后路径就变了。）
* **rollout** —— 真找一个解题者断网做一遍。**题到底可解吗、公平吗？**
  这一步抓的是闸门永远抓不到的东西：有一道题 29 条臂全按期望、参考解三次满分，
  交付之后第一次真解才发现契约从没规定某一行的缩进 —— 解题者按题面做，判零。
* **verify** —— 官方审查 + 从随包归档**重建镜像** + 在重建出来的那个镜像上重跑全部臂。
  本机 docker 里碰巧有的同名镜像不算数，发布出去的是归档里那一个。

## 规矩

1. **哪一步挂了就修哪一步，然后把那一步再跑一遍**，直到三步全绿。一轮里可以反复跑，不用等下一轮。
2. 修的是**题包**：题面、判据、臂、期望值、Dockerfile。不许改闸门、不许改引擎、不许改 harbor.sh
   来让自己过关 —— 那是把问题藏起来。
3. \`rollout\` 判了 \`suspect-unfair\`（解题者交了答案却拿 0）时，按规则 28/3b 逐条核：
   **那个判零条件在题面里有原句吗？** 没有就是题面的问题，补进题面；有原句就是解题者自己的问题，
   在报告里写清是哪一条、原句在题面第几段。
4. 三步全绿之后 harbor.sh 会写 \`harbor/OK\`，这一轮就结束了。**不要自己造这个文件** ——
   和判决一样，产出方不能自己签收。
5. 跑完在报告里写：三步各自的结论、你改了什么、为什么。

TXT
  if [ -f "$L/harbor/up.txt" ] || [ -f "$L/harbor/rollout.txt" ] || [ -f "$L/harbor/verify.txt" ]; then
    echo "## 上一轮三连留下的结论（别重复踩）"
    echo
    for f in up rollout verify; do
      [ -f "$L/harbor/$f.txt" ] || continue
      echo "### $f"
      echo '```'
      tail -25 "$L/harbor/$f.txt"
      echo '```'
      echo
    done
  fi
} > "$IN"

echo "RUNNING h$N author $(date '+%F %T') prompt=$IN" > "$L/STATE"
loom_event "$ID HARBOR-START h$N"
bash "$CODE/tools/run_agent.sh" "$L" author "$IN"
RC=$?
echo "$N" > "$L/HROUND"
if [ -f "$L/harbor/OK" ]; then
  echo "HDONE h$N harbor=OK $(date '+%F %T')" > "$L/STATE"
  loom_event "$ID HARBOR-OK h$N"
else
  # 作者没跑、跑挂了、或者修不动 —— 都是 FAIL。守护会按上限再派一轮或要裁定。
  W=$(for f in verify rollout up; do
        [ -f "$L/harbor/$f.txt" ] && grep -ahm1 "^HARBOR $f FAIL" "$L/harbor/$f.txt" && break
      done | head -c 120)
  echo "HDONE h$N harbor=FAIL rc=$RC $(date '+%F %T')" > "$L/STATE"
  loom_event "$ID HARBOR-FAIL h$N rc=$RC ${W:-没有三连产物，作者多半没跑}"
fi
