"""Exercise the real delivery and harvest entry points with a local gate double."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import shutil
import signal
from pathlib import Path
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[1]
DELIVER = ROOT / "core/tools/deliver.sh"
HARVESTD = ROOT / "core/tools/harvestd.sh"
HARVEST_READY = ROOT / "tools/harvest_ready.sh"
NAME = "example__artifact"
NEW_NAME = "example__artifact-v2"
ACCEPTANCE = "# 验收记录 · fixture\n\n## 自己验一遍\n\n```bash\ncheck-package .\n```\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def file_contents(root):
    return {path.relative_to(root): path.read_bytes()
            for path in root.rglob("*") if path.is_file()}


def checksums(root):
    return "".join(f"{hashlib.sha256(data).hexdigest()}  ./{path}\n"
                   for path, data in sorted(file_contents(root).items()))


def seed_freeze(root, record="engine"):
    write(root / "payload", "the original")
    if record == "payload":
        write(root / "README.md", "# Legacy export\n")
        return
    write(root / "SHA256SUMS", checksums(root))
    text = {
        "engine": ACCEPTANCE,
        "plain": "验收完成\n",
        "program-rebuild": "# 验收说明 · fixture\n\n- 判分口径:我们自己算分 示例。\n\n",
    }[record]
    write(root / "ACCEPTANCE.md", text)

def seed_incomplete(root, pkg, state):
    if state == "empty":
        root.mkdir(parents=True)
        return
    partial_layouts = {
        "payload-only": ("environment/IMAGE.json", "{}"),
        "program-tasks-only": (f"tasks/{NAME}/task.yaml", "instruction: Example"),
        "license-only": ("LICENSE.md", "Example license"),
        "blobs-only": ("blobs/example", "placeholder"),
        "images-only": ("images/example", "placeholder"),
        "runs-only": ("runs/example", "placeholder"),
        "gates-only": ("gates/example", "placeholder"),
        "arms-only": ("arms/example.sh", "placeholder"),
        "records-only": ("records/example.json", "{}"),
    }
    if state in partial_layouts:
        path, text = partial_layouts[state]
        write(root / path, text)
        return
    if state == "readme-only":
        write(root / "README.md", (pkg / "README.md").read_text())
        return
    shutil.copytree(pkg, root)
    if state == "copied":
        return
    if state in ("empty-checksum", "acceptance-only"):
        write(root / "SHA256SUMS", "")
    else:
        write(root / "SHA256SUMS", checksums(root))
    acceptance = {
        "acceptance-only": ACCEPTANCE,
        "empty-acceptance": "",
        "title-only": "# 验收记录 · example__artifact\n\n",
        "program-title-only": "# 验收说明 · fixture\n\n",
    }
    if state in acceptance:
        write(root / "ACCEPTANCE.md", acceptance[state])


def run(script, *args, env):
    return subprocess.run(
        ["bash", script, *args], env=env, capture_output=True, text=True, timeout=30
    )


@pytest.fixture
def campaign(tmp_path):
    lanes = tmp_path / "lanes"
    lane = lanes / "01-fixture"
    line = lane / "lines/line-id"
    pkg = line / "work/out/pkg"
    core = tmp_path / "core"
    calls = tmp_path / "gate-calls"
    write(lane / "loom.env", f"LOOM_PY={sys.executable}\n")
    write(line / "STATE", "HDONE h1 harbor=OK\n")
    write(line / "IROUND", "3\n")
    write(line / "review/i3-READY", "")
    write(line / "harbor/OK", "fp=123\n")
    write(pkg / "task.toml", "name = 'unrelated'\n[task]\nname = 'example/artifact'\n")
    write(pkg / "environment/IMAGE.json", "{}")
    write(pkg / "README.md", "# Example artifact\n")
    write(core / "tools/pkg_fp.sh", "echo 123\n")
    write(core / "tools/run_gates.sh", 'echo "$2" >> "$GATE_CALLS"\necho check=PASS\n')
    (core / "tools/deliver.sh").symlink_to(DELIVER)

    env = dict(
        os.environ,
        LOOM_LANES=str(lanes),
        LOOM_ROOT=str(lane),
        LOOM_CORE=str(core),
        LOOM_ADAPTER=str(tmp_path),
        LOOM_SKIP_HARBOR="0",
        LOOM_BLIND_SOLVE="0",
        LOOM_DELIVER_NO_GATE="0",
        GATE_CALLS=str(calls),
    )
    return lanes, lane, line, pkg, calls, env


@pytest.mark.parametrize("record", ["engine", "payload", "plain"])
@pytest.mark.parametrize("explicit_root", [False, True])
@pytest.mark.parametrize("other_category", [False, True])
def test_existing_other_batch_skips_before_the_gate(campaign, record, explicit_root, other_category):
    lanes, lane, line, pkg, calls, env = campaign
    original_lane = lanes / "02-other" if other_category else lane
    original = original_lane / "delivery/.original" / NAME
    direct_env = env.copy()
    if not explicit_root:
        direct_env.pop("LOOM_LANES")
    seed_freeze(original, record)
    snapshot = file_contents(original)
    original_mtime = original.stat().st_mtime_ns

    result = run(DELIVER, pkg, "another", env=direct_env)
    assert result.returncode == 2, result.stdout + result.stderr
    assert str(original) in result.stdout

    daemon_env = {key: value for key, value in env.items() if key != "LOOM_LANES"}
    preview = run(HARVESTD, lanes, "another", "--dry-run", env=daemon_env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(original) in preview.stdout
    assert "会收：" not in preview.stdout

    harvested = run(HARVESTD, lanes, "another", "--once", env=daemon_env)
    assert harvested.returncode == 0, harvested.stdout + harvested.stderr
    assert str(original) in (lanes / "harvestd.log").read_text()

    write(line / "STATE", "IDONE i3 audited=READY\n")
    preview = run(HARVEST_READY, "--dry-run", "another", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(original) in preview.stdout
    assert "会交付：" not in preview.stdout

    assert not calls.exists()
    assert file_contents(original) == snapshot
    assert original.stat().st_mtime_ns == original_mtime
    assert not (lane / "delivery/another").exists()
    assert not (line / "DELIVERED").exists()
    assert not (line / ".harvest-tried").exists()
    assert not (lane / "EVENTS.log").exists()


def test_linked_category_uses_its_campaign_parent(campaign, tmp_path):
    lanes, lane, line, pkg, calls, env = campaign
    storage = lane.rename(tmp_path / "category-storage")
    lane.symlink_to(storage, target_is_directory=True)
    old = lanes / "02-other/delivery/first" / NAME
    seed_freeze(old)
    write(storage / "loom.env", f"LOOM_ROOT={storage}\nLOOM_PY={sys.executable}\n")
    env.pop("LOOM_LANES")

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(old) in preview.stdout
    assert "会收：" not in preview.stdout

    result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 2, result.stdout + result.stderr
    assert str(old) in result.stdout
    assert not calls.exists()
    assert not (storage / "delivery/second").exists()
    assert not (line / "DELIVERED").exists()
    assert (old / "ACCEPTANCE.md").read_text() == ACCEPTANCE


@pytest.mark.parametrize(("other_category", "last_command"), [(False, ""), (True, ""), (True, "false\n")])
def test_delivery_finds_frozen_copies_at_configured_storage(campaign, tmp_path, other_category, last_command):
    lanes, lane, line, pkg, calls, env = campaign
    storage = tmp_path / "storage"
    entry = lanes / "02-other" if other_category else lane
    write(entry / "loom.env", f"LOOM_ROOT={storage}\nLOOM_PY={sys.executable}\n{last_command}")
    original = storage / "delivery/first" / NAME
    seed_freeze(original)
    snapshot = file_contents(original)
    direct_env = {key: value for key, value in env.items() if key != "LOOM_LANES"}

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(original) in preview.stdout
    assert "会收：" not in preview.stdout

    result = run(DELIVER, pkg, "second", env=direct_env)
    assert result.returncode == 2, result.stdout + result.stderr
    assert str(original) in result.stdout

    harvested = run(HARVESTD, lanes, "second", "--once", env=env)
    assert harvested.returncode == 0, harvested.stdout + harvested.stderr
    assert str(original) in (lanes / "harvestd.log").read_text()

    write(line / "STATE", "IDONE i3 audited=READY\n")
    manual = run(HARVEST_READY, "--dry-run", "second", env=env)
    assert manual.returncode == 0, manual.stdout + manual.stderr
    assert str(original) in manual.stdout
    assert "会交付：" not in manual.stdout
    assert not calls.exists()
    assert not (lane / "delivery/second").exists()
    assert not (storage / "delivery/second").exists()
    assert not (line / "DELIVERED").exists()
    assert file_contents(original) == snapshot


@pytest.mark.parametrize("other_category", [False, True])
def test_storage_redirect_keeps_historical_entry_root(campaign, tmp_path, other_category):
    lanes, lane, line, pkg, calls, env = campaign
    entry = lanes / "02-other" if other_category else lane
    original = entry / "delivery/first" / NAME
    seed_freeze(original)
    snapshot = file_contents(original)
    storage = tmp_path / "new-storage"
    storage.mkdir()
    write(entry / "loom.env", f"LOOM_ROOT={storage}\nLOOM_PY={sys.executable}\n")
    direct_env = {key: value for key, value in env.items() if key != "LOOM_LANES"}

    direct = run(DELIVER, pkg, "second", env=direct_env)
    assert direct.returncode == 2, direct.stdout + direct.stderr
    assert str(original) in direct.stdout
    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(original) in preview.stdout
    assert "会收：" not in preview.stdout
    result = run(HARVESTD, lanes, "second", "--once", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert str(original) in (lanes / "harvestd.log").read_text()

    write(line / "STATE", "IDONE i3 audited=READY\n")
    manual = run(HARVEST_READY, "--dry-run", "second", env=env)
    assert manual.returncode == 0, manual.stdout + manual.stderr
    assert str(original) in manual.stdout
    assert "会交付：" not in manual.stdout

    assert not calls.exists()
    assert not (line / "DELIVERED").exists()
    assert not (lane / "delivery/second").exists()
    assert not (storage / "delivery/second").exists()
    assert file_contents(original) == snapshot


def test_standalone_redirect_checks_original_entry_root(campaign, tmp_path):
    _, lane, line, pkg, calls, env = campaign
    entry = lane.rename(tmp_path / "standalone")
    storage = tmp_path / "storage"
    storage.mkdir()
    pkg = entry / pkg.relative_to(lane)
    original = entry / "delivery/first" / NAME
    seed_freeze(original)
    write(entry / "loom.env", f"LOOM_ROOT={storage}\nLOOM_PY={sys.executable}\n")
    env.pop("LOOM_LANES")
    env["LOOM_ROOT"] = str(entry)

    result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 2, result.stdout + result.stderr
    assert str(original) in result.stdout
    assert not calls.exists()
    assert not (entry / line.relative_to(lane) / "DELIVERED").exists()
    assert not (storage / "delivery/second").exists()


@pytest.mark.parametrize("config_end", ["optional", "false"])
def test_unmatched_option_in_peer_config_does_not_block_delivery(campaign, tmp_path, config_end):
    lanes, lane, line, pkg, calls, env = campaign
    peer = lanes / "02-other"
    env.pop("OPTIONAL_LOCAL_SETTING", None)
    if config_end == "optional":
        config = '[ -n "${OPTIONAL_LOCAL_SETTING:-}" ] && export LOOM_ROOT="$OPTIONAL_LOCAL_SETTING"\n'
    else:
        storage = tmp_path / "other-storage"
        storage.mkdir()
        config = f"LOOM_ROOT={storage}\nfalse\n"
    write(peer / "loom.env", config)

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：01-fixture/line-id" in preview.stdout
    result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls.read_text().splitlines() == ["deliver"]
    assert (lane / "delivery/second" / NAME / "ACCEPTANCE.md").is_file()
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")


@pytest.mark.parametrize(("kind", "mode"), [
    (kind, mode)
    for kind in ("dangling-link", "dangling-link-without-python3", "directory")
    for mode in ("direct", "daemon", "backfill", "duplicate")
] + [
    ("dangling-link-broken-launcher", "daemon"),
    ("dangling-link-nonexecutable-launcher", "daemon"),
])
def test_nonfile_peer_profile_uses_default_root(campaign, kind, mode):
    lanes, lane, line, pkg, calls, env = campaign
    profile = lanes / "02-other/loom.env"
    profile.parent.mkdir()
    if kind == "directory":
        profile.mkdir()
    else:
        profile.symlink_to("pending-profile")
        removed = lanes.parent / "removed-venv/bin/python"
        if kind == "dangling-link":
            env["LOOM_PY"] = str(removed)
        elif kind.endswith("-launcher"):
            launcher = lanes.parent / "old-python"
            if kind == "dangling-link-broken-launcher":
                write(launcher, f"#!{removed}\n")
                launcher.chmod(0o755)
                # Bash versions differ on a missing shebang interpreter.
                # Check the kernel failure independently of shell translation.
                expected_error = FileNotFoundError
                expected_statuses = (126, 127)
            else:
                write(launcher, "#!/bin/bash\nexit 0\n")
                launcher.chmod(0o644)
                expected_error = PermissionError
                expected_statuses = (126,)
            env["LOOM_PY"] = str(launcher)
            with pytest.raises(expected_error):
                subprocess.run([str(launcher)], env=env, capture_output=True, timeout=30)
            invocation = subprocess.run(
                ["bash", "-c", 'exec "$1"', "bash", str(launcher)],
                env=env, capture_output=True, text=True, timeout=30,
            )
            assert invocation.returncode in expected_statuses, invocation.stderr
        else:
            bin_dir = lanes.parent / "bin"
            bin_dir.mkdir()
            tools = (
                "bash", "basename", "cat", "cp", "cut", "date", "dirname", "du",
                "find", "flock", "grep", "head", "ls", "mktemp", "mkdir", "mv",
                "readlink", "rm", "sed", "sha256sum", "sort", "stat", "tail",
                "timeout", "tr", "wc", "xargs",
            )
            for tool in tools:
                (bin_dir / tool).symlink_to(shutil.which(tool))
            env.update(PATH=str(bin_dir), LOOM_PY=sys.executable)
            assert Path(env["LOOM_PY"]).is_absolute()
            assert shutil.which("python3", path=env["PATH"]) is None
    target = lane / "delivery/second" / NAME
    if mode == "duplicate":
        original = profile.parent / "delivery/first" / NAME
        seed_freeze(original)
        snapshot = file_contents(original)

        preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
        assert preview.returncode == 0, preview.stdout + preview.stderr
        assert str(original) in preview.stdout
        assert "会收：" not in preview.stdout

        direct = run(DELIVER, pkg, "second", env=env)
        assert direct.returncode == 2, direct.stdout + direct.stderr
        assert str(original) in direct.stdout
        harvested = run(HARVESTD, lanes, "second", "--once", env=env)
        assert harvested.returncode == 0, harvested.stdout + harvested.stderr
        assert str(original) in (lanes / "harvestd.log").read_text()
        assert not calls.exists()
        assert not target.parent.exists()
        assert not (line / "DELIVERED").exists()
        assert file_contents(original) == snapshot
        return
    if mode == "backfill":
        seed_freeze(target)
        snapshot = file_contents(target)
        result = run(DELIVER, pkg, "second", env=env)
        assert result.returncode == 2, result.stdout + result.stderr
        assert not calls.exists()
        assert file_contents(target) == snapshot
    else:
        if mode == "daemon":
            preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
            assert preview.returncode == 0, preview.stdout + preview.stderr
            assert "会收：01-fixture/line-id" in preview.stdout
            assert not calls.exists()
            result = run(HARVESTD, lanes, "second", "--once", env=env)
        else:
            result = run(DELIVER, pkg, "second", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert calls.read_text().splitlines() == ["deliver"]
        assert (target / "SHA256SUMS").is_file()
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")


@pytest.mark.parametrize("invalid_at_start", [False, True])
def test_daemon_recovers_after_temporary_peer_config_error(campaign, tmp_path, invalid_at_start):
    lanes, lane, line, _, calls, env = campaign
    profile = lanes / "02-other/loom.env"
    ready_state = line / "STATE"
    saved_state = line / "saved-state"
    if invalid_at_start:
        write(profile, "if then\n")
    else:
        write(profile, "# Valid profile\n")
        ready_state.rename(saved_state)
    sleeps = tmp_path / "sleep-count"
    wrapper = tmp_path / "bin/sleep"
    write(
        wrapper,
        '#!/bin/bash\n'
        'set -eu\n'
        'count=$(cat "$SLEEPS" 2>/dev/null || echo 0)\n'
        'echo "$((count + 1))" > "$SLEEPS"\n'
        'if [ -f "$SAVED_STATE" ]; then\n'
        '  printf "if then\\n" > "$PROFILE"; mv "$SAVED_STATE" "$READY_STATE"\n'
        'elif [ "$(cat "$PROFILE")" = "if then" ]; then\n'
        '  printf "# Repaired profile\\n" > "$PROFILE"\n'
        'else\n'
        '  kill -TERM "$PPID"\n'
        'fi\n',
    )
    wrapper.chmod(0o755)
    env.update(PATH=f"{wrapper.parent}:{env['PATH']}", PROFILE=str(profile), SLEEPS=str(sleeps),
               SAVED_STATE=str(saved_state), READY_STATE=str(ready_state))

    result = run(HARVESTD, lanes, "second", env=env)
    assert result.returncode == -signal.SIGTERM, result.stdout + result.stderr
    assert sleeps.read_text().splitlines() == ["2" if invalid_at_start else "3"]
    assert "无法解析类别冻结根" in result.stderr
    assert "本轮扫描失败" in (lanes / "harvestd.log").read_text()
    assert calls.read_text().splitlines() == ["deliver"]
    assert (lane / "delivery/second" / NAME / "SHA256SUMS").is_file()
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")


@pytest.mark.skipif(os.geteuid() == 0, reason="requires unprivileged path lookup")
def test_inaccessible_peer_profile_link_stops_before_the_gate(campaign, tmp_path):
    lanes, lane, line, pkg, calls, env = campaign
    profile = lanes / "02-other/loom.env"
    profile.parent.mkdir()
    config = tmp_path / "private/peer.env"
    storage = tmp_path / "peer-storage"
    write(config, f"LOOM_ROOT={storage}\n")
    profile.symlink_to(config)
    original = storage / "delivery/first" / NAME
    seed_freeze(original)
    snapshot = file_contents(original)

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(original) in preview.stdout
    assert "会收：" not in preview.stdout

    config.parent.chmod(0o000)
    try:
        with pytest.raises(PermissionError):
            profile.stat()
        for result in (
            run(HARVESTD, lanes, "second", "--dry-run", env=env),
            run(HARVESTD, lanes, "second", "--once", env=env),
            run(DELIVER, pkg, "second", env=env),
        ):
            assert result.returncode != 0, result.stdout + result.stderr
            assert str(profile) in result.stderr
            assert "无法解析类别冻结根" in result.stderr
            assert "会收：" not in result.stdout
    finally:
        config.parent.chmod(0o700)

    assert not calls.exists()
    assert not (lane / "delivery/second").exists()
    assert not (line / "DELIVERED").exists()
    assert not (line / ".harvest-tried").exists()
    assert file_contents(original) == snapshot


@pytest.mark.skipif(os.geteuid() == 0, reason="requires unprivileged path lookup")
def test_direct_backfills_despite_inaccessible_peer_profile(campaign, tmp_path):
    lanes, lane, line, pkg, calls, env = campaign
    profile = lanes / "02-other/loom.env"
    profile.parent.mkdir()
    config = tmp_path / "private/peer.env"
    write(config, "# Peer profile\n")
    profile.symlink_to(config)
    original = lane / "delivery/second" / NAME
    seed_freeze(original)
    snapshot = file_contents(original)
    ledger = line / "DELIVERED"

    config.parent.chmod(0o000)
    try:
        with pytest.raises(PermissionError):
            profile.stat()
        for _ in range(2):
            result = run(DELIVER, pkg, "second", env=env)
            assert result.returncode == 2, result.stdout + result.stderr
            assert str(original) in result.stdout
            entries = ledger.read_text().splitlines()
            assert len(entries) == 1
            assert entries[0].startswith(f"i3 second {NAME} ")
            assert "补记" in entries[0]
    finally:
        config.parent.chmod(0o700)
    assert file_contents(original) == snapshot
    assert not calls.exists()


def test_invalid_peer_storage_config_is_reported(campaign):
    lanes, _, _, pkg, calls, env = campaign
    profile = lanes / "02-other/loom.env"
    write(profile, "if then\n")
    for result in (
        run(HARVESTD, lanes, "second", "--dry-run", env=env),
        run(HARVESTD, lanes, "second", "--once", env=env),
        run(DELIVER, pkg, "second", env=env),
    ):
        assert result.returncode != 0
        assert "无法解析类别冻结根" in result.stderr
        assert str(profile.parent) in result.stderr
    assert not calls.exists()


def test_daemon_backfills_original_batch_at_configured_storage(campaign, tmp_path):
    lanes, lane, line, _, calls, env = campaign
    storage = tmp_path / "storage"
    write(lane / "loom.env", f"LOOM_ROOT={storage}\nLOOM_PY={sys.executable}\n")
    original = storage / "delivery/first" / NAME
    seed_freeze(original)
    snapshot = file_contents(original)

    result = run(HARVESTD, lanes, "first", "--once", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (line / "DELIVERED").read_text().startswith(f"i3 first {NAME} ")
    assert not calls.exists()
    assert file_contents(original) == snapshot


@pytest.mark.parametrize(("root", "daemon"), [("campaign", False), ("category", False), ("category", True)])
def test_delivery_only_needs_read_access_to_root(campaign, root, daemon):
    lanes, lane, line, pkg, calls, env = campaign
    env.pop("LOOM_LANES")
    (lane / "delivery/second").mkdir(parents=True)
    write(lane / "EVENTS.log", "")
    readonly = lanes if root == "campaign" else lane
    prior_mode = readonly.stat().st_mode & 0o777
    prior_entries = set(readonly.iterdir())
    readonly.chmod(0o555)
    try:
        if os.geteuid() != 0:
            assert not os.access(readonly, os.W_OK)
        if daemon:
            result = run(HARVESTD, lanes, "second", "--once", env=env)
        else:
            result = run(DELIVER, pkg, "second", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert set(readonly.iterdir()) == prior_entries
    finally:
        readonly.chmod(prior_mode)

    assert calls.read_text().splitlines() == ["deliver"]
    assert (lane / "delivery/second" / NAME / "SHA256SUMS").stat().st_size > 0
    assert (lane / "delivery/second" / NAME / "ACCEPTANCE.md").stat().st_size > 0
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")


@pytest.mark.parametrize("record", ["engine", "payload", "plain"])
def test_new_names_pass_the_gate_and_record_the_actual_round(campaign, record):
    lanes, lane, line, pkg, calls, env = campaign
    original = lane / "delivery/first" / NAME
    if record == "engine":
        result = run(DELIVER, pkg, "first", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert (original / "SHA256SUMS").is_file()
        initial_calls = ["deliver"]
    else:
        seed_freeze(original, record)
        write(line / "DELIVERED", f"i3 first {NAME} 2026-01-01 00:00:00\n")
        initial_calls = []
    snapshot = file_contents(original)

    write(line / "IROUND", "4\n")
    write(line / "review/i4-READY", "")
    # Detach the first freeze's hard link before simulating an in-place edit.
    (pkg / "task.toml").unlink()
    write(pkg / "task.toml", "[task]\nname = 'example/artifact'\n")
    skipped = run(HARVESTD, lanes, "second", "--once", env=env)
    assert skipped.returncode == 0, skipped.stdout + skipped.stderr
    assert "已有冻结副本" in (lanes / "harvestd.log").read_text()
    assert not (line / ".harvest-tried").exists()
    assert (calls.read_text().splitlines() if calls.exists() else []) == initial_calls

    write(line / "IROUND", "5\n")
    write(line / "review/i5-READY", "")
    stamp = pkg.stat().st_mtime_ns
    write(pkg / "task.toml", "[task]\nname = 'example/artifact-v2'\n")
    assert pkg.stat().st_mtime_ns == stamp

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：01-fixture/line-id" in preview.stdout

    result = run(HARVESTD, lanes, "second", "--once", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (lane / "delivery/second" / NEW_NAME / "SHA256SUMS").is_file()
    assert calls.read_text().splitlines() == initial_calls + ["deliver"]
    assert file_contents(original) == snapshot
    assert [entry.split()[:3] for entry in (line / "DELIVERED").read_text().splitlines()] == [
        ["i3", "first", NAME],
        ["i5", "second", NEW_NAME],
    ]


@pytest.mark.parametrize("daemon", [False, True])
@pytest.mark.parametrize("record", ["engine", "payload", "plain", "program-rebuild"])
def test_same_batch_retry_backfills_once_without_overwriting(campaign, daemon, record):
    lanes, lane, line, pkg, calls, env = campaign
    original = lane / "delivery/first" / NAME
    seed_freeze(original, record)
    snapshot = file_contents(original)

    def retry():
        if daemon:
            result = run(HARVESTD, lanes, "first", "--once", env=env)
            assert result.returncode == 0, result.stdout + result.stderr
            return (lanes / "harvestd.log").read_text()
        result = run(DELIVER, pkg, "first", env=env)
        assert result.returncode == 2, result.stdout + result.stderr
        return result.stdout

    assert str(original) in retry()
    marker = (line / "DELIVERED").read_text()
    assert marker.startswith(f"i3 first {NAME} ")
    assert "补记" in marker
    assert len(marker.splitlines()) == 1

    retry()
    other = run(DELIVER, pkg, "second", env=env)
    assert other.returncode == 2, other.stdout + other.stderr
    assert str(original) in other.stdout
    assert not (lane / "delivery/second").exists()
    assert (line / "DELIVERED").read_text() == marker
    assert file_contents(original) == snapshot
    assert not calls.exists()


@pytest.mark.parametrize("daemon", [False, True])
@pytest.mark.parametrize("related", ["other-batch", "longer-name"])
def test_backfill_distinguishes_batch_and_full_artifact_name(campaign, daemon, related):
    lanes, lane, line, pkg, calls, env = campaign
    original = lane / "delivery/first" / NAME
    seed_freeze(original)
    batch, artifact = ("old", NAME) if related == "other-batch" else ("first", NEW_NAME)
    other = lane / "delivery" / batch / artifact
    seed_freeze(other)
    original_files, other_files = file_contents(original), file_contents(other)
    record = line / "DELIVERED"
    previous = f"i2 {batch} {artifact} 2026-01-01 00:00:00\n"
    write(record, previous)

    def retry():
        if daemon:
            result = run(HARVESTD, lanes, "first", "--once", env=env)
            assert result.returncode == 0, result.stdout + result.stderr
        else:
            result = run(DELIVER, pkg, "first", env=env)
            assert result.returncode == 2, result.stdout + result.stderr
            assert str(original) in result.stdout

    retry()
    first = record.read_text()
    previous_line, backfill = first.splitlines()
    assert previous_line == previous.rstrip("\n")
    assert backfill.startswith(f"i3 first {NAME} ")
    assert "补记" in backfill
    retry()
    assert record.read_text() == first
    assert not calls.exists()
    assert file_contents(original) == original_files
    assert file_contents(other) == other_files


def test_failed_checksum_leaves_no_frozen_copy(campaign):
    _, lane, line, pkg, calls, env = campaign
    checksum = lane / "bin/sha256sum"
    write(checksum, "#!/bin/sh\nexit 1\n")
    checksum.chmod(0o755)

    failed = run(DELIVER, pkg, "first", env=env)
    assert failed.returncode == 123, failed.stdout + failed.stderr
    assert list((lane / "delivery/first").iterdir()) == []
    assert not (line / "DELIVERED").exists()

    checksum.unlink()
    result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    frozen = lane / "delivery/second" / NAME
    assert (frozen / "SHA256SUMS").stat().st_size > 0
    assert (frozen / "ACCEPTANCE.md").is_file()
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")
    assert calls.read_text().splitlines() == ["deliver", "deliver"]


@pytest.mark.parametrize("daemon", [False, True])
def test_rechecks_when_another_copy_appears_during_gate(campaign, daemon):
    lanes, lane, line, pkg, calls, env = campaign
    original = lanes / "02-other/delivery/first" / NAME
    ready = lanes / "prepared"
    seed_freeze(ready)
    env.update(OTHER_COPY=str(original), PREPARED=str(ready))
    write(
        Path(env["LOOM_CORE"]) / "tools/run_gates.sh",
        'echo "$2" >> "$GATE_CALLS"\n'
        'mkdir -p "$(dirname "$OTHER_COPY")"\n'
        'mv -T -- "$PREPARED" "$OTHER_COPY"\n'
        'echo check=PASS\n',
    )

    if daemon:
        result = run(HARVESTD, lanes, "second", "--once", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert str(original) in (lanes / "harvestd.log").read_text()
    else:
        result = run(DELIVER, pkg, "second", env=env)
        assert result.returncode == 2, result.stdout + result.stderr
        assert str(original) in result.stdout
    assert calls.read_text().splitlines() == ["deliver"]
    assert (original / "payload").read_text() == "the original"
    assert not (lane / "delivery/second").exists()
    assert not (line / "DELIVERED").exists()
    assert not (line / ".harvest-tried").exists()


@pytest.mark.parametrize("added_during", ["checksum", "publish-lock"])
def test_rechecks_configured_root_added_after_gate(campaign, tmp_path, added_during):
    lanes, lane, line, pkg, calls, env = campaign
    prepared = tmp_path / "prepared"
    seed_freeze(prepared)
    snapshot = file_contents(prepared)
    storage = tmp_path / "storage"
    profile = lanes / "02-other/loom.env"
    original = storage / "delivery/first" / NAME
    command = "sha256sum" if added_during == "checksum" else "flock"
    wrapped = lane / "bin" / command
    env.update(PREPARED=str(prepared), ORIGINAL=str(original), PROFILE=str(profile),
               STORAGE=str(storage), CAMPAIGN_DIR=str(lanes), ADDED_DURING=added_during,
               SYSTEM_TOOL=shutil.which(command))
    write(
        wrapped,
        '#!/bin/bash\n'
        'set -eu\n'
        'if [ ! -e "$PROFILE" ] && { [ "$ADDED_DURING" = checksum ] || '
        '{ [ "$1" = -x ] && [ "$(readlink "/proc/self/fd/$2")" = "$CAMPAIGN_DIR" ]; }; }; then\n'
        '  mkdir -p "$(dirname "$ORIGINAL")" "$(dirname "$PROFILE")"\n'
        '  mv -T -- "$PREPARED" "$ORIGINAL"\n'
        '  printf "LOOM_ROOT=%q\\n" "$STORAGE" > "$PROFILE"\n'
        'fi\n'
        'exec "$SYSTEM_TOOL" "$@"\n',
    )
    wrapped.chmod(0o755)

    result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 2, result.stdout + result.stderr
    assert str(original) in result.stdout
    assert calls.read_text().splitlines() == ["deliver"]
    assert not list((lane / "delivery/second").iterdir())
    assert not (line / "DELIVERED").exists()
    assert file_contents(original) == snapshot


def test_manual_preview_dedupes_planned_names_before_quota(campaign):
    _, lane, line, _, _, env = campaign
    (line / "STATE").unlink()
    for lid, name in (("a", "example/artifact"), ("b", "example/artifact"), ("c", "example/other")):
        candidate = lane / "lines" / lid
        write(candidate / "STATE", "IDONE i3 audited=READY\n")
        write(candidate / "work/out/pkg/task.toml", f'[task]\nname = "{name}"\n')

    preview = run(HARVEST_READY, "--dry-run", "another", "2", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    selected = [row.split("会交付：", 1)[1] for row in preview.stdout.splitlines() if "会交付：" in row]
    assert [Path(path).parts[-4] for path in selected] == ["a", "c"]
    assert "本轮已选产出 example__artifact" in preview.stdout
    assert not (lane / "delivery").exists()


def wait_for_signal(path, process, failure):
    deadline = time.monotonic() + 10
    while not path.exists():
        assert not process.done(), process.result()
        assert time.monotonic() < deadline, failure
        time.sleep(0.02)


@pytest.mark.parametrize("competitor", ["distinct", "harvestd", "other-category"])
def test_parallel_delivery_coordinates_only_during_shared_work(campaign, tmp_path, competitor):
    lanes, lane, line, pkg, calls, env = campaign
    other_lane = lanes / "02-other" if competitor == "other-category" else lane
    other_line = other_lane / "lines/other-line"
    other_pkg = other_line / "work/out/pkg"
    task_name = "example/other" if competitor == "distinct" else "example/artifact"
    write(other_pkg / "task.toml", f"[task]\nname = '{task_name}'\n")
    write(other_pkg / "environment/IMAGE.json", "{}")
    write(other_line / "STATE", "HDONE h1 harbor=OK\n")
    write(other_line / "IROUND", "6\n")
    write(other_line / "harbor/OK", "fp=123\n")
    write(other_line / "review/i6-READY", "")
    entered = tmp_path / "first-paused"
    release = tmp_path / "release-first"
    contended = tmp_path / "second-contended"
    # Separate categories may prepare concurrently. Pause the first one just before its atomic publish.
    command = "sha256sum" if competitor == "distinct" else "mv"
    env.update(ENTERED=str(entered), RELEASE=str(release), REAL_COMMAND=shutil.which(command))
    pausable = lane / "bin" / command
    write(
        pausable,
        '#!/bin/bash\n'
        'if [[ "$PWD" == */first/* || "$1" == -T ]]; then\n'
        '  touch "$ENTERED"\n'
        '  for attempt in {1..400}; do\n'
        '    if [ -e "$RELEASE" ]; then break; fi\n'
        '    sleep 0.1\n'
        '  done\n'
        '  [ -e "$RELEASE" ] || exit 1\n'
        'fi\n'
        'exec "$REAL_COMMAND" "$@"\n',
    )
    pausable.chmod(0o755)

    # Observe the contender actually encounter a held lock before allowing publication.
    probe = other_lane / "bin/flock"
    write(
        probe,
        '#!/bin/bash\n'
        'if [ "$1" = -x ] && [ -n "${CONTENDED:-}" ]; then\n'
        '  "$REAL_FLOCK" -n -E 99 "$@"\n'
        '  status=$?\n'
        '  if [ "$status" -ne 99 ]; then exit "$status"; fi\n'
        '  touch "$CONTENDED"\n'
        'fi\n'
        'exec "$REAL_FLOCK" "$@"\n',
    )
    probe.chmod(0o755)
    second_env = dict(env, LOOM_ROOT=str(other_lane), REAL_FLOCK=shutil.which("flock"),
                      CONTENDED=str(contended))
    first_env = dict(env, REAL_FLOCK=shutil.which("flock"))
    if competitor == "harvestd":
        first_env.pop("LOOM_LANES")
        (line / "review/i3-READY").unlink()
        second_env.pop("LOOM_LANES")
        second_cmd = (HARVESTD, lanes, "second", "--once")
    else:
        second_cmd = (DELIVER, other_pkg, "second")

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(run, DELIVER, pkg, "first", env=first_env)
        try:
            wait_for_signal(entered, first, "first delivery never reached its pause point")
            second = workers.submit(run, *second_cmd, env=second_env)
            if competitor == "distinct":
                result = second.result(timeout=10)
                assert result.returncode == 0, result.stdout + result.stderr
                assert (other_lane / "delivery/second/example__other/SHA256SUMS").is_file()
            else:
                wait_for_signal(contended, second, "second delivery never encountered the held lock")
                assert not (other_lane / "delivery/second" / NAME).exists()
                expected_gate_calls = 2 if competitor == "other-category" else 1
                assert calls.read_text().splitlines() == ["deliver"] * expected_gate_calls
            assert not (lane / "delivery/first" / NAME).exists()
        finally:
            release.touch()
        result = first.result()
        assert result.returncode == 0, result.stdout + result.stderr
        result = second.result()

    original = lane / "delivery/first" / NAME
    assert (original / "SHA256SUMS").is_file()
    if competitor == "distinct":
        assert calls.read_text().splitlines() == ["deliver", "deliver"]
    else:
        if competitor == "harvestd":
            assert result.returncode == 0, result.stdout + result.stderr
            assert str(original) in (lanes / "harvestd.log").read_text()
        else:
            assert result.returncode == 2, result.stdout + result.stderr
            assert str(original) in result.stdout
        second_batch = other_lane / "delivery/second"
        assert not second_batch.exists() or not list(second_batch.iterdir())
        assert not (other_line / "DELIVERED").exists()
        assert calls.read_text().splitlines() == ["deliver"] * expected_gate_calls
    assert (line / "DELIVERED").read_text().startswith(f"i3 first {NAME} ")


@pytest.mark.parametrize("daemon", [False, True])
@pytest.mark.parametrize(
    "state", ["empty", "payload-only", "readme-only", "copied", "empty-checksum",
              "checksum-only", "acceptance-only", "empty-acceptance", "title-only",
              "program-title-only", "program-tasks-only", "arms-only", "records-only", "license-only",
              "blobs-only", "images-only", "runs-only", "gates-only"],
)
def test_incomplete_legacy_copy_does_not_block_delivery(campaign, daemon, state):
    lanes, lane, line, pkg, calls, env = campaign
    incomplete = lanes / "02-other/delivery/first" / NAME
    seed_incomplete(incomplete, pkg, state)
    original_files = file_contents(incomplete)

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：01-fixture/line-id" in preview.stdout

    if daemon:
        result = run(HARVESTD, lanes, "second", "--once", env=env)
    else:
        result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    frozen = lane / "delivery/second" / NAME
    assert (frozen / "SHA256SUMS").stat().st_size > 0
    assert (frozen / "ACCEPTANCE.md").is_file()
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")
    assert calls.read_text().splitlines() == ["deliver"]
    assert incomplete.is_dir()
    assert file_contents(incomplete) == original_files


@pytest.mark.parametrize("daemon", [False, True])
@pytest.mark.parametrize(
    "state", ["copied", "empty-checksum", "empty-acceptance", "title-only", "program-title-only",
              "program-tasks-only", "arms-only", "records-only", "license-only",
              "blobs-only", "images-only", "runs-only", "gates-only"],
)
def test_original_batch_incomplete_copy_is_neither_overwritten_nor_backfilled(campaign, daemon, state):
    lanes, lane, line, pkg, calls, env = campaign
    incomplete = lane / "delivery/first" / NAME
    seed_incomplete(incomplete, pkg, state)
    original_files = file_contents(incomplete)
    previous_mtime = incomplete.stat().st_mtime_ns

    if daemon:
        result = run(HARVESTD, lanes, "first", "--once", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert str(incomplete) in (lanes / "harvestd.log").read_text()
    else:
        result = run(DELIVER, pkg, "first", env=env)
        assert result.returncode == 2, result.stdout + result.stderr
        assert str(incomplete) in result.stdout

    assert not (line / "DELIVERED").exists()
    assert not calls.exists()
    assert file_contents(incomplete) == original_files
    assert incomplete.stat().st_mtime_ns == previous_mtime


@pytest.mark.parametrize(("changed", "legacy"), [
    ("round", False),
    ("name", False),
    ("round-and-name", True),
    ("name", True),
    ("directory", True),
])
def test_harvest_retries_after_round_or_name_changes_with_existing_stamp(campaign, changed, legacy):
    lanes, lane, line, pkg, calls, env = campaign
    gate = Path(env["LOOM_CORE"]) / "tools/run_gates.sh"
    passing = gate.read_text()
    write(gate, passing.replace("check=PASS", "check=UNDECIDABLE"))
    result = run(HARVESTD, lanes, "second", "--once", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    tried_file = line / ".harvest-tried"
    tried = tried_file.read_text()
    assert tried
    assert calls.read_text().splitlines() == ["deliver"]
    assert not (line / "DELIVERED").exists()

    # 新戳按产出身份去重。单独刷新配置文件 mtime 不会触发重测。
    config = pkg / "task.toml"
    os.utime(config, ns=(config.stat().st_atime_ns, tried_file.stat().st_mtime_ns + 2_000_000_000))
    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：" not in preview.stdout
    repeat = run(HARVESTD, lanes, "second", "--once", env=env)
    assert repeat.returncode == 0, repeat.stdout + repeat.stderr
    assert calls.read_text().splitlines() == ["deliver"]
    assert (line / ".harvest-tried").read_text() == tried

    stamp = pkg.stat().st_mtime_ns
    round_file = line / "IROUND"
    ledger = line / "DELIVERED"
    original = lane / "delivery/first" / NAME
    if legacy:
        write(tried_file, f"{stamp // 1_000_000_000}\n")
        tried = tried_file.read_text()
        old_time = tried_file.stat().st_mtime_ns - 2_000_000_000
        for path in (round_file, config):
            os.utime(path, ns=(path.stat().st_atime_ns, old_time))
        if changed != "directory":
            seed_freeze(original)
            write(ledger, f"i2 first {NAME} fixture\n")

    def replace_preserving_times(path, content):
        times = path.stat()
        write(path, content)
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))

    name, round_number = NAME, 3
    if changed in ("round", "round-and-name"):
        replace_preserving_times(round_file, "4\n")
        write(line / "review/i4-READY", "")
        round_number = 4
    if changed in ("name", "round-and-name"):
        replace_preserving_times(config, "[task]\nname = 'example/artifact-v2'\n")
        name = NEW_NAME
    if changed == "directory":
        write(pkg / "updated-payload", "new content")
        os.utime(pkg, ns=(pkg.stat().st_atime_ns, stamp + 2_000_000_000))
        assert pkg.stat().st_mtime_ns // 1_000_000_000 != int(tried)
        assert all(path.stat().st_mtime_ns < tried_file.stat().st_mtime_ns
                   for path in (round_file, config))
    else:
        assert pkg.stat().st_mtime_ns == stamp
    write(gate, passing)

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：01-fixture/line-id" in preview.stdout
    result = run(HARVESTD, lanes, "second", "--once", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (lane / "delivery/second" / name / "SHA256SUMS").is_file()
    records = ledger.read_text().splitlines()
    if legacy and changed != "directory":
        assert records.pop(0) == f"i2 first {NAME} fixture"
        assert (original / "payload").read_text() == "the original"
    assert len(records) == 1
    assert records[0].startswith(f"i{round_number} second {name} ")
    assert calls.read_text().splitlines() == ["deliver", "deliver"]
    assert (line / ".harvest-tried").read_text() != tried


def test_legacy_harvest_stamp_allows_one_retry_before_deduping(campaign):
    lanes, _, line, pkg, calls, env = campaign
    gate = Path(env["LOOM_CORE"]) / "tools/run_gates.sh"
    write(gate, gate.read_text().replace("check=PASS", "check=UNDECIDABLE"))
    stamp = line / ".harvest-tried"
    write(stamp, f"{pkg.stat().st_mtime_ns // 1_000_000_000}\n")
    legacy = stamp.read_text()

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：01-fixture/line-id" in preview.stdout
    assert stamp.read_text() == legacy
    assert not calls.exists()

    for _ in range(2):
        result = run(HARVESTD, lanes, "second", "--once", env=env)
        assert result.returncode == 0, result.stdout + result.stderr
    assert calls.read_text().splitlines() == ["deliver"]
    assert stamp.read_text() == f"3 {legacy.strip()} {NAME}\n"
    assert not (line / "DELIVERED").exists()


def test_manual_preview_uses_exact_normalized_name(campaign):
    lanes, _, line, pkg, _, env = campaign
    write(line / "STATE", "IDONE i3 audited=READY\n")
    write(pkg / "task.toml", '[task]\nname = "fictional_suite/paper__clock"\n')
    prior = lanes / "02-other/delivery/first"
    seed_freeze(prior / "fictional_suite_paper__clock")

    preview = run(HARVEST_READY, "--dry-run", "second", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会交付：" in preview.stdout

    frozen = prior / "fictional_suite__paper__clock"
    seed_freeze(frozen)
    preview = run(HARVEST_READY, "--dry-run", "second", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(frozen) in preview.stdout
    assert "会交付：" not in preview.stdout


def test_incomplete_target_does_not_hide_other_frozen_batch(campaign):
    lanes, lane, line, pkg, calls, env = campaign
    original = lane / "delivery/first" / NAME
    seed_freeze(original)
    target = lane / "delivery/second" / NAME
    seed_incomplete(target, pkg, "copied")
    original_files, target_files = file_contents(original), file_contents(target)

    direct = run(DELIVER, pkg, "second", env=env)
    assert direct.returncode == 2, direct.stdout + direct.stderr
    assert str(original) in direct.stdout
    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert str(original) in preview.stdout
    assert "会收：" not in preview.stdout
    harvested = run(HARVESTD, lanes, "second", "--once", env=env)
    assert harvested.returncode == 0, harvested.stdout + harvested.stderr
    assert str(original) in (lanes / "harvestd.log").read_text()
    assert not calls.exists()
    assert not (line / "DELIVERED").exists()
    assert file_contents(original) == original_files
    assert file_contents(target) == target_files


def test_longer_frozen_name_does_not_block_shorter_name(campaign):
    lanes, lane, line, pkg, calls, env = campaign
    original = lanes / "02-other/delivery/first" / NEW_NAME
    seed_freeze(original)
    snapshot = file_contents(original)

    preview = run(HARVESTD, lanes, "second", "--dry-run", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "会收：01-fixture/line-id" in preview.stdout
    result = run(DELIVER, pkg, "second", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (lane / "delivery/second" / NAME / "ACCEPTANCE.md").is_file()
    assert (line / "DELIVERED").read_text().startswith(f"i3 second {NAME} ")
    assert calls.read_text().splitlines() == ["deliver"]
    assert file_contents(original) == snapshot


@pytest.mark.parametrize("same_name", [False, True])
def test_manual_harvest_continues_to_second_candidate(campaign, same_name):
    _, lane, line, pkg, calls, env = campaign
    write(line / "STATE", "IDONE i3 audited=READY\n")
    write(pkg / "task.toml", "[task]\nname = 'example/artifact'\n")
    other_line = line.with_name("second-line")
    shutil.copytree(line, other_line)
    other_pkg = other_line / "work/out/pkg"
    batch = lane / "delivery/second"
    if same_name:
        write(
            Path(env["LOOM_CORE"]) / "tools/run_gates.sh",
            'basename "$1" >> "$GATE_CALLS"\n'
            'case "$1" in */line-id) echo check=UNDECIDABLE ;; *) echo check=PASS ;; esac\n',
        )
        limit = "2"
        expected_calls = ["line-id", "second-line"]
        expected_name = NAME
    else:
        (batch / NAME).mkdir(parents=True)
        write(other_pkg / "task.toml", "[task]\nname = 'example/other'\n")
        preview = run(HARVEST_READY, "--dry-run", "second", "1", env=env)
        assert preview.returncode == 0, preview.stdout + preview.stderr
        selected = [row for row in preview.stdout.splitlines() if "会交付：" in row]
        assert len(selected) == 1 and "second-line/" in selected[0]
        limit = "1"
        expected_calls = ["deliver"]
        expected_name = "example__other"

    result = run(HARVEST_READY, "second", limit, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls.read_text().splitlines() == expected_calls
    assert (batch / expected_name / "SHA256SUMS").is_file()
    assert (other_line / "DELIVERED").read_text().startswith(f"i3 second {expected_name} ")
    assert not (line / "DELIVERED").exists()
    if not same_name:
        assert list((batch / NAME).iterdir()) == []


def test_manual_harvest_reserves_quota_for_distinct_outputs(campaign):
    _, lane, line, _, calls, env = campaign
    write(line / "STATE", "IDONE i3 audited=READY\n")
    for label, name in (("a", "example/artifact"), ("b", "example/artifact"), ("c", "example/other")):
        candidate = lane / "lines" / label
        shutil.copytree(line, candidate)
        write(candidate / "work/out/pkg/task.toml", f'[task]\nname = "{name}"\n')
    (line / "STATE").unlink()
    write(
        Path(env["LOOM_CORE"]) / "tools/run_gates.sh",
        'basename "$1" >> "$GATE_CALLS"\n'
        'case "$1" in */c) echo check=PASS ;; *) echo check=UNDECIDABLE ;; esac\n',
    )

    preview = run(HARVEST_READY, "--dry-run", "second", "2", env=env)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    plan = [row.split("会交付：", 1)[1] for row in preview.stdout.splitlines() if "会交付：" in row]
    assert [Path(path).parts[-4] for path in plan] == ["a", "c"]

    result = run(HARVEST_READY, "second", "2", env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls.read_text().splitlines() == ["a", "c"]
    batch = lane / "delivery/second"
    assert {path.name for path in batch.iterdir()} == {"example__other"}
    assert (lane / "lines/c/DELIVERED").read_text().startswith("i3 second example__other ")
