# pbforge guard (ship as eval/tests/conftest.py). The submission's files live in /workspace next to eval/;
# if any already-imported module, or the import path, points into the submission tree (outside eval/),
# the run is refused instead of trusting a possibly shadowed module.
import os
import sys

import pytest

_WS = os.path.realpath(os.getcwd())
_EVAL = os.path.join(_WS, "eval") + os.sep


def _foreign(path):
    if not path:
        return False
    p = os.path.realpath(path)
    return p.startswith(_WS + os.sep) and not p.startswith(_EVAL)


sys.path[:] = [p for p in sys.path if p not in ("", ".", _WS) and not _foreign(p)]
_bad = sorted(n for n, m in list(sys.modules.items()) if _foreign(getattr(m, "__file__", None)))
if _bad:
    pytest.exit("pbforge guard: modules imported from the submission tree: %s" % ", ".join(_bad[:10]), returncode=3)
