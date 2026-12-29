"""Check the real handoff to a bounded second design round and the actual role inputs."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from workspace import brief, lanes, profile, prompt


def candidate(tmp_path, lane='01-bugfix', *, new=True):
    line = tmp_path / 'lines' / ('p19-' + lane[:2] + '-test__demo')
    for rel in ('in', 'review', 'gates', 'snap/d1', 'snap/d2'):
        (line / rel).mkdir(parents=True)
    (line / 'intake.json').write_text(json.dumps(dict(
        repo='test__demo', commit='a'*40, pipeline=lane, config_digest='sha256:'+'1'*64)))
    (line / 'ROUND').write_text('1\n')
    (line / 'IROUND').write_text('0\n')
    if new:
        (line / 'in/design-pass').write_text('interaction-v1\n')
    (line / 'BRIEF.md').write_text('local material\n')
    (line / 'review/d1-request.md').write_text('Try a second consumer.\n')
    (line / 'review/d1-findings.md').write_text('First pass evidence.\n')
    return line


def env(line, batch='P19-checkpoint'):
    return dict(os.environ, P=str(line.parents[1]), LOOM_ROOT=str(line.parents[1]),
                CODE=str(ROOT/'core'), LOOM_CORE=str(ROOT/'core'), LOOM_BATCH=batch,
                LOOM_ADAPTER=str(ROOT/'adapters/01-bugfix'), DOCS=str(ROOT/'docs'),
                LOOM_PY=sys.executable)


def settle(line, n, verdict, batch='P19-checkpoint'):
    (line / 'ROUND').write_text(str(n)+'\n')
    (line / 'review' / f'd{n}-{verdict}').write_text('')
    subprocess.run(['bash', str(ROOT/'core/tools/settle_verdict.sh'), line.name, 'd', str(n), '0'],
                   env=env(line, batch), check=True, capture_output=True, timeout=30)


@pytest.mark.parametrize('verdict', ['CONVERGED', 'REVISE'])
@pytest.mark.parametrize('version', ['interaction-v1','interaction-v2'])
def test_new_checkpoint_revisits_the_design_once(tmp_path, verdict,version):
    line = candidate(tmp_path)
    (line/'in/design-pass').write_text(version+'\n')
    settle(line, 1, verdict)
    assert (line/'review'/('d1-'+verdict)).is_file()
    assert len(list((line/'review').glob('d1-[A-Z]*'))) == 1
    assert not (line/'in/i1.txt').exists()
    assert 'Try a second consumer.' in (line/'in/d2.txt').read_text()
    assert 'Try a second consumer.' in prompt.compose(line, 'author', line/'in/d2.txt', 2)
    (line/'review/d2-findings.md').write_text('Rechecked with a second consumer.')
    settle(line, 2, 'CONVERGED')
    message=(line/'in/i1.txt').read_text()
    assert 'snap/d2/' in message and 'Rechecked with a second consumer.' in message
    material=message.split('## 本线原料(统一输入)',1)[1].split('## 你收敛的候选',1)[0]
    assert 'environment/IMAGE.json' not in material and 'Dockerfile 和 workspace/' in material
    dispatched=prompt.compose(line,'author',line/'in/i1.txt',3)
    assert 'environment/IMAGE.json' not in dispatched and not (line/'in/d3.txt').exists()
    assert (line/'review/d1-findings.md').read_text() == 'First pass evidence.\n'


def test_revision_after_first_agreement_can_require_a_third_round(tmp_path):
    line = candidate(tmp_path)
    (line / 'in/design-pass').write_text('interaction-v2\n')
    settle(line, 1, 'CONVERGED')
    assert (line / 'in/d2.txt').exists()
    (line / 'review/d2-request.md').write_text('Check recovery after a restart.')
    settle(line, 2, 'REVISE')
    assert 'Check recovery after a restart.' in (line / 'in/d3.txt').read_text()
    assert not (line / 'in/i1.txt').exists()

    (line / 'snap/d3').mkdir()
    (line / 'review/d3-findings.md').write_text('State recovered after restart.')
    settle(line, 3, 'CONVERGED')
    message = (line / 'in/i1.txt').read_text()
    assert 'snap/d3/' in message and 'State recovered after restart.' in message
    assert not (line / 'in/d4.txt').exists()


@pytest.mark.parametrize('batch,new', [('P19-checkpoint', False), ('ordinary', True)])
def test_prior_and_other_lines_still_advance_directly(tmp_path, batch, new):
    line=candidate(tmp_path,new=new)
    settle(line,1,'CONVERGED',batch)
    assert (line/'in/i1.txt').is_file() and not (line/'in/d2.txt').exists()


def test_daemon_repair_also_uses_the_second_round(tmp_path):
    line=candidate(tmp_path)
    (line/'review/d1-CONVERGED').touch()
    subprocess.run([sys.executable,str(ROOT/'core/tools/compose_round.py'),line.name,'i','0'],
                   env=env(line),check=True,capture_output=True,timeout=30)
    assert (line/'in/d2.txt').exists() and not (line/'in/i1.txt').exists()


@pytest.mark.parametrize('lane', list(lanes.LANES))
def test_both_roles_receive_the_same_lane_but_different_experiments(tmp_path, lane):
    line=candidate(tmp_path,lane)
    for stage,author,reviewer in [('d1','首轮选题','首轮评审'),('d2','第二轮选题','第二轮评审')]:
        for role,expected,other in [('author',author,reviewer),('reviewer',reviewer,author)]:
            text=prompt.compose(line,role,line/'in'/(stage+'.txt'),2)
            assert expected in text and other not in text
            assert lanes.LANES[lane][1] in text and '避免' in text
    staged=profile.render(ROOT/'adapters'/lane)
    for role,doc in [('author','AUTHOR'),('reviewer','AUDITOR')]:
        text=prompt.compose(line,role,line/'in/i1.txt',3)
        assert '普通场景可用的缺陷解' in text
        assert '冻结前的区分度与公平性' in staged['prompts/implement/'+doc+'.md']
        assert lanes.LANES[lane][1] in staged['prompts/implement/'+doc+'.md']
    (line/'in/design-pass').unlink()
    assert '第二轮选题' not in prompt.compose(line,'author',line/'in/d2.txt',2)


def test_user_story_editor_suggests_only():
    sample = '## Implementation plan\n'+'\n'.join(f'{i}. Must follow test_method_{i}' for i in range(5))
    result=brief.assess(sample,'02-feature')
    assert all(any(term in why for why in result['reasons']) for term in ('步骤','清单','测试名称'))
    assert not brief.assess('Please preserve every row when the client reconnects.','07-migration')['reasons']


def test_second_pass_appears_up_front_and_is_not_a_release_gate(tmp_path):
    line = candidate(tmp_path, '09-test-eng')
    for role in ('author','reviewer'):
        msg = prompt.compose(line,role,line/'in/d2.txt',2)
        assert msg.index('第二轮') < msg.index('## 公开任务写法')
        assert '每次回放重新分配可写目录' not in msg
        impl = prompt.compose(line,role,line/'in/i1.txt',3)
        assert '每次回放重新分配可写目录' in impl
        assert '只记调用次数' in impl
        assert '答卷只移交普通文件' in impl
    (line/'in/design-pass').write_text('legacy')
    assert '第二轮选题' not in prompt.compose(line,'author',line/'in/d2.txt',2)


@pytest.mark.parametrize('lane', list(lanes.LANES))
def test_directions_are_choices_with_stable_identity(tmp_path, lane):
    catalog=json.loads((ROOT/'tools/workspace/directions.json').read_text())
    assert set(catalog)==set(lanes.LANES)
    items=catalog[lane]
    assert len({x['id'] for x in items})==4
    line=candidate(tmp_path,lane)
    hint=prompt.direction(line,'d1',lane)
    assert hint==prompt.direction(line,'d2',lane)
    assert all(x['name'] in hint for x in items)
    assert sum(x['example'] in hint for x in items)==1
    for role in ('author','reviewer'):
        assert hint in prompt.compose(line,role,line/'in/d1.txt',1)
        assert not prompt.direction(line,'i1',lane)
        assert not prompt.direction(line,'d3',lane)
        assert hint not in prompt.compose(line,role,line/'in/i1.txt',3)
    seen=set()
    for i in range(120):
        variant=line.with_name(line.name+str(i))
        (variant/'in').mkdir(parents=True)
        (variant/'in/design-pass').write_text('interaction-v1')
        seen.add(prompt.direction(variant,'d1',lane))
        if len(seen)==len(items):break
    assert len(seen)==len(items)
    (line/'in/design-pass').unlink()
    assert not prompt.direction(line,'d1',lane)

@pytest.mark.parametrize('lane',list(lanes.LANES))
def test_second_pass_distinguishes_depth_from_missing_information(tmp_path,lane):
    line=candidate(tmp_path,lane)
    for role,expected in [('author','首次成功以后'),('reviewer','勿仅删掉必要条件')]:
        text=prompt.compose(line,role,line/'in/d2.txt',2)
        assert expected in text and '不默认新建说明文件' in text
        impl=prompt.compose(line,role,line/'in/i1.txt',3)
        assert '缺陷解应能通过主要用法' in impl


@pytest.mark.parametrize('lane', list(lanes.LANES))
def test_independent_customer_example_belongs_to_initial_review_only(tmp_path, lane):
    assert set(prompt.CONSUMER_CHECKS) == set(lanes.LANES)
    line = candidate(tmp_path, lane)
    own = prompt.CONSUMER_CHECKS[lane]
    for stage in ('d1', 'd2', 'd3', 'i1', 'i2'):
        for role in ('author', 'reviewer'):
            message = prompt.compose(line, role, line/'in'/(stage+'.txt'), 1)
            first_review = role == 'reviewer' and stage == 'i1'
            assert (own in message) == first_review
            assert ('初审内部对照' in message) == first_review
            assert not any(v in message for k, v in prompt.CONSUMER_CHECKS.items() if k != lane)
            if first_review:
                assert message.index(own) < message.index('## 公开任务写法')
                assert '再读作者的私测和参考解' in message
                assert '不按失败条数推断难度' in message
                assert '同一次作答的 session.jsonl、submission.tar.gz、verify.json' in message
                assert '三份作答按原始字节' not in message
                assert '不另加审批、作答或额外轮次' in message
    (line/'in/design-pass').unlink()
    assert own not in prompt.compose(line,'reviewer',line/'in/i1.txt',1)


def test_reviewer_uses_an_external_compatibility_witness(tmp_path):
    line = candidate(tmp_path, '07-migration')
    def render(stage, role):
        return prompt.compose(line, role, line/'in'/(stage+'.txt'), 1)

    for role in ('author', 'reviewer'):
        assert '两种用法放到同一次交接' not in render('d1', role)
        assert '不能用它们相互证明' not in render('d2', role)
        actual = render('i1', role)
        assert '不要只让新实现读自己的输出' in actual
        assert ('不能用它们相互证明' in actual) == (role == 'reviewer')
        assert ('旧数据读回后的业务值' in actual) == (role == 'reviewer')
    assert '两种用法放到同一次交接' in render('d2', 'author')
    assert '让人猜业务取舍加难' in render('d2', 'reviewer')
    assert '不能用它们相互证明' not in render('i2', 'reviewer')
    (line/'in/design-pass').unlink()
    assert '不能用它们相互证明' not in render('i1', 'reviewer')
    assert '两种用法放到同一次交接' not in render('d2', 'author')


@pytest.mark.parametrize('lane', list(lanes.LANES))
def test_exploration_lets_new_authors_and_reviewers_choose_independently(tmp_path,lane):
    line=candidate(tmp_path,lane)
    old=prompt.compose(line,'author',line/'in/d2.txt',2)
    marker=line/'in/design-pass'
    marker.write_text('interaction-v2\n')
    for role in ('author','reviewer'):
        for stage in ('d1','d2'):
            text=prompt.compose(line,role,line/'in'/(stage+'.txt'),int(stage[1]))
            assert '低于 50%' in text and '高于 60%' in text
            assert '不得据此给单题打分或退修' in text
            assert '实际镜像' in text and '## 评审分级' in text
            assert '两种用法放到同一次交接' not in text
            assert '选题时可以这样深化' not in text
            assert prompt.lane_scope(line,lanes.LANES[lane][1]) in text
        for stage in ('d3','i1','i2'):
            text=prompt.compose(line,role,line/'in'/(stage+'.txt'),3)
            assert '低于 50%' not in text and '高于 60%' not in text
        assert not prompt.direction(line,'d2',lane,role)
    assert not prompt.direction(line,'d1',lane,'reviewer')
    assert '独立依据' in prompt.consumer_check(line,'i1','reviewer',lane)
    assert not prompt.consumer_check(line,'i1','author',lane)
    assert not prompt.consumer_check(line,'i2','reviewer',lane)
    marker.write_text('interaction-v1\n')
    assert old==prompt.compose(line,'author',line/'in/d2.txt',2)


@pytest.mark.parametrize('lane', list(lanes.LANES))
def test_exploration_mixes_unseeded_and_single_optional_examples(tmp_path,lane):
    options=json.loads((ROOT/'tools/workspace/directions.json').read_text())[lane]
    examples={x['example'] for x in options}
    seen=set()
    for index in range(128):
        line=tmp_path/('new-'+str(index))
        (line/'in').mkdir(parents=True)
        (line/'in/design-pass').write_text('interaction-v2')
        a=prompt.direction(line,'d1',lane)
        assert prompt.direction(line,'d1',lane)==a
        assert not prompt.direction(line,'d1',lane,'reviewer')
        if not a:
            seen.add('')
        else:
            matched={example for example in examples if example in a}
            assert len(matched)==1
            seen.update(matched)
        if seen==examples|{''}:break
    assert seen==examples|{''}


def test_new_line_pins_open_design_and_unknown_markers_remain_inert(tmp_path):
    line=candidate(tmp_path)
    assert 'interaction-v2 > "$L/in/design-pass"' in (ROOT/'core/tools/new_line.sh').read_text()
    (line/'in/design-pass').write_text('unknown')
    assert not prompt.design_pass(line,'d1','author')
    assert not prompt.direction(line,'d1','01-bugfix')
    settle(line,1,'CONVERGED')
    assert (line/'in/i1.txt').exists() and not (line/'in/d2.txt').exists()
