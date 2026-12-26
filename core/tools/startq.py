#!/usr/bin/env python3
"""startq.py [--lines N] [--queue FILE] [--poll S] [--dry-run]

Keep N lines alive. When one finishes -- delivered, abandoned, or judged UNSUITABLE -- start the next repo from the
queue and free the docker images that line was holding.

Why a queue and not a hand-picked list: suitability is the candidate stage's job, not the coordinator's. Filtering
the pool up front by static evidence (does a probe build a CLI? does it have tests?) threw away real material in
every campaign we measured it on, because the probe's command says little about what the repo can be made into.
So every repo is queued, ordered by how strong the evidence is, and the pipeline decides. An UNSUITABLE verdict
costs one candidate round; a repo never tried costs a task.

The queue file is one repo_id per line, '#' comments allowed. tools/make_queue.py writes a tiered one.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

P = os.environ["P"]
# 引擎自己在哪，由 env.sh 设的 CODE 决定（campaign 目录和代码目录不一定是父子关系）。
# 按 $P/code 猜过一次，结果每 30 秒重启一轮：脚本找不到，STATE 不变，调度器又派一次。
CODE = os.environ.get("CODE") or os.environ.get("LOOM_CORE") or os.path.join(P, "code", "core")
TOOLS = os.path.join(CODE, "tools")


def rd(p, d=""):
    try:
        return open(p).read().strip()
    except OSError:
        return d


def event(msg):
    with open(os.path.join(P, "EVENTS.log"), "a") as f:
        f.write("%s %s\n" % (time.strftime("%F %T"), msg))


def line_state(L):
    """active | done | stopped -- 'done' means the line will never need another agent round."""
    if os.path.exists(os.path.join(L, "READY")):
        return "done"
    if os.path.exists(os.path.join(L, "STOP")):
        return "stopped"
    rv = glob.glob(os.path.join(glob.escape(L), "review", "d*-ABANDON"))
    if rv:
        return "stopped"
    # the author judged the repo unsuitable: candidate.json says so
    cj = os.path.join(L, "work", subprocess.run(
        [os.environ.get("LOOM_PY", "python3"), os.path.join(TOOLS, "adapter.py"), "get", "artifact.candidate"],
        capture_output=True, text=True).stdout.strip())
    if os.path.exists(cj):
        try:
            if json.load(open(cj)).get("verdict") == "UNSUITABLE":
                return "stopped"
        except Exception:
            pass
    return "active"


def retire(L, dry, active):
    """Free what a finished line holds: its superset image, and any cleanroom build layers of this line."""
    rid = rd(os.path.join(L, "REPO_ID"))
    if not rid:
        return
    tag = "loom-src/%s:v1" % rid.lower()
    if any(rd(os.path.join(other, "REPO_ID")) == rid for other in active):
        return  # another active line still needs it
    if dry:
        print("  would rmi %s" % tag)
        return
    r = subprocess.run(["docker", "rmi", tag], capture_output=True, text=True)
    if r.returncode == 0:
        event("%s RETIRE freed %s" % (os.path.basename(L), tag))
    open(os.path.join(L, ".retired"), "w").write(time.strftime("%F %T\n"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lines", type=int, default=10, help="how many lines to keep alive")
    ap.add_argument("--queue", default=os.path.join(P, "queue.txt"))
    ap.add_argument("--poll", type=int, default=120)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    # the queue file carries an inline comment per row (tier, build system, size), so cut it off: comparing the
    # whole line against a REPO_ID made every already-started line look unstarted
    queue = [x.split("#")[0].strip() for x in open(a.queue)]
    queue = list(dict.fromkeys(x for x in queue if x))
    rejected = set()
    event("startq start lines=%d queue=%d" % (a.lines, len(queue)))
    while True:
        # An interrupted initialization can leave a directory and REPO_ID behind.
        lines = sorted(os.path.dirname(state) for state in glob.glob(os.path.join(glob.escape(P), "lines", "*", "STATE"))
                       if os.path.isfile(state))
        states = {L: line_state(L) for L in lines}
        active = [L for L, s in states.items() if s == "active"]
        for L, s in states.items():
            if s != "active" and not os.path.exists(os.path.join(L, ".retired")):
                retire(L, a.dry_run, active)
        started = {rd(os.path.join(L, "REPO_ID")) for L in lines}
        todo = [r for r in queue if r not in started and r not in rejected]
        remaining = len(todo)
        n_active = len(active)
        for rid in todo:
            if n_active >= a.lines:
                break
            if a.dry_run:
                print("  would start %s" % rid)
                n_active += 1
                continue
            r = subprocess.run(["bash", os.path.join(TOOLS, "new_line.sh"), rid],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            detail = " ".join(r.stdout.split())
            if r.returncode == 0:
                # new_line.sh publishes STATE before returning success.
                n_active += 1
                remaining -= 1
                event("startq START %s" % rid)
            elif r.returncode == 3:
                rejected.add(rid)
                remaining -= 1
                event("startq REJECT %s: %s" % (rid, detail))
            else:
                event("startq RETRY %s rc=%d: %s" % (rid, r.returncode, detail))
            print("%s start %s: %s" % (time.strftime("%T"), rid, detail))
        print("%s active=%d done=%d stopped=%d queue_left=%d" % (
            time.strftime("%T"), len(active) if a.dry_run else n_active,
            sum(1 for s in states.values() if s == "done"),
            sum(1 for s in states.values() if s == "stopped"), remaining))
        if a.dry_run or (not remaining and not n_active):
            return 0
        time.sleep(a.poll)


if __name__ == "__main__":
    sys.exit(main())
