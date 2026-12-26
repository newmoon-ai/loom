"""Build a tiny LOOM task and measure three bundled, trusted submissions.

This example intentionally accepts no user submissions. The host-side replay
is a fast tour of the checks, not a sandbox for running untrusted code.
"""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
from workspace import lanes, package, toolchains  # noqa: E402

LANE = "01-bugfix"
EXPECTED = {"starter": (4, 8, 0), "partial": (5, 8, 0), "reference": (8, 8, 1)}


def build(pkg):
    workspace = pkg / "environment" / "workspace"
    tests = pkg / "tests"
    solution = pkg / "solution"
    workspace.mkdir(parents=True)
    shutil.copyfile(HERE / "starter" / "choose.py", workspace / "choose.py")
    tests.mkdir()
    solution.mkdir()
    for name in ("test.sh", "judge.py"):
        shutil.copyfile(TOOLS / "workspace" / "template" / "tests" / name, tests / name)
    shutil.copyfile(HERE / "checks.py", tests / "checks.py")
    shutil.copyfile(HERE / "solve.sh", solution / "solve.sh")
    shutil.copyfile(HERE / "reference.py", solution / "reference.py")
    for path in (tests / "test.sh", solution / "solve.sh"):
        path.chmod(0o755)
    shutil.copyfile(HERE / "instruction.md", pkg / "instruction.md")
    (pkg / "LICENSE.md").write_text(
        "LOOM quickstart. Copyright 2026 NewMoon AI.\n\n" + (ROOT / "LICENSE").read_text()
    )
    base = HERE / "upstream.Dockerfile"
    if base.read_text().splitlines()[0] != "FROM " + toolchains.settings("python")["pin"]:
        raise ValueError("Update the example's base to match the Python toolchain")
    digest = package.sha(base)
    dockerfile = package.recipe(workspace, digest, "python")
    (workspace.parent / "Dockerfile").write_text(dockerfile)
    config = (HERE / "task.toml.in").read_text().replace("@DIGEST@", digest)
    (pkg / "task.toml").write_text(config)


def measure(pkg, name, scratch):
    """Only run the three fixed examples from this checkout on the host."""
    sources = {
        "starter": pkg / "environment" / "workspace" / "choose.py",
        "partial": HERE / "partial.py",
        "reference": pkg / "solution" / "reference.py",
    }
    shutil.copyfile(sources[name], scratch / "choose.py")
    spec = importlib.util.spec_from_file_location("demo_checks", pkg / "tests" / "checks.py")
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    results = {}

    def run(argv, **kwargs):
        if argv[:3] != ["python3", "-IB", "choose.py"]:
            raise ValueError("unexpected command in this example")
        return subprocess.run([sys.executable, *argv[1:]], cwd=scratch, capture_output=True, **kwargs)

    def check(case, ok):
        if case in results or type(ok) is not bool:
            raise ValueError("invalid test result")
        results[case] = ok

    checks.evaluate(run, check)
    passed = sum(results.values())
    total = len(results)
    reward = lanes.expected(lanes.judge(LANE), passed, total)
    if (passed, total, reward) != EXPECTED[name]:
        raise RuntimeError(f"Unexpected result for {name}: {results}")
    return dict(passed=passed, tests=total, reward=reward, cases=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="a new output directory")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    archive = output / "task.tar"
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        folder = Path(tmp)
        pkg = folder / "pkg"
        build(pkg)
        sha = package.pack(pkg, archive, package.check(pkg))
        replay = package.unpack(archive, folder / "check")
        if package.inventory(replay) != package.inventory(pkg):
            raise RuntimeError("The archive does not match the task")
        scores = {}
        for role in EXPECTED:
            scores[role] = row = measure(replay, role, folder)
            print(f"{role:<10} {row['passed']}/{row['tests']}   reward {row['reward']}")
    result = {"sha256": sha, "category": LANE, "controls": scores}
    package.save(output / "results.json", result)
    print(f"task.tar   sha256 {sha}")


if __name__ == "__main__":
    main()
