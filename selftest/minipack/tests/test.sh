#!/bin/bash
# 判据入口：10 类共用这一份外壳。各类的差别只在它调用的检查脚本里，不在这里。
#
# 契约：写 /logs/verifier/reward.txt（一个 0–1 的数）、ctrf.json（明细）、verifier.log（原始输出）。
#       exit 0 = 这次测量有效（分数可以是 0）；非 0 = 没量到，上游判无效重跑，**不许当 0 分记账**。
#       三条产线各自踩过这个：PB 的 results_read_failed 看起来就是「全员 0 分」，DeepSWE 把 missing reward
#       明确记成 unknown 而不是冒充 0。
#
# 四个坑，别自己发明隔离（有一次四条线的参考解全挂，就是因为作者自己发明了下面这些）：
#   1. **不要断言 /logs/verifier 的归属**。它是宿主目录 bind-mount 进来的，属于跑批的非 root 账号。
#   2. **不要设 umask**。umask 077 会让 reward.txt 在宿主上读不出来，分数就「消失」了。
#   3. 只有判据会**执行候选代码**时才降权（DROP=1）；降权时 /app、/workspace、/tests 必须 world-readable，
#      否则降权后读不到要测的东西。reward 目录保持只有 root 能写。官方 66 道里只有 4 道需要降权。
#   4. **判分前锁工作区**：chown root、去写权限、把缓存目录指到一次性位置，否则候选代码在判分期还能改东西。
set -u
R=/logs/verifier
mkdir -p "$R"
JUDGE=${JUDGE:-ratio}        # binary | ratio ——与 task.toml 的 [loom].judge 一致
DROP=${DROP:-0}              # 1 = 判据会执行候选代码
WS=${WS:-/workspace}

# 后锁（坑 4）
chown -R root:root "$WS" 2>/dev/null || true
chmod -R go-w "$WS" 2>/dev/null || true
export HOME=/tmp/verifier-home PYTEST_ADDOPTS="-p no:cacheprovider" TMPDIR=/tmp/verifier-tmp
mkdir -p "$HOME" "$TMPDIR"

# 明细报告：有 ctrf 插件就用 ctrf（Harbor 生态的通用格式，官方 55/66 在用），没有就退回 pytest 自带的
# junitxml。合成和判分的机器是断网的，硬依赖一个插件会让整包判不出分 —— 我们为类似的事看过一次「全臂 0 分」。
if python3 -c "import pytest_json_ctrf" 2>/dev/null; then
  REPORT=(--ctrf "$R/ctrf.json")
else
  REPORT=(--junitxml "$R/junit.xml")
fi

run_pytest() {
  if [ "$DROP" = 1 ]; then
    chmod -R a+rX "$WS" /tests 2>/dev/null || true
    setpriv --reuid=nobody --regid=nogroup --clear-groups \
      python3 -m pytest ${REPORT[@]+"${REPORT[@]}"} /tests/tests -rA
  else
    python3 -m pytest ${REPORT[@]+"${REPORT[@]}"} /tests/tests -rA
  fi
}

run_pytest > "$R/verifier.log" 2>&1
RC=$?
# pytest: 0 全过、1 有失败 —— 这两种都算「量到了」。2 用法错、3 内部错、4 参数错、5 一条用例都没收集到
# 都是判据本身坏了。
#
# 注意（联网查官方文档才发现的，和直觉相反）：**Harbor 不看 test.sh 的退出码**，它只看 reward 文件；
# 文件缺失或非有限值一律按 0 分计，只是会标一个原因（harbor:missing_reward / harbor:invalid_reward）。
# 所以「判不出来」不能靠退出码表达。做法是：
#   判据自己坏了就**不要写 reward 文件**，另写 invalid.json 说明原因，并且退非 0（给我们自己的跑臂器用）。
#   上游（跑臂器、rollout 运行器、聚合）必须读这个原因标记，把这一行记为无效、重跑，**不许当 0 分平均进去**。
case $RC in
  0|1) : ;;
  *)
    echo "verifier failed to run (pytest rc=$RC)" >> "$R/verifier.log"
    printf '{"invalid_reason":"verifier_crash","detail":"pytest rc=%s"}\n' "$RC" > "$R/invalid.json"
    rm -f "$R/reward.txt"
    exit "$RC" ;;
esac

# 分母用冻结表，不用「这次收集到多少」：被跳过、不稳定、空工作区也能过的用例在交付前就剔掉并留了证据，
# 评测期不许重新议价（NL2Repo 的冻结分母，剔除比例 >5% 就不许交付）。
python3 - "$R" "$JUDGE" /tests/frozen.json > "$R/reward.txt" <<'PY'
import json, os, sys
import xml.etree.ElementTree as ET
R, judge, frozen = sys.argv[1], sys.argv[2], sys.argv[3]
if os.path.exists(os.path.join(R, "ctrf.json")):
    s = json.load(open(os.path.join(R, "ctrf.json")))["results"]["summary"]
    passed, ran = s.get("passed", 0), s.get("tests", 0) - s.get("skipped", 0)
else:
    t = ET.parse(os.path.join(R, "junit.xml")).getroot()
    ts = t if t.tag == "testsuite" else t.find("testsuite")
    g = lambda k: int(ts.get(k) or 0)
    ran = g("tests") - g("skipped")
    passed = ran - g("failures") - g("errors")
# 分母用冻结表（交付前定好的计分集合），没有冻结表才退回「这次实际跑了多少」
total = json.load(open(frozen))["n"] if os.path.exists(frozen) else max(1, ran)
print("1" if judge == "binary" and passed >= total else
      "0" if judge == "binary" else "%.6f" % (passed / max(1, total)))
PY
if [ ! -s "$R/reward.txt" ]; then
  echo "no reward written" >> "$R/verifier.log"
  printf '{"invalid_reason":"verifier_crash","detail":"reward not written"}\n' > "$R/invalid.json"
  exit 70
fi
exit 0
