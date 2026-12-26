"""Synthetic, offline P19 egress examples."""
import importlib.util
import json
from pathlib import Path

import pytest

tools = Path(__file__).resolve().parents[1] / "tools"


def module(name):
    spec = importlib.util.spec_from_file_location(name, tools / f"{name}.py")
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


stats = module("p19_discovery_stats")
live = module("p19_discovery")
origin = "2026-03-01T10:00:00+08:00"
end = "2026-03-01T02:00:10Z"
start = stats.timestamp(origin)


def event(kind, ident, i, role="role", **kwargs):
    data = {"at": stats.iso(start + i), "role": role, kind: ident}
    if kind == "request":
        data.update(provider="discovery", tools=1)
    if kind == "response":
        data.update(http=200)
    if kind == "done":
        data.update(stop=True, error=False, meter_overflow=False, actual=live.UPSTREAM,
                    output_tokens=100)
    data.update(kwargs)
    return json.dumps(data).encode() + b"\n"


def example(*rows):
    calls, partial = stats.events(rows, start, start + 10)
    assert not partial
    return stats.window(calls, start, start + 10)


def test_partial_results_never_become_success():
    row = example(event("request", 1, 0), event("response", 1, 1),
                  event("failed", 1, 2, kind_detail="IncompleteRead", output_tokens=10),
                  event("request", 2, 2), event("response", 2, 3, http=429),
                  event("problem", 2, 4), event("request", 3, 5), event("failed", 3, 6),
                  event("request", 4, 6), event("response", 4, 7))
    assert row["terminal"] == 3 and row["complete"] == row["tools_output"] == 0
    assert row["no_headers"] == row["rejected"] == row["interrupted"] == row["open"] == 1
    assert row["failure_pct"] == 100 and row["peak"] == 1
    assert row["http"] == {"429": 1, "200": 1, "0": 1}


def test_real_model_utility_and_rollout_counts():
    row = example(event("request", 1, 0, "solve"), event("response", 1, 1, "solve"),
                  event("done", 1, 4, "solve"), event("request", 2, 2, tools=0),
                  event("response", 2, 4), event("done", 2, 6, output_tokens=999),
                  event("request", 3, 7, "solve"), event("failed", 3, 8, "solve"))
    assert row["rollout_ok"] == row["rollout_failed"] == row["tools_ok"] == 1
    assert row["tools_tokens_s"] == 10 and row["tools_median_s"] == 4
    assert row["complete"] == 2 and row["failure_pct"] == 33.333


@pytest.mark.parametrize("change", [{"stop": False}, {"error": True},
                                    {"meter_overflow": True}, {"actual": "other"}])
def test_unverified(change):
    row = example(event("request", 4, 0), event("response", 4, 1),
                  event("done", 4, 3, **change))
    assert row["unverified"] == 1 and row["tools_output"] == row["complete"] == 0


def test_crossing_boundary_pending_and_time_integral():
    log = [event("request", 2, -2), event("response", 2, -1), event("request", 1, 1),
           event("response", 1, 2), event("done", 2, 5), event("done", 1, 7),
           event("request", 3, 7), event("response", 3, 8), event("done", 3, 10)]
    calls, tail = stats.events(log, start, start + 10)
    assert not tail
    a, b = [stats.window(calls, start + i, start + i + 5) for i in [0, 5]]
    assert a["mean"] == 1.8 and b["mean"] == 1 and a["peak"] == 2 and b["peak"] == 1
    assert a["terminal"] == 0 and a["open"] == 2 and a["failure_pct"] is None
    assert b["terminal"] == 2 and b["open"] == 1 and b["started"] == 1
    assert example(*log)["mean"] == 1.4
    assert example(event("request", 1, -1900))["over_30m"] == 1


@pytest.mark.parametrize("invalid", [
    [event("done", 1, 1)], [event("request", 1, 1)] * 2,
    [event("request", 1, 2), event("response", 1, 1)],
    [event("request", 1, 1), event("done", 1, 2, "solve")],
    [event("request", 1, 1), event("response", 1, 2), event("response", 1, 3)],
    [event("request", 1, 1, tools=True)], [b"oops", b"{}\n"]])
def test_mixed_or_broken_source_fails(invalid):
    with pytest.raises((KeyError, ValueError)):
        example(*invalid)


def test_cli_sanitized_snapshots_and_partial_tail(tmp_path, capsys):
    log = tmp_path / "log"
    log.write_bytes(b'{"problem":"client_closed"}\n' + event("request", 15, 8, tag="private")
                    + b'{"sentinel":')
    balances = tmp_path / "credits"
    balances.write_text(json.dumps([[origin, 4.1, 720.9], [end, 5.1, 719.9]]))
    stats.main([str(log), "--until", end, "--seconds", "5", "--windows", "2",
                "--balances", str(balances)])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "private" not in out and "sentinel" not in out
    assert data["credits"]["hourly"] == 360 and data["credits"]["hours_left"] == 2
    assert [r["open"] for r in data["windows"]] == [0, 1]
    assert data["ignored_partial_tail"] == 1
    log.write_bytes(b"private-sentinel\n")
    with pytest.raises(SystemExit):
        stats.main([str(log)])
    assert "private-sentinel" not in capsys.readouterr().err


