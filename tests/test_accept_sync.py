import contextlib
import io
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CLASS = "04-program-rebuild"


class AcceptSyncTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.campaigns = self.root / "campaigns"
        self.campaign = self.campaigns / CLASS
        self.campaign.mkdir(parents=True)
        self.volume = self.root / "volume"
        self.volume.mkdir()
        self.lines = self.campaign / "lines"
        self.lines.symlink_to(self.volume, target_is_directory=True)
        self.batch = self.root / "batch"
        self.revoked = self.root / "batch-revoked"

    def add_package(self, name, group="main"):
        path = self.batch / group / f"{CLASS}__{name}"
        path.mkdir(parents=True)
        (path / "payload").write_text(name, encoding="utf-8")
        return path

    def sign_ready(self, name, round_number=1):
        line = self.lines / name
        review = line / "review"
        review.mkdir(parents=True, exist_ok=True)
        (line / "IROUND").write_text(f"{round_number}\n", encoding="utf-8")
        (line / "STATE").write_text(f"IDONE i{round_number} audited=READY\n", encoding="utf-8")
        (review / f"i{round_number}-READY").touch()
        (line / "READY").touch()
        return line

    def run_core(self, script, *args):
        env = dict(os.environ, LOOM_ROOT=str(self.campaign), LOOM_CORE=str(ROOT / "core"),
                   LOOM_ADAPTER=str(ROOT / "adapters" / CLASS), LOOM_DOCS=str(ROOT / "docs"),
                   LOOM_PY=sys.executable, LOOM_VENV="")
        result = subprocess.run(
            ["bash", ROOT / "core/tools" / script, *args],
            env=env, capture_output=True, timeout=20,
        )
        # resume_line.sh truncates STATE by bytes, which can split a UTF-8 character.
        diagnostic = (result.stdout + result.stderr).decode("utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, diagnostic)
        return result.stdout

    def revoke(self, name):
        output = self.run_core("coord_revoke.sh", name, "1", "对账测试撤回")
        self.assertIn(b"REVOKED-BY-COORD", output, output.decode("utf-8", errors="replace"))
        events = (self.campaign / "EVENTS.log").read_bytes()
        self.assertIn(f"{name} COORD-REVOKE i1 READY->REVISE".encode(), events)
        return events

    def sync(self, *options, code=0, use_env=False):
        env = dict(os.environ, LOOM_CAMPAIGNS=str(self.campaigns) if use_env else "")
        source = [] if use_env else ["--campaigns", self.campaigns]
        result = subprocess.run(
            [sys.executable, ROOT / "tools/accept_sync.py", self.batch, *source, *options],
            env=env, capture_output=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def assert_package_report(self, output, action, package, reason):
        rows = [line.split(maxsplit=2) for line in output.splitlines() if package.name in line]
        self.assertEqual(len(rows), 1, output)
        self.assertEqual(rows[0][:2], [action, package.name], output)
        self.assertIn(reason, rows[0][2], output)


class PendingPackagesTest(AcceptSyncTest):
    def assert_pending_in_both_modes(self, package, reason):
        reports = []
        for options in ((), ("--apply",)):
            output = self.sync(*options)
            self.assert_package_report(output, "待核对", package, reason)
            self.assertIn("0 道在批次里（线当前 READY），1 道待核对，0 道该移出", output)
            self.assertEqual((package / "payload").read_text(encoding="utf-8"), "subject")
            self.assertFalse(self.revoked.exists())
            reports.append(output)
        return reports

    def test_campaign_root_missing(self):
        package = self.add_package("subject")
        self.campaigns.rename(self.root / "offline")
        self.assert_pending_in_both_modes(package, "来源缺失")

    def test_readable_empty_lines_target(self):
        package = self.add_package("subject", group="smoke")
        self.assertEqual(list(self.lines.iterdir()), [])
        self.assert_pending_in_both_modes(package, "来源缺失或缺少")

    def test_old_withdrawal_is_insufficient_for_archived_and_offline_lines(self):
        package = self.add_package("subject")
        self.sign_ready("subject")
        withdrawal_events = self.revoke("subject")

        archived = self.lines / "subject"
        archived.rename(self.root / "archive")
        self.assertEqual(list(self.lines.iterdir()), [])
        archived_reports = self.assert_pending_in_both_modes(package, "来源缺失或缺少")

        # Recreate the same history through the withdrawal, then add a current READY
        # verdict on the volume before replacing the volume with an empty placeholder.
        shutil.copytree(self.root / "archive", archived)
        self.sign_ready("subject", round_number=2)
        self.volume.rename(self.root / "offline-volume")
        self.volume.mkdir()
        self.assertEqual(list(self.lines.iterdir()), [])
        self.assertEqual((self.campaign / "EVENTS.log").read_bytes(), withdrawal_events)
        offline_reports = self.assert_pending_in_both_modes(package, "来源缺失或缺少")
        self.assertEqual(archived_reports, offline_reports)

    def test_source_switch_after_reading_withdrawal_markers(self):
        package = self.add_package("subject")
        line = self.sign_ready("subject")
        events = self.revoke("subject")
        review = line / "review"
        offline = self.root / "offline-volume"
        original_stat = Path.stat
        script = str(ROOT / "tools/accept_sync.py")

        def stat_then_switch(path, *args, **kwargs):
            result = original_stat(path, *args, **kwargs)
            if path == review / "i1-READY-revoked" and not offline.exists():
                self.sign_ready("subject", round_number=2)
                self.volume.rename(offline)
                self.volume.mkdir()
            return result

        for options in ((), ("--apply",)):
            with self.subTest(options=options):
                (line / "STATE").write_text("RUNNING i2 author\n", encoding="utf-8")
                try:
                    args = [script, str(self.batch), "--campaigns", str(self.campaigns), *options]
                    stdout = io.StringIO()
                    with patch.object(Path, "stat", stat_then_switch), patch.object(sys, "argv", args):
                        with contextlib.redirect_stdout(stdout), self.assertRaises(SystemExit) as exit:
                            runpy.run_path(script, run_name="__main__")
                    self.assertEqual(exit.exception.code, 0, stdout.getvalue())
                    self.assert_package_report(stdout.getvalue(), "待核对", package, "来源")
                    self.assertIn("0 道在批次里（线当前 READY），1 道待核对，0 道该移出", stdout.getvalue())
                    self.assertTrue((package / "payload").is_file())
                    self.assertFalse(self.revoked.exists())
                    self.assertEqual(list(self.lines.iterdir()), [])
                    self.assertEqual((self.campaign / "EVENTS.log").read_bytes(), events)
                    self.assertTrue((offline / "subject/review/i2-READY").is_file())
                finally:
                    if offline.is_dir():
                        self.volume.rmdir()
                        offline.rename(self.volume)
                        (line / "IROUND").write_text("1\n", encoding="utf-8")
                        (review / "i2-READY").unlink()
                        (line / "READY").unlink()

    def test_unsettled_revise_after_reopen_stays_pending(self):
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        line = self.sign_ready("subject")
        self.sign_ready("other")
        (line / "READY").rename(line / "READY-reopened-202612110430")
        (line / "IROUND").write_text("2\n", encoding="utf-8")
        (line / "review/i2-REVISE").touch()
        prompt = line / "in/i3.txt"
        prompt.parent.mkdir()
        prompt.touch()
        (line / "STATE").write_text(f"RUNNING i3 author prompt={prompt}\n", encoding="utf-8")

        for events in ("", "2000-01-01 00:00:00 subject VERDICT i2 REVISE rc=0\n"):
            with self.subTest(events=events):
                if events:
                    (self.campaign / "EVENTS.log").write_text(events, encoding="utf-8")
                for options in ((), ("--apply",)):
                    output = self.sync(*options)
                    self.assert_package_report(output, "待核对", subject, "无法确认")
                    self.assert_package_report(output, "保留", ready, "i1 READY")
                    self.assertIn("1 道在批次里（线当前 READY），1 道待核对，0 道该移出", output)
                    self.assertTrue(subject.is_dir())
                    self.assertTrue(ready.is_dir())
                    self.assertFalse(self.revoked.exists())

    def test_same_second_settlement_of_archived_line_stays_pending(self):
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        line = self.sign_ready("subject")
        self.sign_ready("other")
        (line / "IROUND").write_text("2\n", encoding="utf-8")
        (line / "review/i2-REVISE").touch()
        with patch.dict(os.environ, {"TZ": "UTC0"}):
            self.run_core("settle_verdict.sh", "subject", "i", "2", "0")
        log = self.campaign / "EVENTS.log"
        old_second = log.stat().st_mtime_ns // 1_000_000_000
        line.rename(self.root / "archived-subject")
        line = self.sign_ready("subject", round_number=2)
        (line / "READY").unlink()
        (line / "review/i2-READY").unlink()
        marker = line / "review/i2-REVISE"
        marker.touch()
        stamp = old_second * 1_000_000_000 + 900_000_000
        os.utime(marker, ns=(stamp, stamp))
        (line / "STATE").write_text("RUNNING i3 author\n", encoding="utf-8")

        for reader_tz, append_event in (("UTC0", False), ("HST10", False), ("UTC0", True)):
            with self.subTest(reader_tz=reader_tz, append_event=append_event):
                if append_event:
                    with log.open("a", encoding="utf-8") as events:
                        events.write("2026-12-11 04:30:01 other AUTHOR-START i2\n")
                with patch.dict(os.environ, {"TZ": reader_tz}):
                    for options in ((), ("--apply",)):
                        output = self.sync(*options)
                        self.assert_package_report(output, "待核对", subject, "无法确认")
                        self.assert_package_report(output, "保留", ready, "i1 READY")
                        self.assertTrue(subject.is_dir())
                        self.assertTrue(ready.is_dir())
                        self.assertFalse(self.revoked.exists())

    def test_restored_event_log_does_not_confirm_new_line(self):
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        line = self.sign_ready("subject", round_number=2)
        self.sign_ready("other")
        (line / "review/i2-READY").unlink()
        (line / "review/i2-REVISE").touch()
        self.run_core("settle_verdict.sh", "subject", "i", "2", "0")
        log = self.campaign / "EVENTS.log"
        original = log.read_bytes()
        self.assertTrue(original.splitlines()[-1].endswith(b"subject VERDICT i2 REVISE rc=0"))

        line.rename(self.root / "archived-subject")
        line = self.sign_ready("subject", round_number=2)
        (line / "READY").unlink()
        (line / "review/i2-READY").unlink()
        marker = line / "review/i2-REVISE"
        marker.touch()
        (line / "STATE").write_text("RUNNING i3 author\n", encoding="utf-8")

        for restored in (False, True):
            with self.subTest(restored=restored):
                if restored:
                    backup = self.root / "saved-events"
                    log.rename(backup)
                    shutil.copyfile(backup, log)
                    self.assertEqual(log.read_bytes(), original)
                    marker_stat = marker.stat()
                    self.assertGreater(log.stat().st_mtime_ns, max(marker_stat.st_mtime_ns, marker_stat.st_ctime_ns))
                for options in ((), ("--apply",)):
                    output = self.sync(*options)
                    self.assert_package_report(output, "待核对", subject, "无法确认")
                    self.assert_package_report(output, "保留", ready, "i1 READY")
                    self.assertTrue(subject.is_dir())
                    self.assertTrue(ready.is_dir())
                    self.assertFalse(self.revoked.exists())

    def test_replayed_complete_reopen_history_stays_pending(self):
        subject = self.add_package("subject")
        other = self.add_package("other", group="smoke")
        self.sign_ready("other")
        reason = self.root / "reason"
        reason.write_text("继续修复\n", encoding="utf-8")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        clock = bin_dir / "date"
        clock.write_text(
            '#!/bin/sh\ncase "$1" in\n'
            "  +%Y%m%d%H%M) echo 202612110430 ;;\n"
            "  *) echo '2026-12-11 04:30:01' ;;\nesac\n",
            encoding="utf-8",
        )
        clock.chmod(0o755)
        log = self.campaign / "EVENTS.log"

        def reopen():
            line = self.sign_ready("subject")
            (line / "in").mkdir()
            self.run_core("reopen.sh", "subject", str(reason))
            (line / "IROUND").write_text("2\n", encoding="utf-8")
            (line / "review/i2-REVISE").touch()
            return line

        def core_shell(command):
            subprocess.run(
                ["bash", "-c", '. "$1"; ' + command, "bash", ROOT / "core/tools/env.sh"],
                env=dict(os.environ, LOOM_ROOT=str(self.campaign), LOOM_CORE=str(ROOT / "core"),
                         LOOM_ADAPTER=str(ROOT / "adapters" / CLASS), LOOM_DOCS=str(ROOT / "docs"),
                         LOOM_PY=sys.executable, LOOM_VENV=""),
                check=True, capture_output=True, timeout=20,
            )

        def start(line):
            prompt = line / "in/i3.txt"
            self.assertTrue(prompt.is_file())
            (line / "STATE").write_text(
                f"RUNNING i3 author 2026-12-11 04:30:01 prompt={prompt}\n", encoding="utf-8",
            )
            core_shell('loom_event "subject AUTHOR-START i3"')

        def snapshot(line):
            return {file.relative_to(line): file.read_bytes() for file in line.rglob("*") if file.is_file()}

        with patch.dict(os.environ, {"PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]}):
            old_line = reopen()
            self.run_core("settle_verdict.sh", "subject", "i", "2", "0")
            self.assert_package_report(self.sync(code=1), "移出", subject, "audited=REVISE")
            start(old_line)
            old_files = snapshot(old_line)
            old_events = log.read_bytes()
            self.assertIn(b"subject VERDICT i2 REVISE rc=0", old_events)
            old_line.rename(self.root / "archive")
            new_line = reopen()
            # Reproduce the effects of settlement before the STATE and VERDICT writes.
            core_shell('"$LOOM_PY" "$CODE/tools/compose_round.py" subject i 2')
            start(new_line)

        self.assertEqual(old_files, snapshot(new_line))
        self.assertEqual(log.read_bytes().count(b"subject VERDICT i2 REVISE rc=0"), 1)
        for restored in (False, True):
            with self.subTest(restored=restored):
                if restored:
                    log.write_bytes(old_events)
                    self.assertEqual(log.read_bytes(), old_events)
                for options in ((), ("--apply",)):
                    output = self.sync(*options)
                    self.assert_package_report(output, "待核对", subject, "无法确认")
                    self.assert_package_report(output, "保留", other, "i1 READY")
                    self.assertTrue(subject.is_dir())
                    self.assertTrue(other.is_dir())
                    self.assertFalse(self.revoked.exists())

    def test_reissued_ready_breaks_earlier_withdrawal(self):
        package = self.add_package("subject")
        self.sign_ready("subject")
        self.revoke("subject")
        line = self.sign_ready("subject", round_number=2)
        (line / "READY").unlink()
        (line / "IROUND").write_text("3\n", encoding="utf-8")
        (line / "review/i3-REVISE").touch()
        (line / "STATE").write_text("RUNNING i4 author\n", encoding="utf-8")
        self.assert_pending_in_both_modes(package, "无法确认")

    def test_insufficient_current_line_records(self):
        package = self.add_package("subject")
        for case, reason in (
            ("missing round", "缺少当前轮次"),
            ("missing ready marker", "缺少当前轮次"),
            ("unreadable state", "无法读取"),
            ("empty state", "无法确认"),
            ("stale revise", "无法确认"),
            ("no verdict", "无法确认"),
        ):
            with self.subTest(case=case):
                line = self.sign_ready("subject")
                state = line / "STATE"
                if case == "missing round":
                    (line / "IROUND").unlink()
                elif case == "missing ready marker":
                    (line / "review/i1-READY").unlink()
                elif case == "unreadable state":
                    state.unlink()
                    state.mkdir()
                elif case == "empty state":
                    state.write_text("", encoding="utf-8")
                elif case == "stale revise":
                    state.write_text("IDONE i2 audited=REVISE\n", encoding="utf-8")
                else:
                    state.write_text("IDONE i1 audited=NOVERDICT\n", encoding="utf-8")
                self.assert_pending_in_both_modes(package, reason)
                shutil.rmtree(line)


class CurrentVerdictsTest(AcceptSyncTest):
    def test_restored_source_moves_only_current_revise(self):
        # Put the unresolved package first in scan order.
        pending = self.add_package("absent")
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        self.sign_ready("subject")
        self.sign_ready("other")
        self.revoke("subject")

        offline = self.root / "offline-volume"
        self.volume.rename(offline)
        self.volume.mkdir()
        output = self.sync("--apply", use_env=True)
        for package in (pending, subject, ready):
            self.assert_package_report(output, "待核对", package, "来源缺失或缺少")
            self.assertTrue(package.is_dir())
        self.assertFalse(self.revoked.exists())

        self.volume.rmdir()
        offline.rename(self.volume)
        for options, code in (((), 1), (("--apply",), 0)):
            output = self.sync(*options, code=code, use_env=True)
            self.assert_package_report(output, "移出", subject, "audited=REVISE")
            self.assert_package_report(output, "保留", ready, "i1 READY")
            self.assert_package_report(output, "待核对", pending, "来源缺失或缺少")
            self.assertIn("1 道在批次里（线当前 READY），1 道待核对，1 道该移出", output)
            self.assertTrue(ready.is_dir())
            self.assertTrue(pending.is_dir())
            self.assertEqual(subject.is_dir(), not options)
            if options:
                self.assertEqual(list(self.revoked.iterdir()), [self.revoked / subject.name])
                moved_payload = self.revoked / subject.name / "payload"
                self.assertEqual(moved_payload.read_text(encoding="utf-8"), "subject")
            else:
                self.assertFalse(self.revoked.exists())

    def test_withdrawn_package_is_removed_during_next_author_round(self):
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        line = self.sign_ready("subject")
        self.sign_ready("other")
        self.revoke("subject")

        review = line / "review"
        ready_marker = review / "i1-READY"
        revise_marker = review / "i1-REVISE"
        revoked_marker = review / "i1-READY-revoked"
        self.assertTrue(revise_marker.is_file())
        self.assertTrue(revoked_marker.is_file())
        self.assertFalse(ready_marker.exists())
        self.assertEqual((line / "IROUND").read_text(encoding="utf-8").strip(), "1")
        prompt = line / "in/i2.txt"
        self.assertTrue(prompt.is_file())
        for state in ("RUNNING i2 author", "FAILED i2 rc=1 no-report"):
            with self.subTest(state=state):
                (line / "STATE").write_text(
                    f"{state} 2026-12-11 01:00:00 prompt={prompt}\n", encoding="utf-8",
                )
                preview = self.sync(code=1)
                self.assert_package_report(preview, "移出", subject, "i1 REVISE（协调方撤回 READY")
                self.assert_package_report(preview, "保留", ready, "i1 READY")
                self.assertTrue(subject.is_dir())
                self.assertTrue(ready.is_dir())
                self.assertFalse(self.revoked.exists())

                applied = self.sync("--apply")
                self.assert_package_report(applied, "移出", subject, "i1 REVISE（协调方撤回 READY")
                self.assert_package_report(applied, "保留", ready, "i1 READY")
                self.assertFalse(subject.exists())
                self.assertTrue(ready.is_dir())
                moved = self.revoked / subject.name
                self.assertEqual(list(self.revoked.iterdir()), [moved])
                self.assertEqual((moved / "payload").read_text(encoding="utf-8"), "subject")
                moved.rename(subject)
                self.revoked.rmdir()

    def test_withdrawn_package_can_be_checked_in_search_only_review(self):
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        line = self.sign_ready("subject")
        self.sign_ready("other")
        self.revoke("subject")
        (line / "STATE").write_text("RUNNING i2 author\n", encoding="utf-8")
        review = line / "review"
        review.chmod(0o111)
        self.addCleanup(review.chmod, 0o755)

        if os.geteuid() != 0:
            with self.assertRaises(PermissionError):
                os.listdir(review)
        self.assertTrue((review / "i1-REVISE").is_file())
        self.assertTrue((review / "i1-READY-revoked").is_file())
        with self.assertRaises(FileNotFoundError):
            (review / "i1-READY").lstat()

        preview = self.sync(code=1)
        self.assert_package_report(preview, "移出", subject, "i1 REVISE")
        self.assert_package_report(preview, "保留", ready, "i1 READY")
        self.assertTrue(subject.is_dir())
        self.assertTrue(ready.is_dir())
        self.assertFalse(self.revoked.exists())

        applied = self.sync("--apply")
        self.assert_package_report(applied, "移出", subject, "i1 REVISE")
        self.assert_package_report(applied, "保留", ready, "i1 READY")
        self.assertFalse(subject.exists())
        self.assertTrue(ready.is_dir())
        self.assertEqual(list(self.revoked.iterdir()), [self.revoked / subject.name])
        self.assertTrue((self.revoked / subject.name / "payload").is_file())

    def test_second_revise_still_applies_after_next_author_round_starts(self):
        subject = self.add_package("subject")
        ready = self.add_package("other", group="smoke")
        line = self.sign_ready("subject")
        self.sign_ready("other")
        self.revoke("subject")
        (line / "IROUND").write_text("2\n", encoding="utf-8")
        (line / "review/i2-REVISE").touch()
        with patch.dict(os.environ, {"TZ": "HST10"}):
            self.run_core("settle_verdict.sh", "subject", "i", "2", "0")

        state = line / "STATE"
        self.assertEqual(state.read_text(encoding="utf-8").split()[:3], ["IDONE", "i2", "audited=REVISE"])
        self.assertIn(b"subject VERDICT i2 REVISE", (self.campaign / "EVENTS.log").read_bytes())
        self.assertTrue((line / "review/i1-READY-revoked").is_file())
        self.assertFalse((line / "review/i2-READY-revoked").exists())
        prompt = line / "in/i3.txt"
        self.assertTrue(prompt.is_file())
        self.assert_package_report(self.sync(code=1), "移出", subject, "audited=REVISE")
        state.write_text(f"RUNNING i3 author prompt={prompt}\n", encoding="utf-8")

        control = self.sync(code=1)
        self.assert_package_report(control, "移出", subject, "i2 REVISE 标记")
        subprocess.run(
            ["bash", "-c", '. "$1"; loom_event "$2"', "bash", ROOT / "core/tools/env.sh",
             "subject AUTHOR-START i3"],
            env=dict(os.environ, LOOM_ROOT=str(self.campaign), LOOM_ADAPTER=str(ROOT / "adapters" / CLASS)),
            check=True, capture_output=True, timeout=10,
        )
        events = (self.campaign / "EVENTS.log").read_bytes().splitlines()
        self.assertTrue(events[-2].endswith(b"subject VERDICT i2 REVISE rc=0"))
        self.assertTrue(events[-1].endswith(b"subject AUTHOR-START i3"))

        review = line / "review"
        review.chmod(0o111)
        self.addCleanup(review.chmod, 0o755)
        if os.geteuid() != 0:
            with self.assertRaises(PermissionError):
                os.listdir(review)
        for options, code in (((), 1), (("--apply",), 0)):
            with patch.dict(os.environ, {"TZ": "UTC0"}):
                output = self.sync(*options, code=code)
            self.assert_package_report(output, "移出", subject, "i2 REVISE")
            self.assert_package_report(output, "保留", ready, "i1 READY")
            self.assertTrue(ready.is_dir())
            self.assertEqual(subject.is_dir(), not options)
            if options:
                self.assertEqual(list(self.revoked.iterdir()), [self.revoked / subject.name])
                self.assertTrue((self.revoked / subject.name / "payload").is_file())
            else:
                self.assertFalse(self.revoked.exists())

    def test_restored_source_keeps_reissued_ready_despite_old_withdrawal(self):
        package = self.add_package("subject")
        self.sign_ready("subject")
        events = self.revoke("subject")
        self.sign_ready("subject", round_number=2)
        self.assertEqual((self.campaign / "EVENTS.log").read_bytes(), events)

        offline = self.root / "offline-volume"
        self.volume.rename(offline)
        output = self.sync("--apply")
        self.assert_package_report(output, "待核对", package, "来源缺失或缺少")
        self.assertTrue(package.is_dir())
        self.assertFalse(self.revoked.exists())

        offline.rename(self.volume)
        for options in ((), ("--apply",)):
            output = self.sync(*options)
            self.assert_package_report(output, "保留", package, "i2 READY")
            self.assertTrue(package.is_dir())
            self.assertFalse(self.revoked.exists())
