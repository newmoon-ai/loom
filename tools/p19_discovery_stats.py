"""Measure a P19 Discovery egress log or a directory of worker relay logs.
No network or credentials. Select only one side to avoid counting requests
twice. The worker side records whether the final model event was observed
even when the upstream HTTP stream closed without its last chunk.

The log must start at process startup. IDs must be unique within the file.
Windows are half open. A call contributes occupancy while it is outstanding
and a terminal result only when it ends. An HTTP status alone is not a result.
"""
import argparse
from collections import Counter
import datetime as dt
from decimal import Decimal
import json
from pathlib import Path
import statistics
import re

EXPECTED = "deepseek-v4.1-flash-1214-official"


def timestamp(value):
    point = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if point.tzinfo is None:
        raise ValueError("time zone required")
    return point.timestamp()


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


def field(row, name):
    n = row[name]
    if type(n) is not int or n < 0:
        raise ValueError("invalid numeric field")
    return n


def events(lines, since, until, *, worker=None, observed=None):
    pending, seen, calls = {}, set(), []
    partial = 0
    for line in lines:
        if partial:
            raise ValueError("broken log")
        if not line.endswith(b"\n"):
            partial = 1  # Writers may still be finishing the last record.
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            raise ValueError("bad event")
        kind = [k for k in ("request", "response", "failed", "problem", "done") if k in row]
        if not kind or (kind == ["problem"] and row["problem"] in ("client_closed", "peer_closed")):
            continue
        if len(kind) != 1:
            raise ValueError("ambiguous event")
        key = kind[0]
        if worker is not None:
            if row.get("tag") != worker:
                raise ValueError("event for a different relay")
            if key == "request" and observed is not None:
                observed.add(worker)
        ident, t = field(row, key), timestamp(row["at"])
        if t >= until:
            continue
        if key == "request":
            if ident in seen or row.get("provider") != "discovery":
                raise ValueError("mixed or repeated input")
            if row["role"] not in ("role", "solve"):
                raise ValueError("invalid role")
            seen.add(ident)
            pending[ident] = dict(start=t, role=row["role"], tools=field(row, "tools"),
                                  status=0, end=None)
            continue
        call = pending[ident]
        if t < call["start"] or row["role"] != call["role"]:
            raise ValueError("inconsistent event")
        if key == "response":
            if call["status"] or not 100 <= field(row, "http") <= 599:
                raise ValueError("bad header")
            call.update(status=row["http"], header=t)
            continue
        pending.pop(ident)
        if t < call.get("header", t):
            raise ValueError("terminal event before response")
        if t < since:
            continue
        if key == "done":
            valid = (call["status"] == 200 and row.get("actual") == EXPECTED
                     and row.get("stop") is True and row.get("error") is False
                     and row.get("meter_overflow") is False)
            outcome = "complete" if valid else "unverified"
        elif call["status"] == 200:
            outcome = "interrupted"
        else:
            outcome = "rejected" if call["status"] else "no_headers"
        call.update(end=t, outcome=outcome)
        if outcome == "complete" and "output_tokens" in row:
            call.update(tokens=field(row, "output_tokens"))
        calls.append(call)
    return calls + list(pending.values()), partial


def worker_lines(source, diagnostics):
    """A failed launcher can append a final Python traceback after probing."""
    for line in source:
        if line != b"Traceback (most recent call last):\n":
            yield line
            continue
        for line in source:
            if line.startswith(b"  ") and not line.lstrip().startswith(b"{"):
                continue
            if re.fullmatch(rb"[A-Za-z_][\w.]*Error(?::[^\n]*)?\n", line):
                if next(source, None) is None:
                    diagnostics["worker_tracebacks"] += 1
                    return
            raise ValueError("unexpected data within or after traceback")
        raise ValueError("unfinished traceback")


def worker_events(folder, count, since, until):
    """Keep process-local request IDs separate across channels and restarts."""
    if not folder.is_dir() or count < 1:
        raise ValueError("expected worker directory and channel count")
    observed, files = set(), set()
    calls, partial = [], 0
    info = dict(worker_tracebacks=0)
    for path in sorted(folder.glob("root-*-ds*.out")):
        name = re.fullmatch(r"root-([1-9][0-9]{2})-ds[a-z]*\.out", path.name)
        if not name or path.is_symlink() or not path.is_file():
            raise ValueError("invalid worker log")
        inode = path.stat()
        key = (inode.st_dev, inode.st_ino)
        if key in files:
            raise ValueError("duplicate worker log")
        files.add(key)
        with path.open("rb") as f:
            part, tail = events(worker_lines(f, info), since, until,
                                worker=name[1], observed=observed)
        calls.extend(part)
        partial += tail
    if len(observed) != count:
        raise ValueError("channel count mismatch")
    info.update(worker_logs=len(files), worker_channels=len(observed))
    return calls, partial, info


