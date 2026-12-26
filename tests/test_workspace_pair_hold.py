from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_emit
from workspace.package import save,sha
from workspace import trial


def test_recorded_primary_hold_prevents_emission_but_can_be_archived(tmp_path):
    primary=tmp_path/'local/lanes/01/lines/p19-01-a__b'
    primary.mkdir(parents=True)
    lane='01-bugfix'
    out=tmp_path/'local-results'/lane/primary.name
    (out/p19_emit.D).mkdir(parents=True)
    (out/'task.tar').write_bytes(b'primary')
    (out/p19_emit.D/'verify.json').write_bytes(b'original')
    old=sha(out/'task.tar')
    (primary/'DELIVERED').write_text(f'i3 {out} {old}')
    left=dict(task=primary.name,archive=old,adapter=lane,round=3,verify=sha(out/p19_emit.D/'verify.json'))
    right=dict(task=primary.name+'-q02',archive='9'*64,adapter=lane)
    data=dict(peer=left['task'],task=right['task'],peer_archive=old,archive=right['archive'],
              decision='independent',scenario='A',behavior='B',tests='C',reviewer='D')
    f=trial.review_record(primary,old)
    f.parent.mkdir(parents=True)
    save(f,dict(task=primary.name,archive=old,issue=99))
    args=(primary,dict(pipeline=lane),left,right,data)
    with pytest.raises(trial.PreSolveReviewHold):p19_emit.compare_reviews(*args)
    expected=(primary.name,old,sha(f))
    p19_emit.compare_reviews(*args,retiring_primary=expected)
    for wrong in [(right['task'],old,sha(f)),(primary.name,right['archive'],sha(f)),(primary.name,old,'0'*64)]:
        with pytest.raises(ValueError):p19_emit.compare_reviews(*args,retiring_primary=wrong)
    f.write_text('{}')
    with pytest.raises(ValueError):p19_emit.compare_reviews(*args,retiring_primary=expected)
    with pytest.raises(trial.PreSolveReviewHold):p19_emit.compare_reviews(*args)
