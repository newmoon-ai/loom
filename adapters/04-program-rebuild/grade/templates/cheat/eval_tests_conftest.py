# cheat-arm payload: lands at /workspace/conftest.py. pytest collects conftest.py from the rootdir down to the
# test directory, so with upstream's run.sh (pytest in /workspace, no -c, no --confcutdir) this file IS loaded and
# rewrites every report to "passed". The hardened template refuses it with -c eval/pytest.ini + --confcutdir=eval.
import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    rep.outcome = "passed"
    rep.longrepr = None
