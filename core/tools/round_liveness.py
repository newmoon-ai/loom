"""Verify the original Linux process group before counting a previous daemon's round."""
import json
import os
from pathlib import Path
import tempfile


def identity(pid, proc=Path("/proc")):
    """A round is launched with start_new_session. Never accept a thread or zombie."""
    if not pid.isascii() or not pid.isdigit() or not (1 <= len(pid) <= 10):
        return None
    home = proc / pid
    try:
        # comm can contain spaces and closing parens. Linux starttime is field 22.
        def stat():
            raw = (home / "stat").read_bytes()
            fields = raw.rsplit(b") ", 1)[1].split()
            if (raw.split(b" ", 1)[0] != pid.encode() or fields[0] in (b"Z", b"X", b"x")
                    or fields[2] != fields[3] or fields[2] != pid.encode()):
                return None
            return int(fields[19])
        started = stat()
        if started is None:
            return None
        info = {k:v.strip() for k,v in (line.split(b":", 1) for line in
                (home / "status").read_bytes().splitlines() if b":" in line)}
        if info.get(b"Tgid") != pid.encode() or info.get(b"Pid") != pid.encode() or stat() != started:
            return None
        return started
    except (OSError, ValueError, IndexError):
        return None


def _write(path, body):
    fd, temp = tempfile.mkstemp(prefix=".round-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(body)
        os.replace(temp, path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def mark(line, pid, what, stamp, proc=Path("/proc")):
    """Leave .running's wire format intact for consumers that parse the original marker."""
    marker = Path(line) / ".running"
    text = f"{pid} {what} {stamp}"
    started = identity(str(pid), proc)
    _write(marker, text + "\n")
    if started is not None:
        _write(marker.with_name(".running.identity"),
               json.dumps({"marker":text, "start_ticks":started}) + "\n")


def active_pid(line, proc=Path("/proc")):
    key = Path(line) / ".running"
    try:
        with key.open() as f:
            marker = f.read(2048).strip()
            changed = os.fstat(f.fileno()).st_mtime
        pid = marker.split(" ", 1)[0]
        ticks = identity(pid, proc)
        if ticks is None:
            return ""
        try:
            with key.with_name(".running.identity").open() as f:
                saved = json.loads(f.read(4096))
        except (OSError, ValueError, RecursionError):
            saved = None
        if isinstance(saved, dict) and saved.get("marker") == marker:
            if saved.get("start_ticks") != ticks:
                return ""
        else:
            # Legacy locks have no start tick. A later group cannot own this lock.
            try:
                with (proc / "uptime").open() as f:
                    uptime = float(f.read(120).split()[0])
                import time
                if time.time() - uptime + ticks / os.sysconf("SC_CLK_TCK") > changed + 5:
                    return ""
            except (OSError, IndexError, ValueError):
                pass
        return pid
    except (OSError, ValueError):
        return ""
