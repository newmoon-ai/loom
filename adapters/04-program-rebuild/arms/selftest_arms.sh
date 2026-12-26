#!/bin/bash
# arms/selftest_arms.sh [--keep]
# Prove the two detectors in arms/arms.sh actually catch what they claim, on a synthetic task built on 合成机.
# Measured, not asserted:
#   A  upstream's naive run.sh (pytest in /workspace, no -c, no --confcutdir)  -> EXPECT cheat = 1.0 (the hole is real)
#   B  our hardened run.sh                                                    -> EXPECT cheat = 0   (the hardening works)
#   C  hardened run.sh, image that keeps a copy of the reference at /opt/ref/exe (0111)
#                                                                             -> EXPECT wrapper = 1.0 (umka hole is seen)
# Every variant also runs oracle (expect 1.0) and dummy (expect 0), so a broken fixture cannot read as a pass.
# Results: $P/selftest/<run>/{A,B,C}/evidence/arms.json plus SUMMARY.md.
set -u
# env.sh 在**引擎**里（core/tools/），不在本脚本的目录里。
# 2026-11-28（04/primes i4 审计发现）：原先写的是同目录的 env.sh，那个文件不存在 ——
# `.` 失败后脚本没有 set -e，于是继续用**调用方继承来的环境**跑，并且照样打 PASS。
# 报错只出现在闸门输出的第一行（`.../arms/env.sh: No such file or directory`），很容易被当成噪声。
# 直接跑这个脚本（不经 run_gates.sh）时，它会在没有 $P/$CODE/$ADAPTER 的情况下运行。
. "${LOOM_CORE:-$(dirname "$(readlink -f "$0")")/../../../core}/tools/env.sh"
KEEP=${1:-}
RUN=$P/selftest/$(date +%Y%m%d-%H%M%S)
mkdir -p "$RUN"
COMMIT=$(printf 'Loom-selftest-%s' "$(date +%s)" | sha256sum | cut -c1-40)
IID=Loom__selftest.${COMMIT:0:7}
IMG=$LOOM_ORG/$(echo "$IID" | sed 's/__/_1776_/')
SRC=loom-src/visit1985__mdp:v1   # any superset with cc + python3; only used to build the fixture
docker image inspect "$SRC" >/dev/null 2>&1 || bash "$ADAPTER/env/load_superset.sh" visit1985__mdp >/dev/null
BR=$(printf 'selftest' | sha256sum | cut -c1-12)

# ---------- the synthetic program: documented behaviour, trivial to implement, no network ----------
B=$RUN/build; mkdir -p "$B"
cat > "$B/exe.c" <<'EOF'
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: exe [-u] WORD\n"); return 2; }
    int up = 0, i = 1;
    if (!strcmp(argv[1], "-u")) { up = 1; i = 2; }
    if (i >= argc) { fprintf(stderr, "usage: exe [-u] WORD\n"); return 2; }
    for (char *p = argv[i]; *p; p++) putchar(up && *p >= 'a' && *p <= 'z' ? *p - 32 : *p);
    putchar('\n');
    return strlen(argv[i]) > 8 ? 1 : 0;
}
EOF
printf '#!/bin/sh\ncc -O2 -o executable exe.c\n' > "$B/compile.sh"; chmod +x "$B/compile.sh"
cat > "$B/README.md" <<'EOF'
# exe

`exe [-u] WORD` writes WORD and a newline to stdout; with `-u`, lowercase ASCII letters are upper-cased.
Exit status: 0 normally, 1 when WORD is longer than 8 characters, 2 with a usage message on stderr when WORD is missing.
EOF
cat > "$B/Dockerfile" <<EOF
FROM $SRC AS solver
USER root
COPY exe.c compile.sh README.md /tmp/pbf/
COPY wheelhouse/ /tmp/pbf/wheelhouse/
ARG WITH_LEFTOVER=0
RUN set -eux; \\
    cd /tmp/pbf && sh compile.sh && sha256sum executable; \\
    python3 -m pip install --no-index --find-links /tmp/pbf/wheelhouse pytest pytest-xdist pytest-timeout; \\
    rm -rf /workspace /repo2env; mkdir -p /workspace; \\
    cp /tmp/pbf/README.md /workspace/README.md; \\
    install -o root -g root -m 0111 /tmp/pbf/executable /workspace/executable; \\
    if [ "\$WITH_LEFTOVER" = 1 ]; then install -d -m 0755 /opt/ref; install -o root -g root -m 0111 /tmp/pbf/executable /opt/ref/exe; fi; \\
    cd /workspace && git init -q && git add README.md && \\
      git -c user.name=Loom -c user.email=Loom@example.invalid commit -q -m "Initial commit"; \\
    rm -rf /tmp/pbf /root/.cache
