from pathlib import Path
import runpy
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
mod=runpy.run_path(str(ROOT/"tools/public_task.py"))
check=mod["check_recipe"]
base="FROM docker.io/library/alpine@sha256:"+"a"*64+" AS solver\n"


@pytest.mark.parametrize("line",[
    "FROM private.registry/a:1 AS solver", "FROM scratch", "COPY starter/ /workspace/",
    "COPY --from=old-build /usr/bin/go /usr/bin/go", "ADD private.tar.gz /",
    "RUN --mount=type=secret,id=token true","RUN --mount=type=ssh true",
    "RUN --mount=type=bind,from=private,target=/deps true","RUN docker load -i /tmp/image",
    "FROM ubuntu:latest AS tools", "COPY <<'X' /workspace/a",
])
def test_private_input_rejected(line):
    with pytest.raises(ValueError):
        check((base if line!="FROM scratch" else "")+line+"\n")


def test_exact_starter_with_dockerfile_tokens(tmp_path):
    upstream=tmp_path/"Dockerfile"
    upstream.write_text(base)
    code=tmp_path/"starter"
    code.mkdir()
    (code/"main.sh").write_text("FROM docs only\n")
    recipe=tmp_path/"adaptation"
    sha=mod["sha"](upstream)
    recipe.write_text("# upstream-sha256 "+sha+"\n"+base+"# LOOM_STARTER\n")
    target=tmp_path/"result"
    mod["derive"](upstream,sha,recipe,code,target)
    assert mod["sha"](code/"main.sh") in target.read_text()
    assert "find /workspace -type d" in target.read_text()
    with pytest.raises(ValueError):
        mod["derive"](upstream,"0"*64,recipe,code,tmp_path/"other")


def test_real_cli_and_runner(tmp_path):
    p=ROOT/"tools/public_task.py"
    assert b"seal" in subprocess.check_output([sys.executable,"-IB",p,"--help"])
    api=mod["runner"]()
    assert set(api.PUBLIC)=={"session.jsonl","submission.tar.gz","verify.json"}
    assert set(api.runners())=={"rollout.sh","eval.sh","harbor_once.py"}
    with pytest.raises(ValueError):
        mod["audit"](tmp_path)


def test_partial_results_never_ship(tmp_path):
    p=tmp_path/"image.tar.gz"
    p.write_bytes(b"stale")
    with pytest.raises(ValueError):
        mod["files"](tmp_path)
    p.unlink()
    p.symlink_to(tmp_path)
    with pytest.raises(ValueError):
        mod["files"](tmp_path)


def test_unready_intake_refused_before_author(tmp_path):
    import json
    l=tmp_path/"go/production/lanes/01/lines/q"
    l.mkdir(parents=True)
    (l/"intake.json").write_text(json.dumps({"upstream_status":"qa"}))
    m=runpy.run_path(str(ROOT/"core/tools/ready_source.py"))
    assert m["eligible"](l,"example__repo","01-bugfix")=="NO:QA"


def test_all_lanes_have_a_common_entry():
    adapters=[p for p in (ROOT/"adapters").glob("[0-9][0-9]-*") if p.is_dir()]
    assert len(adapters)==10
    for p in adapters:
        assert (p/"arms/arms.sh").is_file()
    assert "tools/public_task.py" in (ROOT/"prompts/base/STANDING.md").read_text()