def window(calls, start, end):
    times, elapsed = [], []
    counts, codes = Counter(), Counter()
    for c in calls:
        a, b = c["start"], c["end"]
        if a >= end or (b is not None and b < start):
            continue
        left, right = max(a, start), min(b if b is not None else end, end)
        if left < right:
            times.extend(((left, 1), (right, -1)))
        if start <= a:
            counts["started"] += 1
        if b is None or b >= end:
            counts["open"] += 1
            if end - a >= 1800:
                counts["over_30m"] += 1
            continue
        counts["terminal"] += 1
        codes[str(c["status"])] += 1
        outcome = c["outcome"]
        counts[outcome] += 1
        ok = outcome == "complete"
        if c["role"] == "solve":
            counts["rollout_ok" if ok else "rollout_failed"] += 1
        if ok and c["tools"]:
            counts["tools_ok"] += 1
            counts["tools_missing_usage"] += int("tokens" not in c)
            counts["tools_output"] += c.get("tokens", 0)
            elapsed.append(b - a)
    current = peak = area = 0
    prev = start
    for t, change in sorted(times):
        area += current * (t - prev)
        current += change
        peak = max(peak, current)
        prev = t
    fields = ("started open over_30m terminal complete interrupted rejected no_headers "
              "unverified rollout_ok rollout_failed tools_ok tools_output tools_missing_usage")
    total = counts["terminal"]
    return dict(start=iso(start), end=iso(end), mean=round(area / (end - start), 2),
                peak=peak, http=dict(codes), **{k: counts[k] for k in fields.split()},
                failure_pct=round(100 * (1 - counts["complete"] / total), 3) if total else None,
                tools_tokens_s=round(counts["tools_output"] / (end - start), 2),
                tools_median_s=round(statistics.median(elapsed), 2) if elapsed else None)


def credits(samples):
    """Use a list of [ISO time with offset, used credits, remaining credits]."""
    if not isinstance(samples, list) or len(samples) < 2:
        raise ValueError("two points required")
    points = []
    for sample in samples:
        if not isinstance(sample, list) or len(sample) != 3:
            raise ValueError("bad sample")
        at, used, left = sample
        t = timestamp(at)
        if not all(type(v) in (int, float, Decimal) for v in (used, left)):
            raise ValueError("numeric credits required")
        u, r = Decimal(str(used)), Decimal(str(left))
        if not all(v.is_finite() and 0 <= v < 10**20 for v in (u, r)):
            raise ValueError("bad credits")
        if points:
            prev, last, balance = points[-1]
            if t <= prev or u < last or u + r != last + balance:
                raise ValueError("unordered, reset or changed allowance")
        points.append((t, u, r))
    t0, u0, _ = points[0]
    t1, u1, left = points[-1]
    rate = float(u1 - u0) * 3600 / (t1 - t0)
    return dict(start=iso(t0), end=iso(t1), samples=len(points), spent=float(u1 - u0),
                remaining=float(left), hourly=round(rate, 3),
                hours_left=round(float(left) / rate, 2) if rate else None)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    cli.add_argument("--worker-channels", type=int, metavar="N",
                     help="Treat log as a directory. Require N distinct worker channels.")
    cli.add_argument("--tools-only", action="store_true",
                     help="Only measure requests carrying a nonempty tool list")
    cli.add_argument("--until", help="Exclusive ISO timestamp with offset (default now)")
    cli.add_argument("--seconds", type=int, default=300, help="Window width")
    cli.add_argument("--windows", type=int, default=1, help="Number of adjacent windows")
    cli.add_argument("--balances", type=Path, help=credits.__doc__)
    args = cli.parse_args(argv)
    if args.seconds <= 0 or not 1 <= args.windows <= 288:
        cli.error("Use positive seconds and 1 to 288 windows")
    try:
        until = timestamp(args.until) if args.until else dt.datetime.now(dt.timezone.utc).timestamp()
        since = until - args.windows * args.seconds
        report = {}
        if args.worker_channels is None:
            with args.log.open("rb") as f:
                calls, partial = events(f, since, until)
        else:
            calls, partial, report = worker_events(args.log, args.worker_channels, since, until)
        if args.tools_only:
            calls = [call for call in calls if call["tools"]]
            report["tools_only"] = True
        rows = [window(calls, since + i * args.seconds, since + (i + 1) * args.seconds)
                for i in range(args.windows)]
        report.update(windows=rows, ignored_partial_tail=partial)
        if args.balances:
            report["credits"] = credits(json.loads(args.balances.read_bytes(), parse_float=Decimal))
        print(json.dumps(report, sort_keys=True, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, AttributeError, RecursionError):
        cli.error("Check log format, channel count, numeric balances and time offsets")


if __name__ == "__main__":
    main()
