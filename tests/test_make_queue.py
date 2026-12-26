"""Exercise the queue generator through its command-line entry point."""

import io
import itertools
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "core/tools/make_queue.py"


def write_evidence(root, repo, revision, command, commit=None, *, url=None, timestamp=0):
    archive = Path("superset", repo, revision, "records", "evidence-bundle.tar.gz")
    destination = root / archive
    destination.parent.mkdir(parents=True)
    contract = {"probes": [{"command": command.split()}]}
    if commit is not None:
        contract["repo"] = {"commit": commit}
    if url is not None:
        contract.setdefault("repo", {})["url"] = url
    content = json.dumps(contract).encode()
    with tarfile.open(destination, "w:gz") as bundle:
        member = tarfile.TarInfo("contracts/spec.json")
        member.size = len(content)
        bundle.addfile(member, io.BytesIO(content))
    os.utime(destination, (timestamp, timestamp))
    return archive.as_posix()


def generate_queue(root, inventory):
    (root / "pb200_inventory.json").write_text(json.dumps(inventory))
    return subprocess.check_output(
        [sys.executable, str(SCRIPT)],
        env={**os.environ, "P": str(root)},
        text=True,
        timeout=15,
    )


def data_rows(output):
    rows = {}
    for line in output.splitlines():
        repo, _, comment = line.partition("#")
        repo = repo.strip()
        if repo:
            if repo in rows:
                raise AssertionError(f"Duplicate queue entry for {repo}")
            rows[repo] = comment.strip()
    return rows


