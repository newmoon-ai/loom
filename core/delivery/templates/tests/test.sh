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
#   3. **判据隔离**（协调方裁决 2026-11-26，十类一致，A 类；全文见 docs/FORMAT.md「判据隔离」）：
#      /tests 整个 root 专属（候选读不到隐藏数据）；执行候选代码的那一步降权到 nobody；**结论由 root 判定**；
#      写分前清掉 nobody 的全部进程。按候选的形态二选一：
#      (a) 候选是**独立进程**（CLI、二进制、脚本、构建命令）：DROP=0，pytest 以 root 跑，测试里调候选一律
#          `/tests/lib/as_nobody <命令>`。结论在 root 进程里，候选碰不到。
#      (b) 候选必须在测试进程里 **import**（库）：DROP=1，pytest 以 nobody 跑在 /tests/tests 的副本上 —— 这个进程
#          就是候选，它写的任何报告都是自报，**不算数**。测试只把**观测值**写进 $OBSERVED（一行一个 JSON）；
#          root 再跑 /tests/hidden/compare.py 拿它和 root-only 的期望值比对、写 ctrf.json。没有 compare.py 就判没量到。
#          观测值必须是**实际算出来的东西**（返回值、序列化字节、错误文案原文），不是 "ok"/"pass" 这种判定 ——
#          否则候选照样自报。{"id": "<叶 id>", "v": <值>} 一行一条。compare.py 的硬要求：每个期望叶**恰好一条**
#          观测（重复判失败、缺失判失败）、期望表外的 id 丢弃、逐值严格比对、期望文件 0600 root-only。
#          为什么够：候选还能伪造观测值，但要得分就得伪造成正确答案 —— 那等于把题做出来了；而伪造一行
#          "--- PASS" 什么都不用知道。
#      ⚠️ 2026-11-27 裁决（A 类）：**任何判定只要产自链入候选代码的进程，都不算结论** —— 框架打印的
#          --- PASS / ok 行、这种进程写出的 ctrf.json / junit.xml / 退出码，全部只能当日志。
#          实测（05/google__nftables 审计）：候选在非测试文件的 init() 里代理 os.Stdout，把框架自己打印的
#          "=== RUN TestX_<随机后缀>" 补一条同名 "--- PASS"，在真分 0.799 的基座上拿到 0.966 ——
#          不需要知道后缀、不读隐藏文件、不含任何禁用构造（Go 的 testing 在 init() 之后才保存 os.Stdout）。
#          「随机测试名后缀」这条最低方案因此作废。
#      原来的写法（nobody 跑整段 pytest、/tests world-readable、报告目录 0777）被实测伪造过满分，别再用。
#   4. **判分前锁工作区**：chown root、去写权限、把缓存目录指到一次性位置，否则候选代码在判分期还能改东西。
set -u
R=/logs/verifier          # 只放最终三件：reward.txt / 明细 / verifier.log
O=${OUTDIR:-/run/out}     # 中间产物落这里：容器内 root-only，候选代码读不到也写不进
mkdir -p "$R" "$O"
chmod 0700 "$O" 2>/dev/null || true
# 分数通道在候选代码跑起来之前就锁掉（官方 Harbor 的评审自动化会查这条，我们自己也该查）：
# 0700 只改权限、**不改归属** —— chown /logs/verifier 会把 Harbor 自己锁在外面、分数收不上去。
# 锁了之后候选写不进这个目录，root 最后再写 reward.txt。
#
# **这里必须写字面路径，不许写 "$R"。** 官方的审查自动化是正则找
# `chmod 0700 /logs/verifier`，它**不解析变量**（而且会把 echo/printf 出来的那种剔掉）。
# 2026-11-28 实测：这个模板原先写的是 `chmod 0700 "$R"`，于是一个已经交付、我们自己四臂全过的包
# （08/tony9402__baekjoon）在交付前闸门的官方审查那一步被判 `score-channel FAIL
# no chmod 0700 /logs/verifier before submitted code runs` —— 保护其实在，只是官方那条正则看不见。
# 这是模板级的，所以十类每个包都会栽在同一条上。
# 绝对路径 + 字面路径：常设规则 25 要求判据里每个外部命令写绝对路径，
# 官方那条正则要求 chmod 0700 后面紧跟字面 /logs/verifier。这个写法同时满足两条。
/usr/bin/chmod 0700 /logs/verifier 2>/dev/null || true
# 判据与隐藏数据 root 专属（隔离第 2 条）。候选需要读的公开文件由下面按模式单独拷出去。
chown -R root:root /tests 2>/dev/null || true
chmod -R go-rwx /tests 2>/dev/null || true
JUDGE=${JUDGE:-ratio}        # binary | ratio ——与 task.toml 的 [loom].judge 一致
DROP=${DROP:-0}              # 1 = 判据会执行候选代码
WS=${WS:-/workspace}