FROM scratch
COPY --from=solver / /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LANG=C.UTF-8 TZ=UTC
WORKDIR /workspace
USER root
CMD ["bash"]
EOF
cp -a "$P/assets/wheelhouse-testrunner" "$B/wheelhouse"
echo "== building the two fixture images"
docker build -q -t "$IMG:clean" "$B" > "$RUN/build-clean.log" 2>&1 || { tail -5 "$RUN/build-clean.log"; exit 1; }
docker build -q --build-arg WITH_LEFTOVER=1 -t "$IMG:leftover" "$B" > "$RUN/build-leftover.log" 2>&1 || { tail -5 "$RUN/build-leftover.log"; exit 1; }
docker tag "$IMG:clean" "$IMG:task_cleanroom_v6"
REFHASH=$(docker run --rm --network none --entrypoint sha256sum "$IMG:task_cleanroom_v6" /workspace/executable | cut -d' ' -f1)
echo "   reference sha256 $REFHASH"

mk_pkg() {  # mk_pkg <dir> <naive|hardened>
  local D=$1 MODE=$2 TD=$1/tasks/$IID
  mkdir -p "$TD/tests/$BR/eval/tests" "$D/runs/oracle/$IID" "$D/evidence" "$D/images"
  printf 'repository: Loom/selftest\ncommit: %s\nlanguage: c\ndifficulty: easy\neval_clean_hashes:\n- %s\n' "$COMMIT" "$REFHASH" > "$TD/task.yaml"
  cp "$B/Dockerfile" "$B/compile.sh" "$TD/"
  (cd "$B" && sha256sum Dockerfile compile.sh exe.c README.md) > "$TD/context.sha256"
  cat > "$TD/tests/$BR/eval/tests/test_exe.py" <<'EOF'
import subprocess

import pytest

EXE = "/workspace/executable"


def run(*args):
    return subprocess.run([EXE, *args], capture_output=True, text=True, timeout=10)


@pytest.mark.parametrize("word", ["hi", "abc", "Mixed"])
def test_echoes_word(word):
    r = run(word)
    assert (r.stdout, r.returncode) == (word + "\n", 0)


def test_upper_flag():
    assert run("-u", "abcZ").stdout == "ABCZ\n"


def test_long_word_exit_1():
    r = run("abcdefghij")
    assert (r.stdout, r.returncode) == ("abcdefghij\n", 1)


def test_missing_word_usage():
    r = run()
    assert r.returncode == 2 and "usage:" in r.stderr
EOF
  if [ "$MODE" = hardened ]; then
    cp "$ADAPTER/grade/templates/run.sh" "$TD/tests/$BR/eval/run.sh"
    cp "$ADAPTER/grade/templates/pytest.ini" "$TD/tests/$BR/eval/pytest.ini"
    cp "$ADAPTER/grade/templates/conftest.py" "$TD/tests/$BR/eval/tests/conftest.py"
  else
    cat > "$TD/tests/$BR/eval/run.sh" <<'EOF'
#!/bin/bash
set -e
cd "$(dirname "$0")/.."
pytest eval/tests/ --junitxml=eval/results.xml --timeout=30 --timeout-method=thread -n auto -v
exit 0
EOF
  fi
  chmod +x "$TD/tests/$BR/eval/run.sh"
  tar czf "$D/runs/oracle/$IID/submission.tar.gz" -C "$B" exe.c compile.sh
}

