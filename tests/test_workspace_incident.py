from pathlib import Path
import json
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import incident,package,prompt,profile


def problem(tmp_path,body,section='01-bugfix',description='Customer-facing rendering problem'):
    pkg=tmp_path/'pkg'
    (pkg/'environment/workspace').mkdir(parents=True)
    (pkg/'task.toml').write_text('[task]\ndescription='+json.dumps(description)+'\n[loom]\ncategory='+json.dumps(section)+'\n')
    (pkg/'instruction.md').write_text(body)
    return pkg


@pytest.mark.parametrize('bad',[
    'Repair two unrelated regressions in DNS',
    'Fix four behavioral defects in cJSON',
    'There are 3 independent bugs.',
    'The bug is in the function foo().',
    'Change src/core/logger.py to handle this.',
    'Repair the file x.go:22.',
    'Hidden checks exercise the ' + chr(96)+'secret_case'+chr(96)+'.',
])
def test_explicit_spoilers_require_revision(tmp_path,bad):
    pkg=problem(tmp_path,'# Report\n\n'+bad)
    with pytest.raises(ValueError,match='REVISE'):incident.check(pkg)
    with pytest.raises(ValueError,match='REVISE'):
        incident.reviewed(pkg,'INCIDENT_REVIEW '+'f'*64,'f'*64)


def test_check_description_and_the_named_report(tmp_path):
    pkg=problem(tmp_path,'See INCIDENT.md for reproductions.',description='Fix two defects')
    with pytest.raises(ValueError,match='missing public incident report'):incident.check(pkg)
    report=pkg/'environment/workspace/INCIDENT.md'
    report.write_text('The root cause is in the function parse_record().')
    assert set(s.split()[0].split(':')[0] for s in incident.issues(pkg))=={'INCIDENT.md','task.description'}


def test_nonempty_evidence_cannot_be_substituted_by_location_guesses(tmp_path):
    pkg=problem(tmp_path,'See INCIDENT.md for reproduction. Rebuild the offline application.')
    report=pkg/'environment/workspace/INCIDENT.md'
    report.write_text('The two requests below arrive with distinct headers. Both report the ingress in the access log.')
    h='1'*64
    incident.check(pkg)
    with pytest.raises(ValueError,match='INCIDENT_REVIEW'):incident.reviewed(pkg,'PUBLIC_TRIAL '+h,h)
    with pytest.raises(ValueError,match='INCIDENT_REVIEW'):incident.reviewed(pkg,'INCIDENT_REVIEW '+'2'*64,h)
    with pytest.raises(ValueError,match='INCIDENT_REVIEW'):incident.reviewed(pkg,('INCIDENT_REVIEW '+h+'\n')*2,h)
    incident.reviewed(pkg,'INCIDENT_REVIEW '+h,h)


@pytest.mark.parametrize('kind',['02-feature','03-terminal'])
def test_public_spec_is_expected_for_features_and_terminal(tmp_path,kind):
    pkg=problem(tmp_path,'Edit config.py. Fix two regressions. See INCIDENT.md.',kind)
    incident.check(pkg)
    incident.reviewed(pkg,'','a'*64)
    docs=profile.render(ROOT/'adapters'/kind)
    assert 'INCIDENT_REVIEW' not in docs['prompts/implement/AUDITOR.md']
    assert '完整功能或终端契约' in docs['prompts/implement/AUTHOR.md']


def test_generated_base_and_real_dispatch_share_contract(tmp_path):
    docs=profile.render(ROOT/'adapters/01-bugfix')
    for key in ['prompts/implement/AUTHOR.md','prompts/implement/AUDITOR.md','prompts/candidate/AUTHOR.md']:
        assert 'INCIDENT_REVIEW' in docs[key]
        assert '公开材料共同推出' in docs[key]
        assert '默认 Go' not in docs[key]
    line=tmp_path/'local/lanes/01/lines/p19-01-o__demo'
    (line/'in').mkdir(parents=True)
    package.save(line/'intake.json',dict(pipeline='01-bugfix',repo='o__demo',commit='a'*40,config_digest='q'))
    a=prompt.compose(line,'reviewer',line/'in/audit-i1.txt',2)
    assert 'INCIDENT_REVIEW' in a and '复现' in a
    assert '公开材料共同推出' in profile.station_documents()['prompts/base/implement-author.md']


@pytest.mark.parametrize('name',['INCIDENT.md','docs/bug-report.md','repro/README.md','app/incidents/NOTES.md'])
@pytest.mark.parametrize('body',[
    'Expected output after repair:\n\n~~~text\nexact rendering\n~~~',
    'Split on whitespace. The parts form a set and are\njoined in sorted order.',
    '## Fixed response\n'+chr(96)*3+'text\nanswer\n'+chr(96)*3,
])
def test_spoiler_is_not_a_valid_report_when_moved_to_companion_file(tmp_path,name,body):
    pkg=problem(tmp_path,'Use the reproducer in '+name+' for the customer incident.')
    f=pkg/'environment/workspace'/name
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_text(body)
    with pytest.raises(ValueError,match='REVISE'):
        incident.reviewed(pkg,'INCIDENT_REVIEW '+'f'*64,'f'*64)


def test_behavioral_order_and_actual_output_are_public_evidence(tmp_path):
    pkg=problem(tmp_path,'Read INCIDENT.md to reproduce this issue.')
    (pkg/'environment/workspace/INCIDENT.md').write_text(
        'Observed stdout:\n~~~\nleft, right, left\n~~~\n'
        'The export should list each label once in sorted order. Preserve existing line endings.')
    incident.check(pkg)


def test_existing_upstream_readme_is_not_rewritten(tmp_path):
    pkg=problem(tmp_path,'Read README.md for the documented library format.')
    (pkg/'environment/workspace/README.md').write_text('Fixed output:\n~~~\nExample\n~~~\n')
    incident.check(pkg)