# 后锁（坑 4）
chown -R root:root "$WS" 2>/dev/null || true
chmod -R go-w "$WS" 2>/dev/null || true
chmod -R a+rX "$WS" 2>/dev/null || true   # 工作区是候选自己的提交，降权后的候选要读得到它
export HOME=/tmp/verifier-home PYTEST_ADDOPTS="-p no:cacheprovider" TMPDIR=/tmp/verifier-tmp
mkdir -p "$HOME" "$TMPDIR"
# 不让求解者的工作区进 sys.path：`python3 -m` 会把 cwd 放进 sys.path[0]，
# 于是提交里的 sitecustomize.py / 同名顶层模块能在任何 conftest 之前执行。
# PYTHONSAFEPATH 不把 cwd 加进去；NOUSERSITE 不读用户 site；再把继承来的 PYTHONPATH 清掉。
export PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH PYTHONSTARTUP PYTHONHOME

# 明细报告：有 ctrf 插件就用 ctrf（Harbor 生态的通用格式，官方 55/66 在用），没有就退回 pytest 自带的
# junitxml。合成和判分的机器是断网的，硬依赖一个插件会让整包判不出分 —— 我们为类似的事看过一次「全臂 0 分」。
if python3 -c "import pytest_json_ctrf" 2>/dev/null; then
  REPORT=(--ctrf "$O/ctrf.json")
else
  REPORT=(--junitxml "$O/junit.xml")
fi

# 判据执行候选代码时，逐 case 的中间文件名本身就会泄漏 case 身份，所以报告先写在 root-only 的 $O 里，
# 最后才拷进 /logs。另外评分前要清掉候选可能预埋的 reward（/logs 对它可写）。
invalid() {  # invalid <reason> <detail>：判据自己坏了 / 隔离前提不成立 —— 不写 reward，记无效
  echo "$2" >> "$O/verifier.log"
  printf '{"invalid_reason":"%s","detail":"%s"}\n' "$1" "$2" > "$R/invalid.json"
  rm -f "$R/reward.txt"; cp -f "$O/verifier.log" "$R/verifier.log" 2>/dev/null; exit 70
}
run_pytest() {
  if [ "$DROP" = 1 ]; then
    # 模式 (b)：pytest 以 nobody 跑在公开测试的副本上，只写观测值；它自己的报告不算数。
    [ -f /tests/hidden/compare.py ] || invalid verifier_crash "DROP=1 needs /tests/hidden/compare.py (self-reported pytest results are not accepted)"
    PUB=$(mktemp -d /tmp/judge-pub.XXXXXX); cp -a /tests/tests "$PUB/tests"; chmod -R a+rX "$PUB"
    NOB=$(mktemp -d /tmp/judge-obs.XXXXXX); chown nobody:nogroup "$NOB"; chmod 0700 "$NOB"
    setpriv --reuid=nobody --regid=nogroup --clear-groups \
      env HOME="$NOB" TMPDIR="$NOB" OBSERVED="$NOB/observed.jsonl" \
      python3 -m pytest -p no:cacheprovider "$PUB/tests" -rA
    RCP=$?
    pkill -9 -u nobody 2>/dev/null; sleep 0.3
    cp "$NOB/observed.jsonl" "$O/observed.jsonl" 2>/dev/null || : > "$O/observed.jsonl"
    rm -f "$O/ctrf.json" "$O/junit.xml"
    python3 /tests/hidden/compare.py "$O/observed.jsonl" "$O/ctrf.json" || return 3
    return $(( RCP > 1 ? RCP : 0 ))
  else
    # 模式 (a)：pytest 以 root 跑；测试里调候选用 /tests/lib/as_nobody。
    python3 -m pytest ${REPORT[@]+"${REPORT[@]}"} /tests/tests -rA
  fi
}

cd /tests          # 不在求解者的工作区里跑解释器（见上面 sys.path 那段）
run_pytest > "$O/verifier.log" 2>&1
RC=$?
# 写分前清场（隔离第 4 条）：候选留下的任何 nobody 进程都杀掉，并确认一个不剩 —— 否则它能在我们写完之后改分。
pkill -9 -u nobody 2>/dev/null; sleep 0.3
if pgrep -u nobody >/dev/null 2>&1; then invalid verifier_crash "nobody processes survive the cleanup"; fi
# 候选代码可能在 /logs 里预埋了一个满分 reward。评分前先清掉，最后一步才写。
rm -f "$R/reward.txt"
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
python3 - "$O" "$JUDGE" /tests/frozen.json > "$R/reward.txt" <<'PY'
import json, os, sys
import xml.etree.ElementTree as ET
R, judge, frozen = sys.argv[1], sys.argv[2], sys.argv[3]   # R 这里是 root-only 的中间目录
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
