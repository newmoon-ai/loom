from pathlib import Path
import json
import os
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.input_waits import inspect, _scriptless


@pytest.fixture
def run(tmp_path):
    line=tmp_path/'local/lines/p19-01-local'
    log=line/'rounds/reviewer-r10.jsonl'
    log.parent.mkdir(parents=True)
    (line/'STATE').write_text('RUNNING i9 auditor')
    (line/'.running').write_text('301 audit-i9')
    log.write_text(json.dumps(dict(type='tool_progress',tool_name='Bash',elapsed_time_seconds=4500))+'\n')
    proc=tmp_path/'test-host'
    proc.mkdir()
    (proc/'uptime').write_text('5000.00 6000.00\n')
    for pid,parent,children,start in [('301','1','302',100),('302','301','314',499),('314','302','',499)]:
        path=proc/pid
        c=path/'task'/pid/'children'
        c.parent.mkdir(parents=True)
        c.write_text(children)
        data=['S',parent]+['0']*17+[str(start*100)]
        (path/'stat').write_text(pid+' (some process) '+' '.join(data))
    (path/'wchan').write_text('unix_stream_data_wait\n')
    (path/'io').write_text('wchar: 0\nsyscw: 0\n')
    (path/'cmdline').write_bytes(b'/bin/python3.12\0-I\0-B\0-\0'+os.fsencode(line)+b'\0other\0')
    (path/'fd').mkdir()
    (path/'fd/0').symlink_to('socket:[1234]')
    return line,log,path,proc


def test_reports_only_metadata_and_does_not_mutate(run):
    line,log,path,proc=run
    before=log.read_bytes()
    assert inspect(line,proc=proc,clock=100)==[dict(task=line.name,role='auditor',trace=log.name,
         tool_sec=4500,pid=314,age_sec=4501,start_ticks=49900,reason='possible_python_stdin_wait')]
    assert log.read_bytes()==before
    (line/'STATE').write_text('RUNNING i9 author')
    assert not inspect(line,proc=proc,clock=100)


@pytest.mark.parametrize('which',['stale','absent','short','unrelated','different-role','tool','closed','end',
   'broken','no-child','pipe','different-owner-line','cpu','no-counters','active','child','compute','moved','uptime'])
def test_ignore_nonmatching_or_lost_evidence(run,which):
    line,log,path,proc=run
    if which=='stale':os.utime(log,(1,1))
    if which=='absent':log.unlink()
    if which=='short':log.write_text(log.read_text().replace('4500','80'))
    if which=='unrelated':(path/'cmdline').write_bytes(b'python\0-I\0-\0elsewhere\0')
    if which=='different-role':(line/'.running').write_text('888')
    if which=='tool':log.write_text(log.read_text().replace('Bash','Agent'))
    if which=='closed':(line/'STATE').write_text('READY i9 auditor')
    if which=='end':log.write_text(log.read_text()+'{"type":"result"}\n')
    if which=='broken':log.write_bytes(b'{"partial":')
    if which=='no-child':(proc/'301/task/301/children').write_text('')
    if which=='pipe':
        (path/'fd/0').unlink()
        (path/'fd/0').symlink_to('pipe:[123]')
    if which=='different-owner-line':(path/'stat').write_text((path/'stat').read_text().replace('S 302','S 861'))
    if which=='cpu':
        old=(path/'stat').read_text().split()
        old[15]='5000'
        (path/'stat').write_text(' '.join(old))
    if which=='no-counters':(path/'io').unlink()
    if which=='active':(path/'io').write_text('wchar: 100\nsyscw: 1\n')
    if which=='child':(path/'task/314/children').write_text('333')
    if which=='compute':(path/'wchan').write_text('do_wait')
    if which=='moved':(path/'stat').write_text((path/'stat').read_text().replace('49900','450000'))
    if which=='uptime':(proc/'uptime').write_text('501 900')
    assert not inspect(line,proc=proc,clock=100)


@pytest.mark.parametrize('prefix',[['python','cli.py','-'],['python','-m','harbor','-'],
    ['python','-c','print(1)','-'],['docker','run','-'],['harbor','-'],['python','-I','-B','author.py']])
def test_no_interference_with_other_commands(run,prefix):
    line,log,path,proc=run
    (path/'cmdline').write_bytes(b'\0'.join([s.encode() for s in prefix]+[os.fsencode(line)]))
    assert not _scriptless(path,line)
    assert not inspect(line,proc=proc,clock=100)


def test_current_rejection_is_a_private_bounded_hint(tmp_path):
    from workspace.input_waits import recent_rejection
    line=tmp_path/'task';g=line/'gates'
    assert recent_rejection(line)==[]
    g.mkdir(parents=True)
    details='TRIAL rejected\nValueError station history check FAIL tool data must stay private\n'
    for n in (1,9,10):(g/f'i{n}-rejected.txt').write_text(details)
    (g/'i3-permit.json').write_text(json.dumps(dict(permit=dict(task='task',round=3,archive_sha256='0'*64))))
    expected=[dict(task='task',stage='i10',step='initial',cause='role-history',repeated=2)]
    assert recent_rejection(line)==expected
    for rec in ({}, {'round':11,'task':'other','archive_sha256':'f'*64}, {'task':'task','round':'11'}):
        (g/'i11-permit.json').write_text(json.dumps(dict(permit=rec)))
        assert recent_rejection(line)==expected
    (g/'i11-permit.json').write_text(json.dumps(dict(permit=dict(task='task',round=11,archive_sha256='a'*64))))
    assert not recent_rejection(line)
    (g/'i11-rejected.txt').write_text('READY rejected\nValueError unsafe or private path /private')
    row=recent_rejection(line)[0]
    assert row['step']=='final' and row['cause']=='package-path' and row['repeated']==1
    (line/'READY').write_text('i12 '+'f'*64)
    assert recent_rejection(line)==[row]
    (g/'accepted.json').write_text(json.dumps(dict(task='task',round=12,archive='f'*64)))
    assert not recent_rejection(line)
    assert (g/'i10-rejected.txt').read_text()==details


