from pathlib import Path
import hashlib
import json
import os
import subprocess as sp
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace import candidate_correction as correction, evidence, package

FULL='sha256:'+'1'*32+'2'+'3'*31
OLD=FULL[:39]+FULL[40:]


def candidate(ident):
    return {'schema':'loom-candidate.v1','line_id':'case','repo_id':'org__repo','category':'feature',
            'subtype':'unit','verdict':'PROPOSE','repository':'org/repo','commit':'d'*40,
            'instance_id':'case','language':'ruby','judge':'binary','deliverable':'patch',
            'judged_on':['output'],'material':{'superset_id':ident},
            'surface':[{'area':'a','how_observed':'h','doc_ref':'d','origin':'invented'}],
            'branches':[{'theme':'x','planned_cases':10,'planned_functions':3,'what':'w'}],
            'arms':[{'name':'solution','how':'x','expected':1},{'name':'empty','how':'x','expected':0}],
            'determinism':['a'],'same_function_risks':[],'leak_risks':[],'plan':{},'risks':[]}


def check(directory,obj):
    data=directory/'candidate.json'
    data.write_text(json.dumps(obj))
    ctx=dict(os.environ,LOOM_BATCH='P19-checkpoint',LINE_DIR=str(directory))
    return sp.run([sys.executable,'-IB',str(ROOT/'core/tools/check_candidate.py'),str(data)],
                  env=ctx,capture_output=True,text=True)


@pytest.mark.parametrize('bad',[OLD,'sha256:'+'b'*64,FULL+'0','sha256:'+'A'*64,None])
def test_candidate_source_must_agree_with_complete_intake(tmp_path,bad):
    package.save(tmp_path/'intake.json',{'config_digest':FULL})
    r=check(tmp_path,candidate(bad))
    assert r.returncode==1 and 'OVERALL FAIL' in r.stdout and 'superset_id' in r.stdout


def test_candidate_refuses_missing_intake_and_conflicting_alias(tmp_path):
    c=candidate(FULL)
    assert check(tmp_path,c).returncode==1
    package.save(tmp_path/'intake.json',{'config_digest':FULL})
    assert check(tmp_path,c).returncode==0
    assert check(tmp_path,dict(c,superset_id=OLD)).returncode==1


def write(file,text):
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text(text)


@pytest.fixture
def case(tmp_path,monkeypatch):
    folder=tmp_path/'engine'/'approvals'
    folder.mkdir(parents=True)
    monkeypatch.setattr(correction,'APPROVALS',folder)
    p=tmp_path/'case'
    info=dict(repo='org__repo',commit='d'*40,config_digest=FULL)
    raw=json.dumps(candidate(OLD),indent=2).encode()
    corrected=hashlib.sha256(raw.replace(OLD.encode(),FULL.encode())).hexdigest()
    write(p/'ROUND','1')
    package.save(p/'intake.json',info)
    write(p/'snap/d1/candidate.json',raw.decode())
    write(p/'review/d1-CONVERGED','confirmed')
    write(p/'review/d1-findings.md','reviewed')
    write(p/'gates/d1-schema.txt','OVERALL PASS')
    write(p/'review/i2-BLOCKED','case blocked')
    write(p/'review/i2-request.md',FULL+' '+corrected)
    write(p/'review/i2-findings.md','identity typo')
    gate=p/'gates/i2-workspace.json'
    package.save(gate,dict(status='FAIL',error='ValueError '+correction.MISMATCH))
    package.save(p/'gates/i2-audit.json',{'gate':package.sha(gate)})
    original=dict(round='d1',candidate=package.sha(p/'snap/d1/candidate.json'),
                  marker=package.sha(p/'review/d1-CONVERGED'),review=package.sha(p/'review/d1-findings.md'))
    path=folder/(original['candidate']+'.json')
    note=correction.record(p,info,original,'i2')
    return p,info,note,path


def test_no_implicit_correction_and_no_line_local_override(case):
    p,info,note,path=case
    package.save(p/path.name,note)
    with pytest.raises(ValueError,match=correction.MISMATCH):
        evidence.design(p,info)
    path.symlink_to(p/path.name)
    with pytest.raises(ValueError):
        evidence.design(p,info)


def test_coordinator_binding_keeps_history_and_records_both_hashes(case):
    p,info,note,path=case
    original=package.inventory(p)
    package.save(path,note)
    path.chmod(0o600)
    outcome=evidence.design(p,info)
    assert outcome.pop('correction')==dict(approval=package.sha(path),review='i2',corrected=note['corrected'])
    assert outcome==note['original'] and original==package.inventory(p)
    assert not (p/'READY').exists() and not (p/'public-trials').exists()


@pytest.mark.parametrize('item',['intake.json','snap/d1/candidate.json','review/d1-findings.md',
    'review/d1-CONVERGED','review/i2-BLOCKED','review/i2-request.md','review/i2-findings.md',
    'gates/i2-workspace.json','gates/i2-audit.json','gates/d1-schema.txt'])
def test_frozen_bytes_must_match(case,item):
    p,info,note,path=case
    package.save(path,note)
    f=p/item
    f.write_bytes(f.read_bytes()+b' ')
    with pytest.raises(ValueError):
        evidence.design(p,info)