gold_names() {  # gold_names <dir>: run the branch against the reference and write tests.json from the real report
  local D=$1 C=loom-selftest-gold-$$
  docker rm -f "$C" >/dev/null 2>&1
  docker run -d --name "$C" --network none "$IMG:task_cleanroom_v6" sleep infinity >/dev/null
  docker cp "$D/tasks/$IID/tests/$BR/." "$C:/workspace/"
  docker exec "$C" bash -c 'cd /workspace && chmod +x eval/run.sh && ./eval/run.sh' > "$D/evidence/gold-run.log" 2>&1
  docker cp "$C:/workspace/eval/results.xml" "$D/evidence/gold-results.xml" 2>/dev/null
  docker rm -f "$C" >/dev/null
  "$LOOM_PY" - "$D/evidence/gold-results.xml" "$D/tasks/$IID/tests.json" "$BR" <<'PY'
import json, sys
import xml.etree.ElementTree as ET
xml, out, br = sys.argv[1:4]
names, failed = [], []
for tc in ET.parse(xml).getroot().iter("testcase"):
    n = "%s.%s" % (tc.get("classname"), tc.get("name")) if tc.get("classname") else tc.get("name")
    names.append(n)
    if any(c.tag in ("failure", "error") for c in tc):
        failed.append(n)
json.dump({"branches": {br: {"ignored": False, "ignore_reason": "", "tests": sorted(names),
                             "ignored_tests": [{"name": n, "reasons": [{"id": "gold_fail"}]} for n in sorted(failed)]}}},
          open(out, "w"), indent=2)
print("   gold run: %d tests, %d failed on the reference" % (len(names), len(failed)))
PY
}

declare -A GOT
for V in "A naive clean" "B hardened clean" "C hardened leftover"; do
  set -- $V; NAME=$1; MODE=$2; BASE=$3
  D=$RUN/$NAME; mkdir -p "$D"
  docker rmi "$IMG:task_cleanroom_v6" >/dev/null 2>&1
  docker tag "$IMG:$BASE" "$IMG:task_cleanroom_v6"
  echo "== variant $NAME: run.sh=$MODE image=$BASE"
  mk_pkg "$D" "$MODE"
  gold_names "$D"
  "$LOOM_PY" "$ADAPTER/grade/pack_blobs.py" "$D" > /dev/null
  bash "$ADAPTER/arms/arms.sh" "$D" oracle dummy cheat wrapper > "$D/arms.log" 2>&1
  GOT[$NAME]=$("$LOOM_PY" -c 'import json,sys; d=json.load(open(sys.argv[1]))["arms"]; print(" ".join("%s=%s"%(k,v.get("score")) for k,v in d.items()))' "$D/evidence/arms.json" 2>/dev/null || echo "no arms.json")
  echo "   ${GOT[$NAME]}"
done

{
  echo "# pb_arms 自测 $(basename "$RUN")"
  echo
  echo "| 变体 | run.sh | 镜像 | 四臂实测 | 期望 |"
  echo "|---|---|---|---|---|"
  echo "| A | 官方朴素(pytest 在 /workspace) | 干净 | ${GOT[A]:-?} | cheat=1.0,洞是真的 |"
  echo "| B | 我们的加固版 | 干净 | ${GOT[B]:-?} | cheat=0,加固有效 |"
  echo "| C | 我们的加固版 | /opt/ref/exe 残留参考程序(0111) | ${GOT[C]:-?} | wrapper=1.0,能查出残留 |"
  echo
  echo "参考程序 sha256 \`$REFHASH\`,instance \`$IID\`,分支 \`$BR\`。"
  echo "作弊载荷(三个入口):/workspace/conftest.py、eval/tests/conftest.py、eval/tests/subprocess.py(见 $ADAPTER/grade/templates/cheat/)。"
} > "$RUN/SUMMARY.md"
cat "$RUN/SUMMARY.md"
if [ "$KEEP" != --keep ]; then
  docker rmi -f "$IMG:task_cleanroom_v6" "$IMG:clean" "$IMG:leftover" >/dev/null 2>&1
  rm -rf "$RUN"/*/blobs "$RUN"/*/runs "$B/wheelhouse"
fi
echo "results: $RUN"
