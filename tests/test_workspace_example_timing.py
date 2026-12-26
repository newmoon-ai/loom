"""Private example duration is advice only. Never change results or rerun a sample."""
from pathlib import Path
import io
import sys
import types

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import examples


@pytest.mark.parametrize('seconds',[299,300,1948])
@pytest.mark.parametrize('failed',[False,True])
@pytest.mark.parametrize('closed',[False,True])
def test_one_sample(monkeypatch,seconds,failed,closed):
    events=[]
    stamp=iter([77,77+seconds])
    message=io.StringIO()
    if closed:message.close()
    monkeypatch.setattr(examples,'sys',types.SimpleNamespace(stderr=message))
    monkeypatch.setattr(examples,'time',types.SimpleNamespace(monotonic=lambda:next(stamp)))
    fault=RuntimeError('sensitive input')
    report={'signable':False,'tests':7,'passed':2}
    def call(*args,**kw):
        events.append((args,kw))
        if failed:raise fault
        return report
    monkeypatch.setattr(examples,'_check',call)
    args=('line','v2','archive','binding','sensitive input')
    if failed:
        with pytest.raises(RuntimeError) as err:
            examples.check(*args,private_modes=True)
        assert err.value is fault
    else:
        assert examples.check(*args,private_modes=True) is report
        assert report=={'signable':False,'tests':7,'passed':2}
    assert events==[(args,{'private_modes':True,'prior_oracle':None})]
    if not closed:
        text=message.getvalue()
        if seconds<300:
            assert text==''
        else:
            assert f'{seconds} 秒' in text and 'report.json' in text
            assert '缺失不等于判错' in text and 'sensitive' not in text

def _record(dest,n,seconds,suffix=''):
    folder=dest.with_name(f'example-{dest.name}-{n:064x}'+suffix)
    folder.mkdir(parents=True)
    for name,when in [('diagnostic.json',1000),('report.json',1000+seconds)]:
        path=folder/name
        path.write_text('private data')
        examples.os.utime(path,(when,when))
    return folder


@pytest.mark.parametrize('count,seconds,expected',[
    (1,900,False),(2,299,False),(2,300,True),(5,40,False),(6,29,False),
    (6,30,True),(9,2,False),(10,2,True),(10,-20,True),
])
def test_private_cost_advice(tmp_path,capsys,count,seconds,expected):
    dest=tmp_path/'work'/'p19-probes'/('v1-'+'a'*64)
    for index in range(count):
        _record(dest,index,seconds,['','-owner','-readback','-owner-readback'][index%4])
    before=set(dest.parent.rglob('*'))
    assert examples._private_guidance(dest) is None
    output=capsys.readouterr()
    assert output.out==''
    assert set(dest.parent.rglob('*'))==before
    if not expected:
        assert output.err==''
    else:
        assert f' {count} 份' in output.err
        assert f' {max(0,count*seconds)} 秒' in output.err
        assert '没有数量门槛' in output.err and '正式验题照常执行' in output.err
        assert all(v not in output.err for v in ['private data',str(tmp_path),'a'*64])


def test_guidance_isolates_role_version_digest_and_completed_files(tmp_path,capsys):
    dest=tmp_path/'review'/'ws'/'p19-probes'/('v3-'+'a'*64)
    for i in range(5):_record(dest,i,50)
    _record(tmp_path/'work'/'p19-probes'/dest.name,10,900)
    _record(dest.with_name('v4-'+'a'*64),11,900)
    _record(dest.with_name('v3-'+'b'*64),12,900)
    _record(dest,13,900,'-other')
    _record(dest,14,900).joinpath('report.json').unlink()
    for i,name in enumerate(['report.json','diagnostic.json'],15):
        bad=_record(dest,i,900)
        (bad/name).unlink()
        (bad/name).symlink_to(_record(dest,i+30,900,'-unrelated')/name)
    linked=_record(dest,17,900,'-unrelated')
    dest.with_name('example-'+dest.name+'-'+'e'*64).symlink_to(linked,target_is_directory=True)
    other=_record(dest,18,900)/'report.json'
    other.unlink()
    other.mkdir()
    examples._private_guidance(dest)
    assert capsys.readouterr().err==''
    _record(dest,19,50)
    examples._private_guidance(dest)
    assert '6 份私有样例报告，逐份耗时合计约 300 秒' in capsys.readouterr().err


def test_private_advice_cannot_block_result(tmp_path,monkeypatch):
    dest=tmp_path/('v2-'+'a'*64)
    for index in range(2):_record(dest,index,500)
    closed=io.StringIO()
    closed.close()
    monkeypatch.setattr(examples,'sys',types.SimpleNamespace(stderr=closed))
    assert examples._private_guidance(dest) is None
    def unavailable(*args,**kwargs):raise PermissionError
    with monkeypatch.context() as patch:
        patch.setattr(examples.os,'scandir',unavailable)
        assert examples._private_guidance(dest) is None
