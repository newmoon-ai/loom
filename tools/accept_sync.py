#!/usr/bin/env python3
"""accept_sync.py <验收批次目录> [--apply]

把验收批次和各条线的**当前判决**对账：保留当前 READY 的题包，移出已确认的非 READY
题包（例如撤回后的 REVISE），当前判决待核对的题包留在原位置。

为什么要有这个：2026-11-28 实测，批次里躺着一份**已被撤销**的包 ——
协调方撤回线的时候只改了线，没同步清理批次，于是一个外部审计在批次里读到了旧包
（它和线上的新一轮只差一行 `chmod 0700 "$R"`，而那一行正是撤回原因）。
**「批次里有什么」必须由线的状态推出来，不能靠记性。**

判定：用线目录的 `IROUND` 和 `STATE` 核对当轮审计判决。READY 还须有对应的
`review/i<IROUND>-READY` 标记。下一轮作者修复已启动且 `IROUND` 尚未推进时，
按名核对当轮标记。若线上最近一次 READY 已正式撤回，查到当轮 REVISE 标记时仍可
据该撤回移出旧包。来源中的战役日志不用于确认撤回或正式结算。
核对期间来源或状态变化、来源缺失、无法读取或无法确认当轮判决时报告待核对。
默认只打印，`--apply` 才真的移。

移出去的放到 `<批次>-revoked/`，不删 —— 它们是「某一版曾经到过 READY」的记录，
撤回理由在线的 `review/COORD-NOTE.md` 里。
"""
import argparse
import glob
import os
import shutil
import stat
import sys
from pathlib import Path


def read_state(line):
    return tuple((line / name).read_text(encoding="utf-8").strip() for name in ("IROUND", "STATE"))


def previous_withdrawal(review, round_number):
    for number in range(round_number - 1, 0, -1):
        ready = review / f"i{number}-READY"
        try:
            ready.lstat()
        except FileNotFoundError:
            pass
        else:
            # 同轮有 READY 时优先视为可能已重新签发。
            return None

        revoked = review / f"i{number}-READY-revoked"
        try:
            revoked.lstat()
        except FileNotFoundError:
            continue
        if revoked.is_file() and (review / f"i{number}-REVISE").is_file():
            return f"i{number}"
        return None
    return None


def verdict_from_state(line, round_number, state):
    fields = state.split(maxsplit=4)[:4]
    if not round_number.isascii() or not round_number.isdecimal() or len(fields) < 3:
        return None, "无法确认当前轮次的审计判决"

    round_id = f"i{round_number}"
    review = line / "review"
    ready_marker = f"{round_id}-READY"
    phase, state_round, detail = fields[:3]
    if phase == "IDONE" and state_round == round_id:
        if detail == "audited=READY":
            (review / ready_marker).stat()
            return "READY", f"{round_id} READY"
        if detail in {"audited=REVISE", "audited=REVISE-gates", "audited=BLOCKED"}:
            return detail.removeprefix("audited="), state[:40]
    elif ((phase == "RUNNING" and detail == "author")
          or (phase == "FAILED" and detail.startswith("rc=") and fields[3:] == ["no-report"])):
        # impl_round.sh 写入作者轮的状态，finish_impl.sh 才推进 IROUND。
        next_round_id = f"i{int(round_number) + 1}"
        if state_round == next_round_id:
            review_source = review.stat()
            revise = (review / f"{round_id}-REVISE").stat()
            if not stat.S_ISREG(revise.st_mode):
                return None, "无法确认当前轮次的审计判决"
            try:
                revoked = stat.S_ISREG((review / f"{ready_marker}-revoked").stat().st_mode)
            except FileNotFoundError:
                revoked = False

            # ENOENT 也可能是整个目录掉线，确认目录仍是同一个后才采用标记。
            try:
                (review / ready_marker).lstat()
            except FileNotFoundError:
                withdrawn_round = round_id if revoked else previous_withdrawal(review, int(round_number))
                current_review = review.stat()
                if (not os.path.samestat(review_source, current_review)
                        or review_source.st_mtime_ns != current_review.st_mtime_ns):
                    return None, "核对期间判决目录发生变化"
                if revoked:
                    return "REVISE", f"{round_id} REVISE（协调方撤回 READY，{next_round_id} 修复轮未完成）"
                if withdrawn_round:
                    return "REVOKED", f"{round_id} REVISE 标记（{withdrawn_round} 协调方撤回 READY）"
    return None, "无法确认当前轮次的审计判决"


def current_verdict(line):
    try:
        source = line.stat()
        state = read_state(line)
        verdict, reason = verdict_from_state(line, *state)
        if verdict is not None and (state != read_state(line) or not os.path.samestat(source, line.stat())):
            return None, "核对期间来源或当前轮次状态发生变化"
        return verdict, reason
    except FileNotFoundError:
        return None, "来源缺失或缺少当前轮次的判决记录"
    except (OSError, ValueError):
        return None, "无法读取当前轮次的判决记录"


ap = argparse.ArgumentParser()
ap.add_argument("batch")
ap.add_argument("--campaigns", default=os.environ.get("LOOM_CAMPAIGNS", ""))
ap.add_argument("--apply", action="store_true")
a = ap.parse_args()

batch = os.path.abspath(a.batch)
camp = a.campaigns or os.path.dirname(batch)
out = batch.rstrip("/") + "-revoked"

kept = dropped = pending = 0
for d in sorted(glob.glob(os.path.join(batch, "main", "*")) + glob.glob(os.path.join(batch, "smoke", "*"))):
    if not os.path.isdir(d):
        continue
    n = os.path.basename(d)
    if "__" not in n:
        continue
    cls, line = n.split("__", 1)
    verdict, why = current_verdict(Path(camp) / cls / "lines" / line)
    if verdict is None:
        pending += 1
        print("  待核对 %-44s %s" % (n, why))
    elif verdict == "READY":
        kept += 1
        print("  保留 %-44s %s" % (n, why))
    else:
        dropped += 1
        print("  移出 %-44s %s" % (n, why))
        if a.apply:
            os.makedirs(out, exist_ok=True)
            shutil.move(d, os.path.join(out, n))

move_note = ""
if dropped:
    move_note = "（已移到 %s）" % out if a.apply else "（加 --apply 才真的移）"
print("\n%d 道在批次里（线当前 READY），%d 道待核对，%d 道该移出%s"
      % (kept, pending, dropped, move_note))
sys.exit(1 if dropped and not a.apply else 0)
