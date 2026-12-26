from pathlib import Path
import json
import os
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package, private_logs, private_scratch as scratch, private_transfer, receiver, runner


@pytest.fixture
def policy(tmp_path, monkeypatch):
    p = tmp_path/'policy'
    monkeypatch.setattr(scratch, 'POLICY', p)
    p.write_text(json.dumps({'version': scratch.VERSION}))
    p.chmod(0o600)
    return p


@pytest.mark.parametrize('bad', ['name', 'extra', 'long', 'directory', 'mode', 'symlink',
                                 'broken', 'parent', 'hardlink', 'owner'])
def test_private_policy_must_be_owned_and_exact(policy, tmp_path, monkeypatch, bad):
    assert scratch.enabled()
    other = tmp_path/'copy'
    if bad == 'name':
        policy.write_text('{"version":"example-logs-v1"}')
    if bad == 'extra':
        policy.write_text(json.dumps({'version': scratch.VERSION, 'mount': '/tmp'}))
    if bad == 'long':
        policy.write_text(policy.read_text()+' '*256)
    if bad == 'directory':
        policy.unlink()
        policy.mkdir()
    if bad == 'mode':
        policy.chmod(0o644)
    if bad in ('symlink', 'broken'):
        policy.rename(other)
        policy.symlink_to(other)
        if bad == 'broken':
            other.unlink()
    if bad == 'parent':
        other.symlink_to(tmp_path, target_is_directory=True)
        monkeypatch.setattr(scratch, 'POLICY', other/policy.name)
    if bad == 'hardlink':
        os.link(policy, other)
    if bad == 'owner':
        monkeypatch.setattr(os, 'geteuid', lambda: -1)
    with pytest.raises(ValueError):
        scratch.enabled()


def test_selection_bounds(policy, tmp_path, monkeypatch):
    root = tmp_path/'tree'
    root.mkdir()
    item = root/'file'
    item.write_bytes(b'a')
    saved = policy.read_bytes()
    policy.unlink()
    assert not scratch.enabled() and not scratch.eligible(root, 4096)
    policy.write_bytes(saved)
    policy.chmod(0o600)
    assert scratch.eligible(root, 4096) and not scratch.eligible(root, 4095)
    monkeypatch.setattr(scratch, 'MAX_INPUT', 4096)
    (root/'another').write_bytes(b'x')
    assert not scratch.eligible(root, 4096)
    (root/'another').unlink()
    sub = root/'sub'
    sub.mkdir()
    monkeypatch.setattr(scratch, 'MAX_NODES', 2)
    assert scratch.eligible(root, 4096)
    (sub/'empty').touch()
    assert not scratch.eligible(root, 4096)


@pytest.mark.parametrize('bad', ['symlink', 'fifo', 'hardlink', 'root-link'])
def test_unsupported_snapshot(policy, tmp_path, bad):
    root = tmp_path/'src'
    root.mkdir()
    entry = root/'file'
    if bad == 'symlink':
        entry.symlink_to(policy)
    if bad == 'fifo':
        os.mkfifo(entry)
    if bad == 'hardlink':
        p = tmp_path/'outside2'
        p.touch()
        os.link(p, entry)
    if bad == 'root-link':
        (tmp_path/'link').symlink_to(root)
        root = tmp_path/'link'
    with pytest.raises(ValueError):
        scratch.eligible(root, 4096)


@pytest.mark.parametrize('edit', [
    {'signable': True}, {'signable': 0}, {'private_transfer': None},
    {'private_storage': 'custom'}, {'private_storage': None}, {'arm': 'oracle'},
    {'empty_anonymous_volume': True}, {'empty_anonymous_volume': 0}])
def test_observation_cannot_masquerade_as_signed_or_anonymous(edit):
    old = {'empty_anonymous_volume': True}
    assert scratch.valid_example(old)
    assert not scratch.valid_example({'empty_anonymous_volume': False})
    record = dict(arm='submission', empty_anonymous_volume=False, private_storage=scratch.VERSION,
                  private_transfer='exec-v1', signable=False)
    assert scratch.valid_example(record)
    assert not scratch.valid_example(dict(record, **edit))


