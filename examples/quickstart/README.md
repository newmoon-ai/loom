# Can the fix handle a second request?

[LOOM](../../README.md#try-a-task) · [中文](README.zh-CN.md) · [Recorded results](example.json)

Start with the [incident](instruction.md). A gateway supports gzip and deflate. A client sends `gzip;q=0, deflate`. The starter picks gzip, which the client explicitly refused. A literal fix for `gzip;q=0` fails on this request too.

## Build and check

From the repository root, use Python 3.11 or later and a fresh output directory.

~~~sh
python3 -IB examples/quickstart/demo.py runs/encoding
~~~

~~~text
starter    4/8   reward 0
partial    5/8   reward 0
reference  8/8   reward 1
~~~

The example copies only [choose.py](starter/choose.py) into the workspace. It uses LOOM's pinned Python recipe, [archive checks](../../tools/workspace/package.py), [verifier template](../../tools/workspace/template/tests) and [binary scoring rule](../../tools/workspace/lanes.py). It reads back the archive and measures three fixed programs against the same tests. See `results.json` for the per-case differences.

The host replay runs trusted code from this checkout. Never use it to run arbitrary submissions. The example creates a source package. It does not invoke an author model, generate a solver trace or sign a production delivery.

## Replay in containers

On an isolated Linux amd64 Docker host with BuildKit, run the following command from the repository root. Choose a new directory. Docker needs the [pinned Python base](upstream.Dockerfile) or network access to fetch it.

~~~sh
bash examples/quickstart/replay.sh runs/encoding-docker
~~~

Each attempt gets a separate offline container. The script checks the initial Git state and network interface, puts the tests into the container after the attempt and compares every verdict and reward with the host replay. The verifier runs the program as UID 2000. It writes `ctrf.json`, `reward.txt` and `verifier.log` under each role's directory.

If an offline host has the exact base under a local tag, set `LOOM_DEMO_BASE` to that tag. The script checks the image ID before using it. It removes its containers on exit. Docker may keep the build cache.

## Compare with Harbor

We also ran the same `task.tar` with Harbor 0.23.0. Its `nop` agent passed four checks and its `oracle` agent passed all eight. Both rewards matched the table. The deliberately partial submission is specific to the replay script.

To check those two controls yourself, use a dedicated Linux amd64 host with Harbor 0.23.0, Docker BuildKit and Compose v2. After the first command above, run these steps from the repository root. The build may need the public base image. The solver has no network.

~~~bash
set -eu
work="$(mktemp -d)"
tar -xpf runs/encoding/task.tar -C "$work"
printf '%s\n' 'services:' '  main:' '    network_mode: none' '    build:' '      network: none' > "$work/offline.yaml"
for agent in nop oracle
do
  harbor run -p "$work/pkg" -a "$agent" --force-build \
    --extra-docker-compose "$work/offline.yaml" \
    --jobs-dir "$work/jobs" --job-name "$agent" -n 1 -k 1 --max-retries 0
done
find "$work/jobs" -path '*/verifier/reward.txt' -print -exec cat {} \;
~~~

[Full delivery layout](../../docs/RELEASE.md) · [Set up a campaign](../../docs/SETUP.md)