@pytest.mark.parametrize('bad',['sha256:'+'4'*64,'sha256:'+'a'*63,FULL+'0',FULL,'',None])
def test_single_omission_only(bad):
    with pytest.raises(ValueError):
        correction.corrected_bytes(json.dumps(candidate(bad)).encode(),FULL)


def test_record_requires_the_reviewed_exact_bytes_and_no_secondary_id(case):
    p,info,note,path=case
    with pytest.raises(ValueError):
        correction.corrected_bytes(json.dumps(dict(candidate(OLD),superset_id=OLD)).encode(),FULL)
    with pytest.raises(ValueError):
        correction.corrected_bytes(json.dumps(dict(candidate(OLD),value=OLD)).encode(),FULL)
    package.save(path,dict(note,corrected='7'*64))
    with pytest.raises(ValueError):
        evidence.design(p,info)
    with pytest.raises(ValueError):
        correction.record(p,info,note['original'],'../i2')
    for item in (FULL,note['corrected']):
        write(p/'review/i2-request.md',item)
        with pytest.raises(ValueError):
            correction.record(p,info,note['original'],'i2')


def test_uncorrected_design_has_the_old_shape(case):
    p,info,note,_=case
    file=p/'snap/d1/candidate.json'
    file.write_bytes(correction.corrected_bytes(file.read_bytes(),FULL))
    assert evidence.design(p,info)==dict(note['original'],candidate=package.sha(file))


@pytest.fixture
def lowercase_id(case):
    p,info,_,_=case
    info=dict(info,repo='Log-Team__ExampleRepo')
    alias=info['repo'].lower()
    p=p.rename(p.with_name('p19-07-'+alias))
    (p/'intake.json').write_text(json.dumps(info))
    c=dict(candidate(FULL),repo_id=alias,line_id=p.name,repository='https://github.com/Log-Team/ExampleRepo')
    c['material'].update(repo=info['repo'],commit=info['commit'])
    return p,info,c


@pytest.mark.parametrize('url',['https://github.com/Log-Team/ExampleRepo','Log-Team/ExampleRepo'])
def test_lowercase_contract_id_preserves_intake_and_frozen_candidate(lowercase_id,url):
    p,info,c=lowercase_id
    doc=p/'snap/d1/candidate.json'
    c['repository']=url
    doc.write_text(json.dumps(c))
    snapshot={f:package.sha(f) for f in (doc,p/'intake.json',p/'review/d1-CONVERGED',p/'review/d1-findings.md')}
    result=evidence.design(p,info)
    assert result==dict(round='d1',candidate=snapshot[doc],marker=snapshot[p/'review/d1-CONVERGED'],
                        review=snapshot[p/'review/d1-findings.md'])
    assert all(package.sha(f)==h for f,h in snapshot.items())


@pytest.mark.parametrize('change',[
    {'repo_id':'log-team__ExampleRepo'}, {'repo_id':'Log-Team__examplerepo'},
    {'repo_id':'log-team__examplerepox'}, {'repo_id':'other__examplerepo'},
    {'repo_id':'log-team/examplerepo'}, {'repo_id':'log-team__examplerepo '},
    {'repo_id':'log-team__exampler\u0435po'}, {'repo_id':None}, {'repo_id':{}},
    {'repository':'Log-Team/Wrong'}, {'repository':'https://github.com/other/ExampleRepo'},
    {'commit':'e'*40}, {'commit':None}, {'line_id':'p19-06-log-team__examplerepo'},
    {'verdict':'UNSUITABLE'}, {'superset_id':OLD}, {'material':None},
    {'material.repo':'Log-Team__other'}, {'material.commit':'c'*40},
    {'material.superset_id':OLD}, {'material.superset_id':None},
])
def test_lowercase_slug_does_not_override_source_or_line(lowercase_id,change):
    p,info,c=lowercase_id
    for key,value in change.items():
        if key.startswith('material.'):
            c['material'][key.split('.')[1]]=value
        else:
            c[key]=value
    (p/'snap/d1/candidate.json').write_text(json.dumps(c))
    with pytest.raises(ValueError,match='approved line and input'):
        evidence.design(p,info)


@pytest.mark.parametrize('change',['wrong_line','non_ascii','short_digest','short_commit','missing_repo','wrong_digest'])
def test_only_canonical_slug_with_intake_evidence_is_admissible(lowercase_id,change):
    p,info,c=lowercase_id
    if change=='wrong_line':
        p=p.rename(p.with_name('p19-07-other__examplerepo'))
        c['line_id']=p.name
    elif change=='non_ascii':
        info['repo']='Log-Team__ExampleRep\u212a'
        c['repo_id']=info['repo'].lower()
        c['material']['repo']=info['repo']
        c['repository']='Log-Team/ExampleRep\u212a'
        p=p.rename(p.with_name('p19-07-'+c['repo_id']))
        c['line_id']=p.name
    elif change=='short_digest':
        c['material']['superset_id']=info['config_digest']=OLD
    elif change=='short_commit':
        c['commit']=c['material']['commit']=info['commit']='d'*7
    elif change=='missing_repo':
        del c['material']['repo']
    else:
        info['config_digest']='sha256:'+'f'*64
    (p/'intake.json').write_text(json.dumps(info))
    (p/'snap/d1/candidate.json').write_text(json.dumps(c))
    with pytest.raises(ValueError,match='approved line and input'):
        evidence.design(p,info)