@pytest.mark.parametrize('mode', ['active', 'no-policy', 'small', 'oracle', 'nop', 'real',
                                  'bad-mount', 'bad-signature', 'bad-digest'])
def test_bound_scope_and_fail_closed(policy, tmp_path, monkeypatch, mode):
    private = mode not in ('oracle', 'nop', 'real')
    arm = mode if mode in ('oracle', 'nop') else 'submission'
    if mode == 'no-policy':
        policy.unlink()
    lim = 2048 if mode == 'small' else 4096
    pkg = tmp_path/'pkg'
    pkg.mkdir()
    (pkg/'tests').mkdir()
    (pkg/'task.toml').write_text(f'[environment]\ncpus=1\nmemory_mb={lim}\n'
                                 '[agent]\ntimeout_sec=60\n[verifier]\ntimeout_sec=100\n')
    source = tmp_path/'source'
    source.mkdir()
    (source/'small').write_bytes(b'x')
    check = tmp_path/'check'
    cid, iid = 'a'*64, 'sha256:'+'1'*64
    digest = runner.native.tree_hash(source)
    answer = dict(dir=source, hash=digest) if arm == 'submission' else None
    if private:
        package.save(tmp_path/'diagnostic.json', dict(kind='private-example', signable=mode=='bad-signature',
                     workspace='0'*64 if mode=='bad-digest' else digest, image=iid))
    calls = []
    def docker(argv, **kwargs):
        calls.append(argv)
        if argv[0] == 'run':
            return cid.encode()
        if argv[-1] == scratch.CHECK and mode == 'bad-mount':
            raise ValueError('bad mount')
        if argv[:2] == ['cp', cid+':/logs/verifier']:
            (check/'verifier').mkdir()
            (check/'verifier/verifier.log').write_bytes(b'log')
        if argv[:2] == ['cp', cid+':/workspace']:
            import tarfile
            assert argv[-1]=='-'
            with tarfile.open(fileobj=kwargs['workspace_snapshot'],mode='w:') as archive:
                archive.add(source,arcname='workspace')
    monkeypatch.setattr(receiver, 'docker', docker)
    monkeypatch.setattr(receiver, 'read_score', lambda *args: 1)
    monkeypatch.setattr(runner, 'checked_cases', lambda *args: {})
    monkeypatch.setattr(private_logs, 'enabled', lambda: False)
    monkeypatch.setattr(private_transfer, 'upload', lambda *args: None)
    monkeypatch.setattr(private_transfer, 'compare', lambda fn,cid,k,h,*a: h)
    if not private:
        monkeypatch.setattr(scratch, 'enabled', lambda: pytest.fail('must not read the policy'))
    def check_once():
        return receiver.check_in_container(pkg,iid,arm,check,answer,private_example=private)
    if mode.startswith('bad-'):
        with pytest.raises(ValueError):
            check_once()
        if mode == 'bad-mount':
            assert sum(c[0]=='run' for c in calls)==1 and calls[-1]==['stop','-t','2',cid]
            assert not any(c[-1]=='/tests/test.sh' for c in calls)
            assert not (check/'observed.json').exists()
        else:
            assert not calls
        return
    rec = check_once()
    run = calls[0]
    assert run[0]=='run' and '--network=none' in run and '--security-opt=no-new-privileges' in run
    assert '--memory='+str(lim)+'m' in run
    assert calls[-1]==['stop','-t','2',cid]
    assert sum(c[-1]=='/tests/test.sh' for c in calls)==1
    if mode == 'active':
        assert '--mount' not in run
        assert run[run.index('--tmpfs')+1]=='/workspace:rw,nosuid,nodev,exec,size=268435456,mode=0755'
        assert calls[1][-1]==scratch.CHECK and 'mountpoint' in calls[2][-1]
        assert rec['private_storage']==scratch.VERSION and rec['empty_anonymous_volume'] is False
        assert rec['signable'] is False and scratch.valid_example(rec)
    else:
        assert '--tmpfs' not in run and 'private_storage' not in rec
        assert rec['empty_anonymous_volume'] is (arm=='submission')
        assert ('type=volume,dst=/workspace,volume-nocopy' in run) == (arm=='submission')
    if arm == 'submission':
        assert rec['workspace']==dict(before=digest,after=digest)
