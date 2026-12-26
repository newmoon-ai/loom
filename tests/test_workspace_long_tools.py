"""Long-running tool diagnostics, independent of production judgments."""
import json
from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace.input_waits import long_tools,recent_tools


def trace_rows():
    return [
        dict(session_id='s',type='assistant',message={'content':[
            {'type':'tool_use','name':'Bash','id':'cmd','input':{'command':'private'}}]}),
        dict(session_id='s',type='tool_progress',tool_name='Bash',tool_use_id='p1',
             parent_tool_use_id='cmd',elapsed_time_seconds=330),
        dict(session_id='s',type='tool_progress',tool_name='Bash',tool_use_id='p2',
             parent_tool_use_id='cmd',elapsed_time_seconds=7170),
        dict(session_id='s',type='user',message={'content':[{'type':'tool_result',
             'tool_use_id':'cmd','is_error':True,'content':'private\nCommand timed out after 2h 0m 0s'}]})]


def report(tmp_path,events,status='RUNNING i1 auditor'):
    f=tmp_path/'rounds/reviewer-r3.jsonl'
    f.parent.mkdir(exist_ok=True)
    (tmp_path/'STATE').write_text(status)
    data=''.join(json.dumps(z)+'\n' for z in events)
    f.write_text(data)
    r=recent_tools(tmp_path)
    assert 'private' not in str(r) and f.read_text()==data
    return r


def test_correlated_timeout_and_active_heartbeat(tmp_path):
    rows=trace_rows()
    assert report(tmp_path,rows)==[dict(task=tmp_path.name,trace='reviewer-r3.jsonl',
          seconds=7170,state='timeout_reported')]
    assert report(tmp_path,rows[:-1])==[dict(task=tmp_path.name,trace='reviewer-r3.jsonl',
          seconds=7170,state='in_progress')]
    assert not report(tmp_path,rows[:-1],status='RUNNING i2 author')
    assert not report(tmp_path,rows[:-1],status='DONE')
    f=tmp_path/'rounds/reviewer-r3.jsonl'
    assert not long_tools(f,active=True,now=f.stat().st_mtime+125)


@pytest.mark.parametrize('which',['normal','interleaved','another','orphan','short','unknown',
    'truncated','malformed','nan','empty','tool','expired','hidden','other-call'])
def test_unconfirmed_timing_is_inconclusive(tmp_path,which):
    rows=trace_rows()
    if which=='normal':rows[-1]['message']['content'][0]['is_error']=False
    if which=='interleaved':rows[-1]['session_id']='another'
    if which=='another':rows[-1]['message']['content'][0]['tool_use_id']='other'
    if which=='orphan':rows=rows[1:]
    if which=='short':
        for r in rows[1:3]:r['elapsed_time_seconds']=298
    if which=='unknown':rows[-1]['message']['content'][0]['content']='program failed'
    if which=='truncated':rows.insert(-1,dict(description='x'*4300000))
    if which=='malformed':rows=[[],None,True,{},dict(type='assistant',message=2),dict(session_id='s',type='user',message={'content':[1]})]
    if which=='nan':
        for r in rows[1:3]:r['elapsed_time_seconds']=float('nan')
    if which=='empty':rows=[]
    if which=='tool':rows[0]['message']['content'][0]['name']='Read'
    if which=='expired':rows=rows[:-1]+[dict(type='system')]
    if which=='hidden':rows[-1]['message']['content'][0]['content']='note: Command timed out after 2h'
    if which=='other-call':
        for r in rows[1:3]:r['parent_tool_use_id']='other'
    assert report(tmp_path,rows)==[]


def test_malformed_tail_and_link_are_ignored(tmp_path):
    p=tmp_path/'author-r1.jsonl'
    p.write_text(''.join(json.dumps(v)+'\n' for v in trace_rows()[:-1])+'{broken')
    assert not long_tools(p,active=True)
    p.write_text(''.join(json.dumps(v)+'\n' for v in trace_rows()))
    q=tmp_path/'author-r2.jsonl'
    q.symlink_to(p)
    assert not long_tools(q,active=True)
    assert not long_tools(tmp_path/'author-r3.jsonl')


def test_late_timeout_kept_even_after_diagnostics(tmp_path):
    rows=trace_rows()
    rows.append(dict(type='system',note='x'*2600000))
    assert report(tmp_path,rows)[0]['state']=='timeout_reported'