class MakeQueueTests(unittest.TestCase):
    def test_representative_revision_and_repository_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            strong = write_evidence(root, "sample__runner", "z-old", "go build && ./runner --help", "ab" * 20)
            write_evidence(root, "sample__runner", "a-new", "cargo test", "cd" * 20, timestamp=10)
            write_evidence(root, "sample__worker", "z", "make test", "ef" * 20)
            first = write_evidence(root, "sample__worker", "a", "cmake --build .", "01" * 20)
            unknown = write_evidence(root, "sample__unknown", "single", "python3 probe.py")
            for repo in ("sample__beta", "sample__alpha", "sample__large"):
                write_evidence(root, repo, "single", "cargo test")
            write_evidence(root, "sample__plugin", "single", "go build && ./plugin --help")

            inventory = [
                {"repo": "sample__worker", "score": 80, "bytes": 1_000_000_000},
                {"repo": "sample__alpha", "score": 90, "bytes": 2_000_000_000},
                {"repo": "sample__beta", "score": 90, "bytes": 2_000_000_000},
                {"repo": "sample__large", "score": 90, "bytes": 3_000_000_000},
                {"repo": "sample__runner", "score": 10, "bytes": 4_000_000_000},
                {"repo": "sample__plugin", "score": 99, "bytes": 1_000_000_000},
            ]
            output = generate_queue(root, inventory)
            self.assertEqual(generate_queue(root, inventory), output)

            rows = data_rows(output)
            self.assertEqual(list(rows), [
                "sample__runner", "sample__alpha", "sample__beta", "sample__large",
                "sample__worker", "sample__unknown", "sample__plugin",
            ])
            self.assertEqual(rows["sample__runner"].split()[:4], ["A", "go", "4.0GB", "env10"])
            self.assertIn(f"archive={json.dumps(strong)}", rows["sample__runner"])
            self.assertIn("commit=" + json.dumps("ab" * 20), rows["sample__runner"])
            self.assertEqual(rows["sample__worker"].split()[:4], ["B", "cmake", "1.0GB", "env80"])
            self.assertIn(f"archive={json.dumps(first)}", rows["sample__worker"])
            self.assertIn("commit=" + json.dumps("01" * 20), rows["sample__worker"])
            self.assertEqual(rows["sample__unknown"].split()[:2], ["C", "?"])
            self.assertIn(f"archive={json.dumps(unknown)}", rows["sample__unknown"])
            self.assertNotIn("commit=", rows["sample__unknown"])
            self.assertEqual(rows["sample__plugin"].split()[:2], ["D", "go"])

    def test_queue_preserves_non_utf8_archive_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pb200_inventory.json").write_text("[]")
            repo = "sample__runner"
            commit = "a" * 40
            archive = write_evidence(root, repo, os.fsdecode(b"a-\xff"), "cargo test", commit)
            write_evidence(root, repo, "z-normal", "cargo test", "b" * 40)

            for errors in ("surrogateescape", "strict"):
                with self.subTest(errors=errors):
                    env = {
                        **os.environ, "P": str(root), "PYTHONUTF8": "1",
                        "PYTHONIOENCODING": f"utf-8:{errors}",
                    }
                    data = subprocess.check_output([sys.executable, str(SCRIPT)], env=env, timeout=15)
                    (root / "queue.txt").write_bytes(data)
                    started = subprocess.check_output(
                        [sys.executable, str(SCRIPT.with_name("startq.py")), "--dry-run"],
                        env=env, encoding="utf-8", timeout=15,
                    )
                    self.assertEqual(
                        [line.strip() for line in started.splitlines() if "would start" in line],
                        [f"would start {repo}"],
                    )

                    rows = data_rows(data.decode("utf-8"))
                    self.assertEqual(list(rows), [repo])
                    provenance = rows[repo].split("archive=", 1)[1]
                    source, end = json.JSONDecoder().raw_decode(provenance)
                    self.assertEqual(os.fsencode(source), os.fsencode(archive))
                    self.assertEqual(provenance[end:].strip(), f"commit={json.dumps(commit)}")

    def test_scans_the_literal_run_root(self):
        for root_name, sibling_name in (("run?", "run1"), ("run*", "run2"), ("run[3]", "run3")):
            with self.subTest(root=root_name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / root_name
                sibling = root.with_name(sibling_name)
                commit = "a" * 40
                local = write_evidence(root, "sample__local", "one", "cargo test", commit)
                output = generate_queue(root, [])
                self.assertIn("1 个输入修订，1 个唯一仓库", output.splitlines()[0])
                rows = data_rows(output)
                self.assertEqual(list(rows), ["sample__local"])
                self.assertIn(f"archive={json.dumps(local)} commit={json.dumps(commit)}", rows["sample__local"])

                write_evidence(sibling, "sample__alpha", "one", "cargo test", "b" * 40)
                write_evidence(sibling, "sample__beta", "one", "cargo test", "c" * 40)
                self.assertEqual(generate_queue(root, []), output)

    def test_neighbor_revision_cannot_represent_local_repo(self):
        repo = "sample__runner"
        for neighbor_probe in ("cargo test", "go build && ./runner --help"):
            with self.subTest(neighbor_probe=neighbor_probe), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "run?"
                commit = "a" * 40
                local = write_evidence(root, repo, "one", "cargo test", commit)
                write_evidence(root.with_name("run1"), repo, "two", neighbor_probe, "b" * 40)

                output = generate_queue(root, [])
                rows = data_rows(output)
                self.assertEqual(list(rows), [repo])
                self.assertEqual(rows[repo].split()[:2], ["B", "rust"])
                self.assertIn(f"archive={json.dumps(local)} commit={json.dumps(commit)}", rows[repo])
                self.assertIn("1 个输入修订，1 个唯一仓库", output.splitlines()[0])

    def test_brief_distinguishes_non_utf8_and_literal_escape_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = "sample__runner"
            env = {
                **os.environ, "P": str(root), "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8:strict",
            }
            fields = []
            images = []
            for revision in (os.fsdecode(b"run-\xff"), r"run-\udcff"):
                image = root / "superset" / repo / revision / "images" / "sha256-test" / "image.tar.gz"
                image.parent.mkdir(parents=True)
                image.write_bytes(os.fsencode(revision))
                brief = subprocess.check_output(
                    [sys.executable, str(SCRIPT.with_name("make_brief.py")), repo, repo],
                    env=env, encoding="utf-8", timeout=15,
                )
                image_row = next(row for row in brief.splitlines() if row.startswith("| 超集镜像归档 |"))
                fields.append(image_row.split("`")[1])
                images.append(image)
                image.unlink()

            self.assertNotEqual(*fields)
            for field, image in zip(fields, images):
                self.assertEqual(os.fsencode(json.loads(field)), os.fsencode(image))

    def test_startq_tracks_opened_line_under_literal_run_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "run[3]"
            repositories = {
                "sample__alpha": "https://github.com/sample/alpha",
                "sample__beta": "https://github.com/sample/beta",
            }
            commit = "a" * 40
            image_paths = {}
            for repo, url in repositories.items():
                revision = os.fsdecode(b"r-\xff") if repo == "sample__alpha" else "one"
                archive = write_evidence(root, repo, revision, "cargo test", commit, url=url)
                image = root / Path(archive).parents[1] / "images" / "sha256-test" / "image.tar.gz"
                image.parent.mkdir(parents=True)
                image.write_bytes(b"fixture")
                image_paths[repo] = image
            (root / "queue.txt").write_text(generate_queue(root, []))
            core = SCRIPT.parents[1]
            env = {
                **os.environ, "P": str(root), "LOOM_ROOT": str(root), "CODE": str(core),
                "LOOM_CORE": str(core), "LOOM_PY": sys.executable,
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8:strict",
                "LOOM_ADAPTER": str(core.parent / "adapters/01-bugfix"),
            }
            log = root / "startq.log"
            cmd = [sys.executable, "-u", str(SCRIPT.with_name("startq.py")), "--lines", "1", "--poll", "1"]
            with log.open("w") as output, subprocess.Popen(
                cmd, env=env, stdout=output, stderr=subprocess.STDOUT,
            ) as scheduler:
                try:
                    for stopped, (repo, url) in enumerate(repositories.items()):
                        queued = len(repositories) - stopped - 1
                        expected = f"active=1 done=0 stopped={stopped} queue_left={queued}"
                        deadline = time.monotonic() + 15
                        while time.monotonic() < deadline:
                            status = log.read_text()
                            self.assertNotIn("already exists", status)
                            if expected in status:
                                break
                            self.assertIsNone(scheduler.poll(), status)
                            time.sleep(0.05)
                        else:
                            self.fail(log.read_text())

                        line = root / "lines" / repo
                        self.assertTrue((line / "STATE").exists(), status)
                        self.assertTrue((line / "STATE").read_text().startswith("NEW "))
                        prompt = line / "in" / "d1.txt"
                        self.assertTrue(prompt.is_file())
                        for waiting in list(repositories)[stopped + 1:]:
                            self.assertFalse((root / "lines" / waiting).exists())
                        brief = (line / "BRIEF.md").read_text(encoding="utf-8")
                        image_row = next(row for row in brief.splitlines() if row.startswith("| 超集镜像归档 |"))
                        displayed_image = json.loads(image_row.split("`")[1])
                        self.assertEqual(os.fsencode(displayed_image), os.fsencode(image_paths[repo]))
                        self.assertIn(f"| 上游 | {url} @ `{commit}` |", brief)
                        self.assertIn(f"| 建议 instance_id | `{repo}.{commit[:7]}`", brief)
                        (line / ".retired").touch()
                        (line / "review" / "d1-ABANDON").touch()

                    self.assertEqual(scheduler.wait(timeout=15), 0, log.read_text())
                    status = log.read_text()
                    self.assertIn("active=0 done=0 stopped=2 queue_left=0", status)
                    for repo in repositories:
                        self.assertEqual(status.count(f"start {repo}:"), 1)
                finally:
                    if scheduler.poll() is None:
                        scheduler.kill()

    def poll_once(self, script, *args, **overrides):
        core = SCRIPT.parents[1]
        with patch.object(sys, "argv", [script, *args]):
            main = runpy.run_path(str(core / "tools" / script))["main"]
            with patch.dict(main.__globals__, overrides):
                with patch.object(time, "sleep", side_effect=InterruptedError("end of poll")):
                    with self.assertRaisesRegex(InterruptedError, "end of poll"):
                        main()

    def open_literal_line(self, root, with_neighbor):
        repo = "sample__runner"
        url = "https://github.com/sample/runner"
        commit = "a" * 40
        archive = write_evidence(root, repo, "one", "cargo test", commit, url=url)
        if with_neighbor:
            neighbor = root.with_name("run3")
            write_evidence(neighbor, repo, "two", "go build && ./runner --help", "b" * 40)
            other = neighbor / "lines" / repo
            (other / "in").mkdir(parents=True)
            (other / "STATE").write_text("NEW\n")
            (other / "in" / "d1.txt").write_text("neighbor\n")

        queue = generate_queue(root, [])
        self.assertIn("1 个输入修订，1 个唯一仓库", queue.splitlines()[0])
        rows = data_rows(queue)
        self.assertEqual(list(rows), [repo])
        self.assertIn(f"archive={json.dumps(archive)} commit={json.dumps(commit)}", rows[repo])
        (root / "queue.txt").write_text(queue)
        self.poll_once("startq.py", "--lines", "1")

        line = root / "lines" / repo
        self.assertTrue((line / "STATE").read_text().startswith("NEW "))
        self.assertIn(f"| 上游 | {url} @ `{commit}` |", (line / "BRIEF.md").read_text())
        self.assertTrue((line / "in" / "d1.txt").is_file())
        return line

    def dispatch_environment(self, root):
        core = SCRIPT.parents[1]
        return {
            "P": str(root), "LOOM_ROOT": str(root), "CODE": str(core),
            "LOOM_CORE": str(core), "LOOM_PY": sys.executable,
            "LOOM_ADAPTER": str(core.parent / "adapters/01-bugfix"),
            "DOCS": str(core.parent / "docs"),
        }

    def assert_literal_d1_dispatched(self, line):
        core = SCRIPT.parents[1]
        launch = Mock()
        self.poll_once("loomd.py", model_up=lambda: True, launch=launch)
        launch.assert_called_once_with(
            str(line), "d1",
            [str(core / "tools/cand_round.sh"), line.name, str(line / "in/d1.txt")],
        )

    def test_default_dispatch_under_literal_run_root(self):
        for with_neighbor in (False, True):
            with self.subTest(with_neighbor=with_neighbor), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "run[3]"
                with patch.dict(os.environ, self.dispatch_environment(root)):
                    line = self.open_literal_line(root, with_neighbor)
                    self.assert_literal_d1_dispatched(line)

    def test_default_poll_composes_local_evidence_under_literal_run_root(self):
        for settled, with_neighbor in itertools.product((False, True), repeat=2):
            with self.subTest(settled=settled, with_neighbor=with_neighbor), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "run[3]"
                with patch.dict(os.environ, self.dispatch_environment(root)):
                    line = self.open_literal_line(root, with_neighbor)
                    self.assert_literal_d1_dispatched(line)
                    (line / "ROUND").write_text("1\n")
                    (line / "review/d1-CONVERGED").touch()

                    sources = [(line, "LOCAL", "FAIL")]
                    if with_neighbor:
                        other = root.with_name("run3") / "lines" / line.name
                        (other / "STATE").write_text("STOP\n")
                        sources.append((other, "NEIGHBOR", "PASS"))
                    for source, label, result in sources:
                        gates = source / "gates"
                        gates.mkdir(exist_ok=True)
                        (gates / "d1-check.txt").write_text(f"OVERALL {result} {label}_TEXT\n")
                        (gates / "d1-independent.json").write_text(json.dumps({"marker": f"{label}_JSON"}))
                        snapshot = source / "snap/d1"
                        snapshot.mkdir(parents=True)
                        (snapshot / f"{label}_SNAP").touch()

                    prompt_path = line / "in/i1.txt"
                    if settled:
                        subprocess.run(
                            ["bash", str(SCRIPT.with_name("settle_verdict.sh")), line.name, "d", "1", "0"],
                            check=True, capture_output=True, timeout=15,
                        )
                        self.assertTrue(prompt_path.is_file())
                    else:
                        (line / "STATE").write_text("DONE d1 reviewed=CONVERGED\n")
                        self.poll_once("loomd.py", model_up=lambda: True, launch=Mock())
                        self.assertTrue(prompt_path.is_file())

                    launch = Mock()
                    self.poll_once("loomd.py", model_up=lambda: True, launch=launch)
                    launch.assert_called_once_with(
                        str(line), "impl-i1",
                        [str(SCRIPT.with_name("impl_round.sh")), line.name, str(prompt_path)],
                    )
                    prompt = prompt_path.read_text()
                    self.assertIn("## 你这个角色的提示词", prompt)
                    self.assertNotIn("**和上一轮一字未变**", prompt)
                    for artifact in ("TEXT", "JSON", "SNAP"):
                        self.assertTrue(f"LOCAL_{artifact}" in prompt, f"missing local {artifact}")
                        self.assertFalse(f"NEIGHBOR_{artifact}" in prompt, f"foreign {artifact}")
                    gate_heading = next(row for row in prompt.splitlines() if row.startswith("## 闸门 d1-check.txt"))
                    gate_reference = gate_heading.split("`")[1]
                    self.assertEqual((line / "work" / gate_reference).resolve(), line / "gates/d1-check.txt")

                    # A later poll leaves a corrected or coordinator-written input alone.
                    for expected in (prompt, "# 手写实现输入\n"):
                        prompt_path.write_text(expected)
                        self.poll_once("loomd.py", model_up=lambda: True, launch=Mock())
                        self.assertTrue(prompt_path.read_text() == expected)

    def test_counts_matched_archives_and_queue_rows_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = [{"repo": "sample__runner"}, {"repo": "sample__inventory_only"}]
            empty = generate_queue(root, inventory)
            self.assertIn("0 个输入修订，0 个唯一仓库", empty.splitlines()[0])
            self.assertEqual(len(data_rows(empty)), 0)

            write_evidence(root, "sample__runner", "one", "cargo test")
            write_evidence(root, "sample__runner", "two", "python3 probe.py")
            output = generate_queue(root, inventory)
            self.assertIn("2 个输入修订，1 个唯一仓库", output.splitlines()[0])
            self.assertEqual(list(data_rows(output)), ["sample__runner"])


if __name__ == "__main__":
    unittest.main()
