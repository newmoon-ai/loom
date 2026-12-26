from pathlib import Path
from io import BytesIO
import sys
import tarfile
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import notices
from workspace.package import read,save,sha


@pytest.mark.parametrize('name',[
    'LICENSE-MIT','vendor/license-apache-2.0','LICENSE-UNICODE','example/LICENCE.txt',
    'work/docs/LICENSES/flake8-MIT.txt','src/COPYING.LIB','THIRD_PARTY_NOTICES.md',
    'work/NOTICE','solution/License.md','test/patents','docs/NOTICES/part-2.txt',
    'vendor/log/COPYRIGHT','AUTHORS.md'
])
def test_upstream_notice(name):
    assert notices.classify(name)=='notice'


@pytest.mark.parametrize('name',['vendor.tar.gz','files/a.crate','pkgs/foo.whl','p/T.tgz','x.zip'])
def test_nested_dependency_is_compared_as_an_archive(name):
    assert notices.classify(name)=='bundle'


def tar(p,extra=None):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(p,'w') as stream:
        for name,value in [('pkg/LICENSE.md',b'own'),('pkg/work/LICENSE-MIT',b'upstream'),
                           ('pkg/assets/math.py',b'# SPDX-License-Identifier: MIT\n'),
                           ('pkg/environment/vendor.tar.gz',b'opaque')] + (extra or []):
            member=tarfile.TarInfo(name)
            member.size=len(value)
            stream.addfile(member,BytesIO(value))
    return p


def test_streaming_and_identity(tmp_path):
    p=tar(tmp_path/'task.tar')
    result=notices.inventory(p,sha(p))
    assert result['header'] and set(result['notices'])=={'work/LICENSE-MIT'}
    assert set(result['spdx'])=={'assets/math.py'}
    assert set(result['bundles'])=={'environment/vendor.tar.gz'}
    assert list(tmp_path.iterdir())==[p]
    with pytest.raises(ValueError):
        notices.inventory(p,'1'*64)


@pytest.mark.parametrize('name',['pkg/LICENSE.md','pkg//notice','pkg/../NOTICE','other/t.txt'])
def test_invalid_or_duplicate_members(tmp_path,name):
    p=tar(tmp_path/'task.tar',[(name,b'bytes')])
    with pytest.raises(ValueError):
        notices.inventory(p,sha(p))


def test_changed_and_relocated_notices_still_need_review():
    before=dict(notices={'a':'A','b':'B'},bundles={'vendor':'X'},spdx={})
    after=dict(notices={'z':'A','b':'C'},bundles={},spdx={'code':['Q']})
    diff=notices.changes(before,after)
    assert diff['notices']==dict(previous=2,current=2,removed=['a'],added=['z'],changed=['b'],
                                 relocated=[dict(previous='a',candidates=['z'])])
    assert diff['spdx']['added']==['code']
    assert diff['bundles']['removed']==['vendor']


def made(root):
    line=root/'local'/'line'
    (line/'in').mkdir(parents=True)
    save(line/'intake.json',dict(repo='a__b',commit='original'))
    central=root/'acceptance/dataset'/'line.json'
    central.parent.mkdir(parents=True)
    for version in ('v1','v2'):
        d=line/'p19-source'/version
        p=tar(d/'payload/task.tar',[] if version=='v1' else [('pkg/docs/add.md',b'note')])
        receipt=d/'build/build.json';receipt.parent.mkdir()
        save(receipt,dict(inventory_sha256='inventory'))
        save(d/'sealed.json',dict(archive=sha(p),task=line.name,receipt=sha(receipt)))
        if version=='v1':
            old=notices.inventory(p,sha(p))
    policy=dict(task=line.name,reference_version='v1',prior_archive=old['archive'],source_reviewed=True,
                reference_inventory='inventory',intake=sha(line/'intake.json'),source_commit='original',
                use='training',reviewed_licenses=old['header'],preserve={})
    save(central,policy)
    save(line/'in/dataset-review.json',policy)
    return dict(task=line.name,repo='a__b',path='local/line',version='v2',archive=sha(p),accepted=True),central


def test_does_not_conflate_review_with_permission(tmp_path):
    item,central=made(tmp_path)
    r,=notices.build(tmp_path,[dict(item,accepted=False),item])
    assert not r['needs_comparison'] and r['review_is_not_permission'] is True
    assert r['prior_record_files']==0 and r['changes']['notices']['current']==1
    central.write_text(central.read_text()+' ')
    with pytest.raises(ValueError):
        notices.compare(tmp_path,item)


def test_commit_and_seal_bound(tmp_path):
    item,_=made(tmp_path)
    with pytest.raises(ValueError):
        notices.compare(tmp_path,dict(item,archive='f'*64))
    with pytest.raises(ValueError):
        notices.compare(tmp_path,dict(item,repo='changed'))
    (tmp_path/item['path']/'p19-source/v1/build/build.json').write_text('{}')
    with pytest.raises(ValueError):
        notices.compare(tmp_path,item)


def test_supplement_verified_on_streamed_archive(tmp_path):
    item,central=made(tmp_path)
    note=tmp_path/item['path']/'in'/'source-addendum.md'
    meta=tmp_path/'acceptance/dataset-addenda'/'line.json'
    meta.parent.mkdir()
    def register(text):
        note.write_text(text)
        save(meta,dict(task='line',notice_sha256=sha(note),review_sha256=sha(central),reviewer='test'))
    register('own\n')
    report=notices.compare(tmp_path,item)
    assert report['addendum_sha256']==sha(note)
    meta.unlink()
    register('other terms\n')
    with pytest.raises(ValueError,match='intact'):
        notices.compare(tmp_path,item)
