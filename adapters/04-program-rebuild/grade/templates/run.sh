#!/bin/bash
# pbforge eval/run.sh -- the official entry point (the evaluator runs ./eval/run.sh in /workspace and reads
# eval/results.xml), hardened against a submission that plants pytest configuration or code:
#  * every file under eval/ that this blob did not ship (eval/MANIFEST) is deleted first, so a submission
#    cannot leave eval/tests/conftest.py or a shadow module next to the tests;
#  * our own ini (-c eval/pytest.ini) plus --confcutdir=eval: /workspace/conftest.py, pytest.ini,
#    pyproject.toml, setup.cfg and tox.ini from the submission are never read;
#  * --rootdir keeps test names identical to the official form: eval.tests.<module>[.<Class>].<test>;
#  * eval/tests/conftest.py refuses to run if any module was imported from the submission tree.
cd "$(dirname "$0")/.."
if [ -f eval/MANIFEST ]; then
  find eval -type f ! -path eval/results.xml -print0 | while IFS= read -r -d '' f; do
    grep -qxF "$f" eval/MANIFEST || rm -f -- "$f"
  done
  find eval -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null
fi
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
unset PYTHONPATH PYTHONSTARTUP PYTHONHOME
pytest --rootdir="$PWD" -c eval/pytest.ini --confcutdir=eval -p no:cacheprovider \
  eval/tests/ --junitxml=eval/results.xml --timeout=${PBF_TEST_TIMEOUT:-30} --timeout-method=thread -n auto -q || true
exit 0
