from pathlib import Path
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package, fixtures, runner, consumer


LAYER='ab'*32
STATION='/'+'srv/qa/'+'forge'+'-infra/docker/overlay2/'+LAYER+'/diff'


@pytest.mark.parametrize('content', [
    'upperdir='+STATION,
    'cat '+STATION+'/etc/release',
    'overlay on / type overlay (rw,lowerdir=/var/lib/docker/overlay2/l/ABCDEFG,upperdir=/local/a)',
    'data /var/lib/docker/overlay2/'+LAYER+'/merged',
    '/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs/snapshots/18/fs',
    'lowerdir=/mnt/runtime/overlay2/l/ABCDEFGHIJKLMNOP',
    'unix:///run/'+'forge'+'-demo/example',
])
@pytest.mark.parametrize('encode',[lambda x:x.encode(), lambda x:json.dumps(x).replace('/','\\/').encode(),
                                   lambda x:json.dumps({'content':x.replace('/',r'\u002f')}).encode()])
def test_confidential_trace_is_rejected_without_logging(tmp_path,content,encode):
    path=tmp_path/'session.jsonl'
    payload=encode(content)
    path.write_bytes(payload)
    with pytest.raises(ValueError,match='private host') as e:
        package.check_trace(path)
    assert LAYER not in str(e.value) and str(tmp_path) not in str(e.value)
    assert path.read_bytes()==payload
    assert package.private_material(payload)
    with pytest.raises(ValueError,match='private data'):
        fixtures.Inspection().visit(payload)


@pytest.mark.parametrize('text', [
    'Copy the source to /workspace and run it offline.',
    'A tutorial about /var/lib/docker/overlay2/ and lowerdir=base',
    'Debug report from /srv/log/overlay2/short/sample',
    'Snapshot /var/lib/containerd/ README',
    'upperdir=./files,lowerdir=./base',
    'Output is stored in /workspace/reports/'+LAYER+'/diff',
    'Use a data directory like /mnt/projects or /tmp.',
    'https://example.org/manual/overlay2/installation'
])
def test_unrelated_examples_remain_valid(tmp_path,text):
    path=tmp_path/'session.jsonl'
    path.write_text(text)
    package.check_trace(path)
    assert not package.private_material(text.encode())


def test_before_collect_and_read(tmp_path,monkeypatch):
    import p19_emit
    stage=tmp_path/'rollout/run-001'
    stage.mkdir(parents=True)
    (tmp_path/'agent').mkdir()
    (tmp_path/'agent/claude-code.txt').write_text('input')
    (tmp_path/'solve').mkdir()
    (tmp_path/'solve/runtime.json').write_text('{}')
    def export(*args,**kwargs):
        (stage/'session.jsonl').write_text(STATION)
        return {}
    monkeypatch.setattr(runner.native,'export_stream',export)
    monkeypatch.setattr(runner.native,'pack_submission',lambda *a:pytest.fail('must stop before packaging'))
    with pytest.raises(ValueError,match='private host'):
        runner.collect_answer(tmp_path,stage,tmp_path,{})
    monkeypatch.setattr(p19_emit,'file_set',lambda *a:{})
    monkeypatch.setattr(consumer,'inspect',lambda *a:pytest.fail('must stop before processing'))
    with pytest.raises(ValueError,match='private host'):
        consumer.audit(tmp_path)
    assert not (stage/'submission.tar.gz').exists()
