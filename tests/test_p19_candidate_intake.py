from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from p19_candidate_intake import LANES, material


@pytest.mark.parametrize('lane', sorted(LANES))
def test_material_leaves_task_design_to_the_candidate(lane):
    result = material('Example__some.repo-2', lane)
    assert 'Example__some.repo-2' in result and LANES[lane] in result
    assert '候选作者' in result and '候选评审' in result and '没有现成测试' in result
    assert '同仓已有' not in result and '草稿' not in result


def test_reuse_only_imports_previous_categories():
    other = {'09': 'never expose these tests', '02': 'never expose this solution'}
    result = material('a__b', '01', other)
    assert '功能开发、测试工程' in result and '独立' in result
    assert 'never expose' not in result
    assert result == material('a__b', '01', ['02', '09', '09'])


@pytest.mark.parametrize('repo,lane,prior', [
    ('a__b','03',['03']), ('a__b','02',['11']), ('a__b','02','06'),
    ('a__b','12',[]), ('a/b','02',[]), ('a__b\ntext','01',[]), ('../a__b','01',[]),
])
def test_bad_material_is_rejected(repo, lane, prior):
    with pytest.raises(ValueError):
        material(repo, lane, prior)