@pytest.mark.parametrize('bad',['symlink','oversize','invalid','hardlink','folder'])
def test_rejection_does_not_follow_links_or_echo_text(tmp_path,bad):
    from workspace.input_waits import recent_rejection
    line=tmp_path/'task';g=line/'gates'
    g.mkdir(parents=True)
    miss=g/'i7-rejected.txt'
    target=tmp_path/'sensitive'
    target.write_text('TRIAL rejected\nValueError expected one exact PUBLIC_TRIAL secret')
    if bad=='symlink':miss.symlink_to(target)
    elif bad=='hardlink':os.link(target,miss)
    elif bad=='oversize':miss.write_text('secret'*65536)
    elif bad=='invalid':miss.write_bytes(b'\xff')
    elif bad=='folder':miss.mkdir()
    assert recent_rejection(line)==[dict(task='task',stage='i7',step='unknown',cause='unreadable',repeated=1)]


@pytest.mark.parametrize('bad',[None,'accepted','marker','digest','folder','round','symlink','prior','foreign'])
def test_withdrawn_later_review_preserves_real_rejections(tmp_path,bad):
    from workspace.input_waits import recent_rejection
    line=tmp_path/'lanes'/'task'
    gates=line/'gates'
    gates.mkdir(parents=True)
    rejection='READY rejected\nValueError older failure'
    (gates/'i5-rejected.txt').write_text(rejection)
    archive='1'*64
    fake='2'*64
    folder=tmp_path/'acceptance/withdrawn/task'/(fake if bad=='folder' else archive)
    folder.mkdir(parents=True)
    (folder/'accepted.json').write_text(json.dumps(dict(task='foreign' if bad=='accepted' else 'task',round=6,archive=archive)))
    (folder/'READY').write_text('i6 '+(fake if bad=='marker' else archive))
    rec=dict(task='other' if bad=='foreign' else 'task',archive=fake if bad=='digest' else archive,
             prior=dict(archive=archive,revision=5 if bad=='prior' else 6),next_round=8 if bad=='round' else 7)
    f=folder/'withdrawal.json'
    f.write_text(json.dumps(rec))
    if bad=='symlink':
        f.rename(tmp_path/'record')
        f.symlink_to(tmp_path/'record')
    failed=[dict(task='task',stage='i5',step='final',cause='other',repeated=1)]
    assert recent_rejection(line)==failed
    assert recent_rejection(line,root=tmp_path)==(failed if bad else [])
    if bad is None:
        (gates/'i7-rejected.txt').write_text(rejection)
        assert recent_rejection(line,root=tmp_path)==[dict(failed[0],stage='i7')]
    assert not (line/'READY').exists() and (gates/'i5-rejected.txt').read_text()==rejection


@pytest.mark.parametrize('args', [
    ['grep','invisible-pattern'], ['/bin/grep','-En','invisible-pattern'],
    ['grep','-i','-F','--','invisible-pattern'],
])
def test_grep_query_missing_its_file_is_a_hint_only(run,args):
    line,log,path,proc=run
    (path/'exe').symlink_to('/usr/bin/grep')
    (path/'cmdline').write_bytes(b'\0'.join(s.encode() for s in args)+b'\0')
    before=[p.read_bytes() for p in (log,line/'STATE',path/'cmdline')]
    result=inspect(line,proc=proc,clock=100)
    assert result==[dict(task=line.name, role='auditor', trace=log.name, tool_sec=4500,
        pid=314,age_sec=4501,start_ticks=49900,reason='possible_grep_stdin_wait')]
    assert 'invisible-pattern' not in str(result)
    assert before==[p.read_bytes() for p in (log,line/'STATE',path/'cmdline')]


@pytest.mark.parametrize('args', [
    ['grep','-R','word'], ['grep','-E','word','file'], ['grep','word','-'],
    ['grep','-e','word'], ['grep','-f','file'], ['grep','-E','--'],
    ['grep','--help'], ['grep','-i',''], ['other','word'],
])
def test_skip_ambiguous_searches(run,args):
    line,log,path,proc=run
    (path/'exe').symlink_to('/usr/bin/grep')
    (path/'cmdline').write_bytes(b'\0'.join(s.encode() for s in args)+b'\0')
    assert not inspect(line,proc=proc,clock=100)


@pytest.mark.parametrize('variant',['exe','pipe','output','work','short'])
def test_ignore_unconfirmed_grep_input_wait(run,variant):
    line,log,path,proc=run
    (path/'cmdline').write_bytes(b'grep\0-E\0test\0')
    (path/'exe').symlink_to('/usr/bin/helper' if variant=='exe' else '/usr/bin/grep')
    if variant=='pipe':
        (path/'fd/0').unlink()
        (path/'fd/0').symlink_to('pipe:[123]')
    if variant=='output':(path/'io').write_text('wchar: 2\nsyscw: 1\n')
    if variant=='work':(path/'wchan').write_text('xfs_buf_lock')
    if variant=='short':log.write_text(log.read_text().replace('4500','15'))
    assert not inspect(line,proc=proc,clock=100)
