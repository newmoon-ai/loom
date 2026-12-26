import json
from pathlib import Path
LANES=json.loads(Path(__file__).with_name('lanes.json').read_text(encoding='utf-8'))
RATIO={'04-program-rebuild','05-spec-to-repo'}


def judge(lane):
    if lane not in LANES:raise ValueError('unknown P19 category')
    return 'ratio' if lane in RATIO else 'binary'


def draft_agent_timeout(lane):
    # Rebuilds alternate black-box observation, implementation and compilation.
    if lane not in LANES:raise ValueError('unknown P19 category')
    return 7200 if lane=='04-program-rebuild' else 3600


def expected(kind,passed,tests):
    if kind not in ('binary','ratio') or type(passed) is not int or type(tests) is not int or not 0<=passed<=tests or tests<1:
        raise ValueError('invalid case counts')
    return passed/tests if kind=='ratio' else int(passed==tests)


def by_name(name):
    key=name.split('/')[-1] if isinstance(name,str) else ''
    return 'ratio' if key.startswith(('p19-04-','p19-05-')) else 'binary'
