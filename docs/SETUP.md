# Preparing a LOOM workspace

[Overview](../README.md) · [中文](SETUP.zh-CN.md) · [Run the small example](../examples/quickstart/README.md)

## Stage the engine

Use a clean Git clone on Linux with Python 3.11 or later. Run from the repository root. The staging tool reads the Git index, so a ZIP without `.git` will not work. The example runs without Git.

~~~sh
campaign="$(mktemp -d)"
python3 -m venv "$campaign/venv"
. "$campaign/venv/bin/activate"
python -m pip install -r requirements.txt
python -IB tools/p19_stage.py "$campaign/engine"
python -IB - "$campaign/engine" <<'PY'
import hashlib, json, sys
from pathlib import Path
engine = Path(sys.argv[1])
record = json.loads((engine / "p19-station.json").read_bytes())
adapters = sorted((engine / "adapters").glob("[0-9][0-9]-*/ADAPTER.toml"))
assert len(adapters) == 10
for name, entry in record["files"].items():
    assert hashlib.sha256((engine / name).read_bytes()).hexdigest() == entry["sha256"]
print(record["parent"], record["engine"], len(adapters))
PY
~~~

The three values identify the code revision, the staged file set and the adapter count. Staging renders the workspace profile in a new directory. It does not update a running service or send an API request. Use a fresh directory after editing prompts or code.

## Plan a live run

A production station supplies the inputs below. The repository includes engine code and interfaces. Credentials, a model service, private checkpoint import records and site isolation policy stay with the operator.

| Input | What to provide |
| --- | --- |
| Repository | A verified [Repo2Env](https://huggingface.co/datasets/newmoon-ai/repo2env) environment with source identity, a matching image, Dockerfile and handbook. The station importer records the input and start metadata. |
| Runtime | An isolated Linux amd64 Docker host with BuildKit, Compose v2 and Harbor 0.23.0. Pin base images and verify offline aliases against the digests in [the toolchain configuration](../tools/workspace/toolchains.py). |
| Agent roles | An author, a reviewer and a separate solver path. Configure a trusted CLI and a restricted host-side model endpoint. Keep user credentials out of build contexts, agent workspaces and logs. |
| Scheduling | An external run root, one dispatcher per queue, private evidence storage, a role isolation launcher and resource limits. The staged engine and the run root must be separate. |

The [station procedure](P19-WORKSPACE.md#部署) documents the `P19-checkpoint` profile, its required environment variables and the intake record. The original [environment template](../core/loom.env.example) shows variable names. Do not copy its sample paths into a live deployment. A standalone Repo2Env image is enough to explore a repository, but the verified production path also checks the intake metadata.

For the first run, verify the input, choose one [category](../tools/workspace/lanes.json) and retain the original task ID through revisions. The implementation coordinator freezes a single source package, records the controls, collects a real attempt and regrades the saved submission. Follow the [receiver instructions](RELEASE.md) before scaling up. Do not treat a staged directory or a successful Docker build as a completed task.

## Check a change

Run in a disposable checkout. The adapter checks exercise configuration and fixtures. They cannot establish that a model has solved a particular task.

~~~sh
python -m pip install -r requirements-dev.txt
python tools/check_deps.py
python tools/check_tracked.py
python tools/check_desensitized.py
python -m pytest -q tests
python tools/selftest_adapter.py
python tools/selftest_adapter.py --probe-thresholds
~~~

The [CI workflow](../.github/workflows/ci.yml) also checks shell and Python syntax, all ten adapters and rendered prompts.
