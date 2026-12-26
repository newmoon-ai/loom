from pathlib import Path
import io
import hashlib
import json
import sys
import tarfile
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_receive as receiver


def fixture(path, tags=None, count=1):
    raw=json.dumps({'rootfs':{'diff_ids':['layer']}}).encode()
    manifest=json.dumps([{'Config':'data.json','RepoTags':tags,'Layers':['one']*count}]).encode()
    with tarfile.open(path,'w:') as archive:
        for name,data in [('data.json',raw),('manifest.json',manifest)]:
            ent=tarfile.TarInfo(name)
            ent.size=len(data)
            archive.addfile(ent,io.BytesIO(data))
    return 'sha256:'+hashlib.sha256(raw).hexdigest()


def test_only_untagged_saved_image_with_exact_config(tmp_path):
    p=tmp_path/'data.tar'
    ref=fixture(p)
    assert receiver.saved_image(p,ref)==['layer']
    with pytest.raises(ValueError,match='different saved'):
        receiver.saved_image(p,'sha256:'+'1'*64)
    fixture(p,tags=['example:do-not-load'])
    with pytest.raises(ValueError,match='tags'):
        receiver.saved_image(p,ref)
    fixture(p,count=0)
    with pytest.raises(ValueError,match='incomplete'):
        receiver.saved_image(p,ref)


def test_failed_load_discards_temporary_tar(tmp_path,monkeypatch):
    sample=tmp_path/'unused.tar'
    ref=fixture(sample)
    sample.unlink()
    calls=[]
    def command(cmd,**kwargs):
        calls.append(cmd[2])
        if cmd[2]=='save':
            fixture(Path(cmd[4]))
        else:
            assert cmd[2]=='load'
            raise RuntimeError('load failed')
    monkeypatch.setattr(receiver.sp,'run',command)
    with pytest.raises(RuntimeError,match='load failed'):
        receiver.load_roundtrip(ref,tmp_path,['layer'])
    assert calls==['save','load'] and not list(tmp_path.rglob('*.tar'))