@pytest.mark.parametrize("point", [[origin, 1, 3], [end, 0, 4], [end, 2, 3], [end, 2, -1],
                                   [end, 2, True], [end[:-1], 2, 2]])
def test_budget_mixing_refused(point):
    with pytest.raises(ValueError):
        stats.credits([[origin, 1, 3], point])


def test_idle_budget_no_prediction():
    assert stats.credits([[origin, 1, 3], [end, 1, 3]])["hours_left"] is None


def segment(tag, ident=1, t=0, *, tools=3, role="role", outcome="done"):
    return b"".join([
        event("request", ident, t, role, tag=tag, tools=tools),
        event("response", ident, t + 1, role, tag=tag),
        event(outcome, ident, t + 4, role, tag=tag),
    ])


def workers(folder, channels=1, *options):
    stats.main([str(folder), "--until", end, "--seconds", "10",
                "--worker-channels", str(channels), *options])


def test_merge_workers_restarted_ids_and_overlap(tmp_path, capsys):
    (tmp_path / "root-101-ds.out").write_bytes(segment("101") + segment("101", 2, 1, tools=0))
    (tmp_path / "root-101-dsb.out").write_bytes(segment("101", t=5, role="solve"))
    (tmp_path / "root-102-ds.out").write_bytes(
        segment("102", t=2, outcome="failed") + event("request", 2, 8, tag="102"))
    (tmp_path / "discovery25a.out").write_bytes(segment("101"))  # Other side of relay.
    workers(tmp_path, 2)
    data = json.loads(capsys.readouterr().out)
    assert data["worker_channels"] == 2 and data["worker_logs"] == 3
    assert data["worker_tracebacks"] == 0
    row, = data["windows"]
    assert row["mean"] == 1.8 and row["peak"] == 3
    assert (row["terminal"], row["complete"], row["open"]) == (4, 3, 1)
    assert row["tools_output"] == 200 and row["rollout_ok"] == 1
    assert row["interrupted"] == 1
    workers(tmp_path, 2, "--tools-only")
    data = json.loads(capsys.readouterr().out)
    row, = data["windows"]
    assert data["tools_only"] is True
    assert row["mean"] == 1.4 and row["peak"] == 2
    assert row["terminal"] == 3 and row["failure_pct"] == 33.333


def test_worker_terminal_traceback_does_not_hide_events(tmp_path, capsys):
    text = (b'Traceback (most recent call last):\n  File "private", line 452\n'
            b'    secret_line\nAssertionError: private-sentinel\n')
    f = tmp_path / "root-101-ds.out"
    f.write_bytes(segment("101") + text)
    (tmp_path / "root-101-dsb.out").write_bytes(segment("101", t=5) + b'{"sentinel":')
    workers(tmp_path)
    out = capsys.readouterr().out
    assert not any(x in out for x in ("private", "sentinel", "secret_line"))
    data = json.loads(out)
    assert data["worker_tracebacks"] == 1 and data["ignored_partial_tail"] == 1
    assert data["windows"][0]["complete"] == 2
    f.write_bytes(segment("101") + text + segment("101", 2))
    with pytest.raises(SystemExit):
        workers(tmp_path)
    assert "private" not in capsys.readouterr().err


@pytest.mark.parametrize("bad", [
    segment("102"), segment("101") + segment("101"), b"broken\n", b"{bad\n",
    segment("101") + b"Traceback (most recent call last):\n" + b"  malformed\n",
    event("request", 1, 0, tag="101") + event("response", 1, 1, tag="102"),
    event("request", 1, 0, tag="101") + event("failed", 1, 2),
])
def test_bad_worker_logs_rejected(tmp_path, bad):
    (tmp_path / "root-101-ds.out").write_bytes(bad)
    with pytest.raises(SystemExit):
        workers(tmp_path)


def test_wrong_population_and_duplicates_rejected(tmp_path):
    with pytest.raises(SystemExit):
        workers(tmp_path, 0)
    f = tmp_path / "root-101-ds.out"
    f.write_bytes(segment("101"))
    with pytest.raises(SystemExit):
        workers(tmp_path, 2)
    dup = tmp_path / "root-101-dsb.out"
    dup.hardlink_to(f)
    with pytest.raises(SystemExit):
        workers(tmp_path)
    dup.unlink()
    dup.symlink_to(f)
    with pytest.raises(SystemExit):
        workers(tmp_path)


def test_empty_startup_log_does_not_count_as_a_channel(tmp_path):
    (tmp_path / "root-101-ds.out").write_bytes(segment("101"))
    (tmp_path / "root-102-ds.out").write_bytes(b'{"at":"test","stage":"boot"}\n')
    with pytest.raises(SystemExit):
        workers(tmp_path, 2)


def test_egress_tools_only(tmp_path, capsys):
    f = tmp_path / "egress"
    f.write_bytes(segment("101") + segment("101", 2, tools=0))
    stats.main([str(f), "--until", end, "--seconds", "10", "--tools-only"])
    report = json.loads(capsys.readouterr().out)
    assert report["tools_only"] and "worker_logs" not in report
    assert report["windows"][0]["terminal"] == 1
