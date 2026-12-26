#!/bin/bash
# deliver.sh <line_id> [batch]
# Freeze a line's READY package into $P/delivery/<batch>/<iid>/ with SHA256SUMS, the gate results it passed, and
# ACCEPTANCE.md: the exact commands someone else runs to check it, plus what we know is NOT done.
# Reads only; the line keeps working in its own directory.
set -u
# env.sh 在**引擎**里（core/tools/），不在本脚本的目录里。
# 2026-11-28（04/primes i4 审计发现）：原先写的是同目录的 env.sh，那个文件不存在 ——
# `.` 失败后脚本没有 set -e，于是继续用**调用方继承来的环境**跑，并且照样打 PASS。
# 报错只出现在闸门输出的第一行（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
# 直接跑这个脚本（不经 run_gates.sh）时，它会在没有 $P/$CODE/$ADAPTER 的情况下运行。
. "${LOOM_CORE:-$(dirname "$(readlink -f "$0")")/../../../core}/tools/env.sh"
ID=$1; BATCH=${2:-$(date +%Y%m%d)}
L=$P/lines/$ID; K=$L/work/out/pkg
[ -d "$K/tasks" ] || { echo "no package at $K"; exit 2; }
IID=$(ls "$K/tasks" | head -1)
N=$(cat "$L/IROUND" 2>/dev/null || echo 0)
READY=$(ls "$L"/review/i*-READY "$L"/review/i*-READY-delivered 2>/dev/null | tail -1)
[ -n "$READY" ] || echo "WARNING: this line has no READY marker" >&2
D=$P/delivery/$BATCH/$IID
rm -rf "$D"; mkdir -p "$D/gates"
cp -a "$K/." "$D/"
cp "$L/gates/i$N-pkg.txt" "$D/gates/" 2>/dev/null
cp "$L/gates/i$N-arms.json" "$D/gates/" 2>/dev/null
cp "$L/review/i$N-findings.md" "$D/gates/audit-i$N-findings.md" 2>/dev/null
IMG=$LOOM_ORG/$(echo "$IID" | sed 's/__/_1776_/'):task_cleanroom_v6
IMGID=$(docker image inspect "$IMG" --format '{{.Id}}' 2>/dev/null)
(cd "$D" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
"$LOOM_PY" - "$D" "$IID" "$IMG" "$IMGID" "$ID" "$N" > "$D/ACCEPTANCE.md" <<'PY'
import json, os, sys, yaml
d, iid, img, imgid, lid, rnd = sys.argv[1:7]
ty = yaml.safe_load(open(os.path.join(d, "tasks", iid, "task.yaml")))
tj = json.load(open(os.path.join(d, "tasks", iid, "tests.json")))["branches"]
act = {b: len(v["tests"]) - len(v.get("ignored_tests") or []) for b, v in tj.items()}
arms = {}
try:
    arms = {k: v.get("score") for k, v in json.load(open(os.path.join(d, "gates", "i%s-arms.json" % rnd)))["arms"].items()}
except Exception:
    pass
leak = {}
try:
    leak = json.load(open(os.path.join(d, "evidence", "leakscan.json")))
except Exception:
    pass
tar = "images/%s.image.tar.gz" % iid
print("""# 验收说明 · `%(iid)s`

产线 `%(lid)s`,实现阶段第 %(rnd)s 轮由审计判 READY。本目录是冻结副本,`SHA256SUMS` 覆盖每个文件。

| 项 | 值 |
|---|---|
| 上游 | `%(repo)s` @ `%(commit)s` |
| 语言 / 难度标注 | %(lang)s / %(diff)s(**设计判断,未经 rollout 实测**) |
| 分支与有效用例 | %(nb)d 个分支,共 **%(act)d** 条(按分支:%(per)s) |
| 镜像 | `%(img)s`,id `%(imgid)s`,单层 |
| 镜像包 | `%(tar)s`(`docker load -i` 即用) |
| 参考程序 sha256 | `%(ref)s`(= task.yaml 的 eval_clean_hashes) |
| 四臂(官方评测器) | %(arms)s |
| 泄漏扫描 | %(leak)s |

## 自己验一遍(都在 合成机 上,`. $LOOM_CORE/tools/env.sh` 之后)

```bash
D=%(d)s
# 1. 文件完整性
cd $D && sha256sum -c SHA256SUMS | grep -v OK; echo "校验完成"

# 2. 载入镜像,看解题者能看到什么(应只有文档 + 只能执行的 executable)
docker load -i $D/%(tar)s
docker run --rm --network none --user agent --entrypoint bash %(img)s -lc '
  ls -la /workspace; stat -c "%%U:%%G %%a" /workspace/executable
  cat /workspace/executable >/dev/null 2>&1 && echo "能读参考程序=严重问题" || echo "读不到参考程序=对"
  sudo -n id >/dev/null 2>&1 && echo "能提权=严重问题" || echo "不能提权=对"
  touch /workspace/w && rm /workspace/w && echo "可写=对"'

# 3. 跑一遍官方评测器的四臂(参考答案应 1.0,其余三臂 0)
bash $ADAPTER/arms/arms.sh $D --out /tmp/accept-$$ ; cat /tmp/accept-$$/arms.json

# 4. 用我们自己的判分器再跑参考答案(应同样 1.0;它弃掉编译容器,见 docs/EVIDENCE.md §3)
python3 $ADAPTER/grade/grade_fresh.py $D $D/runs/oracle/%(iid)s/submission.tar.gz --arm accept --out /tmp/accept-$$

# 5. 格式与镜像闸门
python3 $ADAPTER/gate/check_package.py $D --image
```

## 已知没做的事(别当成做完了)

- **难度没有实测**:`difficulty` 是设计判断。没有任何模型实打实做过这道题,也就没有通过率。
- **规模偏小**:%(act)d 条排在官方 201 题的 p10 附近(官方真实最小 223、中位 755),官方只有 17 题比它少。
- **`errors` 分支的分数集中**:该分支的用例对应的不同 stderr 文案远少于用例数,把那些文案写对就能过这一批。
  其余分支的期望输出几乎条条不同(见 `README.md` 的区分度说明)。
- 判分口径:我们自己算分一律用 `grade_fresh`;官方 CLI 的数字只作格式同分布的交叉核对(D17)。
""" % dict(iid=iid, lid=lid, rnd=rnd, repo=ty.get("repository"), commit=ty.get("commit"), lang=ty.get("language"),
           diff=ty.get("difficulty"), nb=len(act), act=sum(act.values()),
           per=", ".join("%s=%d" % kv for kv in sorted(act.items())), img=img, imgid=(imgid or "?")[:19],
           tar=tar, ref=(ty.get("eval_clean_hashes") or ["?"])[0],
           arms=json.dumps(arms, ensure_ascii=False) if arms else "(缺)",
           leak=("%s,源码命中 %s,同功能命中 %s" % (leak.get("verdict"), leak.get("n_source_hash_hits"),
                 len(leak.get("same_function_hits") or []))) if leak else "(缺)", d=d))
PY
echo "delivered -> $D"
du -sh "$D"; sed -n '1,12p' "$D/ACCEPTANCE.md"
