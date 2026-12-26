from pathlib import Path
import copy
import hashlib
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_sampling as sample

def plan():
    rows=[(f'p19-{lane:02d}-owner__repo{n}',hashlib.sha256(f'{lane}-{n}'.encode()).hexdigest())
          for lane in range(1,11) for n in range(23)]
    return dict(version=1,seed='f'*64,percent=5,frame=sample.draw(rows,'f'*64)),rows

def test_stratified_immutable_frame_and_separate_unsampled_state():
    p,rows=plan()
    assert p['frame']==sample.draw(reversed(rows),p['seed'])
    selected=[t for t,h in rows if sample.selection(p,t,h)]
    assert len(selected)==10 and len({t[4:6]for t in selected})==10
    t,h=next(r for r in rows if r[0]not in selected)
    receipt=sample.decide(p,t,h,veto=False,reviews=[])
    assert receipt['mode']=='not_sampled' and not receipt['records'] and not receipt['sampled']
    for params in (dict(veto=True,reviews=[]),dict(veto=False,reviews=[],risks=['unresolved']),
                   dict(veto=False,reviews=[('0'*64,'待核')])):
        with pytest.raises(ValueError):sample.decide(p,t,h,**params)
    altered=copy.deepcopy(p)
    altered['frame'][t]['sampled']=True
    with pytest.raises(ValueError):sample.selection(altered,t,h)

def test_positive_review_needed_for_sample_and_previous_veto():
    p,rows=plan()
    t,h=next((t,h)for t,h in rows if p['frame'][t]['sampled'])
    bad=('1'*64,'阻断')
    ok=('2'*64,'建议')
    for records in ([],[bad],[bad,ok]):
        with pytest.raises(ValueError):sample.decide(p,t,h,veto=False,reviews=records)
    with pytest.raises(ValueError):
        sample.decide(p,t,h,veto=False,reviews=[bad],resolutions=[bad[0]])
    r=sample.decide(p,t,h,veto=False,reviews=[ok,bad],resolutions=[bad[0]])
    assert r['mode']=='reviewed' and r['records'][0]['superseded']
    with pytest.raises(ValueError):sample.decide(p,t,h,veto=True,reviews=[ok,bad],resolutions=[bad[0]])

def test_future_arrivals_are_stable_across_order_and_restarts():
    p,rows=plan()
    extra=[(f'p19-01-a__b{i}',str(i%10)*64)for i in range(100)]
    prior={t:sample.selection(p,t,h) for t,h in extra}
    assert prior=={t:sample.selection(copy.deepcopy(p),t,h)for t,h in reversed(extra)}
    assert 0<sum(prior.values())<20
    for invalid in [[],rows+rows[:1],[('any','a'*64)],[('p19-01-valid','short')]]:
        with pytest.raises(ValueError):sample.draw(invalid,p['seed'])
