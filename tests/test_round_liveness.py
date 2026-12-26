"""Read-only dispatch diagnostics must distinguish history from live work."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT/'core/tools'
IDENT = runpy.run_path(str(TOOLS/'round_liveness.py'))


def makeproc(tmp_path, state="R", tgid=121, start=383, group=121, session=121):
    fake=tmp_path/'proc'
    p=fake/'121'
    p.mkdir(parents=True, exist_ok=True)
    (p/'status').write_text(f"Pid:\t121\nTgid:\t{tgid}\n")
    (p/'stat').write_text("121 (a tricky) name) " + " ".join(
        [state, '1', str(group), str(session)] + ['0']*15 + [str(start),'0']))
    return fake


def test_marker_identity_and_legacy(tmp_path):
    proc=makeproc(tmp_path)
    name=tmp_path/'.running'
    IDENT['mark'](tmp_path,121,'author-i3','2026-01-02 12:13:14',proc)
    assert name.read_text()=="121 author-i3 2026-01-02 12:13:14\n"
    assert IDENT['active_pid'](tmp_path,proc)=='121'
    assert json.loads((tmp_path/'.running.identity').read_text())['start_ticks']==383
    makeproc(tmp_path,start=384)
    assert not IDENT['active_pid'](tmp_path,proc)
    (tmp_path/'.running.identity').unlink()
    assert IDENT['active_pid'](tmp_path,proc)=='121'
    (proc/'uptime').write_text("12.0 0\n")
    os.utime(name,(time.time()-30,)*2)
    assert not IDENT['active_pid'](tmp_path,proc)
    assert name.exists()


@pytest.mark.parametrize('bad',[dict(state='Z'),dict(state='X'),dict(tgid=42),dict(group=33),dict(session=5)])
def test_recycled_pid_is_not_activity(tmp_path,bad):
    proc=makeproc(tmp_path)
    IDENT['mark'](tmp_path,121,'review','start',proc)
    makeproc(tmp_path,**bad)
    assert not IDENT['active_pid'](tmp_path,proc)
    (proc/'121/stat').write_text('121 (x) R')
    assert not IDENT['active_pid'](tmp_path,proc)


def test_real_session(tmp_path):
    p=subprocess.Popen([sys.executable,'-c','import sys;sys.stdin.read()'],
                       stdin=subprocess.PIPE,start_new_session=True)
    try:
        IDENT['mark'](tmp_path,p.pid,'test','only')
        assert IDENT['active_pid'](tmp_path)==str(p.pid)
    finally:
        p.communicate(timeout=10)
    assert not IDENT['active_pid'](tmp_path)
    assert (tmp_path/'.running').is_file()


def test_hold_cadence(tmp_path,monkeypatch):
    monkeypatch.setenv('P',str(tmp_path))
    code=runpy.run_path(str(TOOLS/'loomd.py'))
    f=code['dispatch_status']
    got=[]
    monkeypatch.setitem(f.__globals__,'event',got.append)
    state={}
    for now,reason in [(0,''),(1,'manual'),(60,'manual'),(3601,'manual'),
                       (3700,'model'),(3999,'model'),(4000,'model'),(4005,'')]:
        f(state,reason=='manual',bool(reason),4,clock=lambda:now)
    assert len(got)==6
    assert 'HOLD reason=manual elapsed_s=3600 pending=4' in got[1]
    assert 'END_HOLD reason=manual' in got[2]
    assert 'HOLD reason=model elapsed_s=300 pending=4' in got[4]
    assert 'END_HOLD reason=model elapsed_s=305' in got[5]


def test_health_distinguishes_pause_and_pair(tmp_path,monkeypatch,capsys):
    lane=tmp_path/'03'
    line=lane/'lines/task-q02'
    line.mkdir(parents=True)
    (line/'STATE').write_text('IDONE i2 audited=READY rc=0\n')
    (line/'READY').write_text('i2 example\n')
    (line/'PAIR-PAUSE').write_text(json.dumps(dict(task=line.name,peer='task',issue=42,pair='c'*64)))
    (lane/'PAUSE').write_text('private reason not for reporting')
    (lane/'EVENTS.log').write_text('2026-01-01 10:00:00 MODEL DOWN secret\n'
                                   '2026-01-01 10:01:00 MODEL DOWN secret\n'
                                   '2026-01-01 10:02:00 MODEL UP secret\n'
                                   '2026-01-01 10:04:00 MODEL DOWN secret\n')
    start=time.mktime(time.strptime('2026-01-01 10:00:00','%Y-%m-%d %H:%M:%S'))
    os.utime(lane/'PAUSE',(start+300,)*2)
    monkeypatch.setenv('LOOM_CAMPAIGNS',str(tmp_path))
    monkeypatch.setenv('LOOM_DOCKER_DATA',str(tmp_path))
    monkeypatch.delenv('LOOM_MODEL_URL',raising=False)
    code=runpy.run_path(str(ROOT/'tools/campaign_health.py'))
    out=capsys.readouterr().out
    assert 'PAUSED' in out and 'PAIR-PAUSE' in out and '#42' in out
    assert 'secret' not in out and 'private reason' not in out
    assert '180s' in out
    assert code['lane_dispatch'](lane,start+760)['down_s'] is None
    (lane/'PAUSE').unlink()
    assert code['lane_dispatch'](lane,start+760)['down_s']==520
    (line/'DELIVERED').touch()
    assert not code['pair_hold'](str(line))


def test_pair_hold_projection(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/'tools'))
    import p19_emit, p19_withdraw
    line=tmp_path/'local/lanes/01/lines/task-q02'
    line.mkdir(parents=True)
    plan=dict(task=line.name,archive='f'*64,peer='task',peer_archive='a'*64,issue=72,pair='b'*64)
    dest=tmp_path/'acceptance/pair-history'/line.name/plan['pair']
    dest.mkdir(parents=True)
    p19_emit.save(dest/'pause.json',dict(plan,at='date'))
    p19_withdraw.mark_pair_hold(line,dest,plan)
    flag=line/'PAIR-PAUSE'
    assert flag.is_file() and flag.stat().st_nlink==1
    assert p19_emit.read(flag)['history_sha256']==p19_emit.sha(dest/'pause.json')
    p19_emit.retire_pair_hold(line,'c'*64)
    assert flag.exists()
    p19_emit.retire_pair_hold(line,plan['archive'])
    assert not flag.exists() and (dest/'pause.json').is_file()
    flag.symlink_to(dest/'pause.json')
    p19_emit.retire_pair_hold(line,plan['archive'])
    assert flag.is_symlink() and (dest/'pause.json').is_file()
