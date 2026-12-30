"""用真实 Git 检出检验承重源码检查的退出码和诊断。"""

from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
# 验收覆盖独立于目录、待测清单和可能缺失的生成器。
CATEGORIES = (
    "01-bugfix",
    "02-feature",
    "03-terminal",
    "04-program-rebuild",
    "05-spec-to-repo",
    "06-refactor",
    "07-migration",
    "08-ci-gates",
    "09-test-eng",
    "10-env-build",
)


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    # 初始化、暂存及待测命令都只使用夹具自己的 Git 仓库。
    local_vars = subprocess.check_output(["git", "rev-parse", "--local-env-vars"], text=True)
    for name in local_vars.splitlines():
        monkeypatch.delenv(name, raising=False)

    repo = tmp_path / "repo"
    # 只复制待测命令和它检查的源码区域，适配器只需三份承重文件。
    patterns = (
        "core/delivery/templates/tests/*",
        "core/tools/*",
        "prompts/base/*.md",
        "adapters/*/ADAPTER.toml",
        "adapters/*/quality.toml",
        "adapters/*/CARD.md",
        "tools/check_tracked.py",
        "tools/gen_adapters.py",
        "README.md",
    )
    for pattern in patterns:
        for source in ROOT.glob(pattern):
            if source.is_file():
                dest = repo / source.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    # 显式暂存夹具输入，模拟这些文件已在册的检出，不受用户忽略规则影响。
    subprocess.run(["git", "add", "--force", "--all"], cwd=repo, check=True)
    return repo


def check_tracked(repo):
    result = subprocess.run(
        [sys.executable, "tools/check_tracked.py"], cwd=repo,
        capture_output=True, text=True,
    )
    return result.returncode, result.stdout + result.stderr


def test_checkout_does_not_use_external_index(tmp_path, monkeypatch, request):
    external_index = tmp_path / "external-index"
    marker = b"must remain unchanged"
    external_index.write_bytes(marker)
    monkeypatch.setenv("GIT_INDEX_FILE", str(external_index))

    repo = request.getfixturevalue("checkout")
    code, output = check_tracked(repo)
    assert code == 0, output
    assert (repo / ".git" / "index").is_file()
    assert external_index.read_bytes() == marker


@pytest.mark.parametrize("category", CATEGORIES)
def test_check_tracked_detects_missing_adapter(checkout, category):
    adapter = f"adapters/{category}"
    assert (checkout / adapter).is_dir(), f"完整检出缺少受支持适配器 {adapter}"

    code, output = check_tracked(checkout)
    assert code == 0, output
    assert "OVERALL PASS" in output

    subprocess.run(["git", "rm", "-qrf", "--", adapter], cwd=checkout, check=True)
    assert not (checkout / adapter).exists()

    code, output = check_tracked(checkout)
    assert code == 1, output
    assert f"FAIL  {adapter} " in output
    assert "适配器目录缺失" in output


def test_check_tracked_detects_missing_file_in_present_adapter(checkout):
    file = "adapters/09-test-eng/CARD.md"
    subprocess.run(["git", "rm", "-qf", "--", file], cwd=checkout, check=True)
    assert (checkout / file).parent.is_dir()

    code, output = check_tracked(checkout)
    assert code == 1, output
    assert f"FAIL  {file} " in output
    assert "盘上也没有" in output


def test_check_tracked_runs_in_isolated_mode_without_writing_cache(checkout):
    result = subprocess.run(
        [sys.executable, "-I", "tools/check_tracked.py"], cwd=checkout,
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OVERALL PASS" in result.stdout
    assert not (checkout / "tools" / "__pycache__").exists()


def remove_generator(repo, *options):
    subprocess.run(
        ["git", "rm", "-qf", "--ignore-unmatch", *options, "--", "tools/gen_adapters.py"],
        cwd=repo, check=True,
    )


@pytest.mark.parametrize("cached", [False, True])
def test_check_tracked_accepts_an_unavailable_generator(checkout, cached):
    generator = checkout / "tools/gen_adapters.py"
    if cached:
        remove_generator(checkout, "--cached")
        generator.write_text('raise RuntimeError("untracked generator executed")\n', encoding="utf-8")
    else:
        remove_generator(checkout)
        assert not generator.exists()

    code, output = check_tracked(checkout)
    assert code == 0, output
    assert "OVERALL PASS" in output


@pytest.mark.parametrize(("category", "readme_cell"), [
    ("01-bugfix", "|  [`01-bugfix`](adapters/01-bugfix/ADAPTER.toml) |"),
    ("09-test-eng", "| [`09-test-eng`](adapters/09-test-eng/ADAPTER.toml)      |"),
    ("10-env-build", None),
])
def test_check_tracked_detects_missing_adapter_without_generator(checkout, category, readme_cell):
    adapter = f"adapters/{category}"
    remove_generator(checkout)
    paths = [adapter]
    if readme_cell is None:
        paths.append("README.md")
    else:
        readme = checkout / "README.md"
        text = readme.read_text(encoding="utf-8")
        cell_pattern = rf"\|[ \t]*\[`{re.escape(category)}`\]\(adapters/{re.escape(category)}/ADAPTER\.toml\)[ \t]*\|"
        text, count = re.subn(cell_pattern, readme_cell, text, count=1, flags=re.MULTILINE)
        assert count == 1
        readme.write_text(text, encoding="utf-8")
    subprocess.run(["git", "rm", "-qrf", "--", *paths], cwd=checkout, check=True)

    code, output = check_tracked(checkout)
    assert code == 1, output
    assert f"FAIL  {adapter} " in output
    assert "OVERALL FAIL" in output


def test_check_tracked_reports_missing_file_without_generator(checkout):
    file = "adapters/09-test-eng/CARD.md"
    remove_generator(checkout)
    subprocess.run(["git", "rm", "-qf", "--", file], cwd=checkout, check=True)

    code, output = check_tracked(checkout)
    assert code == 1, output
    assert f"FAIL  {file} " in output
    assert "OVERALL FAIL" in output
