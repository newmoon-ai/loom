from pathlib import Path
import datetime
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import p19_channels as channels

NOW=1730000000


def row(offset,**fields):
    at=datetime.datetime.fromtimestamp(NOW+offset,datetime.timezone.utc).isoformat()
    return json.dumps(dict(at=at,**fields)).encode()


def tls(n,i,status='connected'):
    return row(n,stage='tls',index=i,result=status)


def test_primary_refusal_followed_by_backup_is_not_request_failure():
    r=channels.summarize([row(-6,request=9),tls(-5,0,'ConnectionRefusedError'),tls(-4,1),
                          row(-3,response=9,http=200)+row(-1,done=9,bytes=100)],NOW,900)
    assert r['observation']=='primary_error_alternate_connected'
    assert r['counts']==dict(complete=1,failed=0,ambiguous=0,unresolved=0)
    assert r['primary']['errors']==1 and r['alternate']['connected']==1


@pytest.mark.parametrize('items,expected',[
    ([], 'no_handshake'),
    ([tls(-901,0),tls(6,1)],'no_handshake'),
    ([tls(-6,0,'err'),tls(-5,1),tls(-4,0)],'primary_connected'),
    ([tls(-12,1)],'alternate_only'),
    ([tls(-5,0,'err'),tls(-6,1)],'primary_error'),
    ([tls(-5,0,'err'),tls(-4,1,'err')],'primary_error'),
    ([tls(-5,0,'err'),tls(-4,1),tls(-3,0,'err')],'primary_error_alternate_connected')])
def test_idle_is_distinct_from_failed(items,expected):
    r=channels.summarize(items,NOW,900)
    assert r['observation']==expected and r['requests']==0


def test_incomplete_bad_and_duplicate():
    rows=[row(-10,response=9,http=200),row(-7,done=9,bytes=3),row(-9,request=2),row(-8,request=2),
          row(-8,request=3),row(-6,response=3,http=500),row(-4,failed=3),
          row(-6,request=4),row(-4,response=4,http=200),row(-3,done=4,bytes=0),
          row(-5,request=5),row(-6,request=6),row(-5,done=6,bytes=10)]
    r=channels.summarize(rows,NOW,900)
    assert r['unpaired_events']==2 and r['requests']==5
    assert r['counts']==dict(complete=0,failed=2,ambiguous=2,unresolved=1)


def test_missing_paths_clipped_start_incomplete_tail_and_invalid_data(tmp_path,monkeypatch):
    s=tmp_path/'never-echo-name'
    end=tls(-3,0,'never-echo-message')+b'\n'+row(-2,request=8,metadata='never-echo-field')+b'\nnot-closed'
    payload=b'ignore-me'*10+b'\n'+end
    s.write_bytes(payload)
    monkeypatch.setattr(channels,'LIMIT',len(end)+2)
    bad=tmp_path/'aliased'
    bad.symlink_to(s)
    r=channels.report([s,bad,tmp_path,tmp_path/'missing'],NOW,900)
    ok=r['logs'][0]
    assert ok['clipped'] and ok['partial'] and ok['invalid']==0
    assert ok['requests']==1 and ok['primary']['errors']==1
    assert not any(v['read'] for v in r['logs'][1:])
    assert 'never-echo' not in json.dumps(r)


def test_untrusted_shapes_are_not_statuses():
    rows=[tls(-1,True),b'x',row(-8,request='foo'),b'{"at":"bad"}',b'\xff',b'{}',b'x'*33000,
          row(-5,done=2,request=2),row(-7,request=23),row(-6,failed=23)]
    r=channels.summarize(rows,NOW,900)
    assert r['invalid']==8 and r['requests']==1 and r['counts']['failed']==1


def test_fallback_does_not_hide_primary_failure(tmp_path):
    p=tmp_path/'never-echo-private-name'
    q=tmp_path/'quiet'
    data=[tls(-50,0)]+[tls(-10+i,0,'never-echo-detail') for i in range(5)]
    data.extend([tls(-5,1),row(-4,request=91),row(-3,response=91,http=200),
                 row(-2,done=91,bytes=100),row(-1,request=92)])
    p.write_bytes(b'\n'.join(data)+b'\n')
    q.write_bytes(b'')
    report=channels.report([p,q,p.parent/'not-found'],NOW,120)
    item,quiet,_=report['logs']
    assert item['route_warning']=='primary_unavailable'
    assert item['primary']['errors_since_success']==5
    assert item['alternate_after_errors'] is True
    assert item['primary']['error_fraction']==.8333
    assert quiet['route_warning'] is None and not quiet['alternate_after_errors']
    r=report['summary']
    assert r['complete']==1 and r['failed']==0 and r['unresolved']==1
    assert r['complete_per_minute']==.5 and r['settled_success_fraction']==1
    assert r['affected']==r['alternate_after_errors']==[0] and r['unreadable']==1
    assert 'never-echo' not in json.dumps(report)


def test_primary_has_recovered_but_observed_failure_rate_is_high():
    logs=[tls(-30+i,0,'down') for i in range(5)]
    logs.extend([tls(-23,1)]+[tls(-20+i,0) for i in range(12)])
    item=channels.summarize(logs[::-1],NOW,120)
    assert item['route_warning']=='primary_errors'
    assert item['primary']['errors_since_success']==0
    assert not item['alternate_after_errors']
    assert item['observation']=='primary_connected'


@pytest.mark.parametrize('count,warning',[(0,None),(1,None),(2,'primary_errors')])
def test_rate_and_simultaneous_events(count,warning):
    rows=[tls(-10,0,'down') for _ in range(count)]+[tls(-10,0) for _ in range(10-count)]
    item=channels.summarize(rows,NOW,60)
    assert item['primary']['errors_since_success']==0
    assert item['route_warning']==warning


def test_latency_summaries_exclude_invalid_and_failed_calls():
    events=[row(-1,stage='tls',index=0,result='connected',ms=m) for m in
            [5,105,200,11,True,False,-1,100000000,None,'untrusted',7.0]]
    events+=[row(-1,stage='tls',index=0,result='error',ms=10),
             row(-1,stage='tls',index=1,result='connected',ms=16811)]
    r=channels.summarize(events,NOW,60)
    assert r['primary']['timed']==4 and r['primary']['p50_ms']==11
    assert r['primary']['p95_ms']==200 and r['alternate']['p50_ms']==16811
    assert 'untrusted' not in json.dumps(r)


def test_missing_and_failed_chains_cannot_inflate_success(tmp_path):
    p=tmp_path/'events'
    p.write_bytes(b'\n'.join([row(-90,request=1),row(-5,done=1,bytes=1),
        row(-40,request=2),row(-30,response=2,http=503),row(-29,done=2,bytes=1),
        row(-10,request=3),row(-9,request=3),row(-8,done=3,bytes=400)])+b'\n')
    r=channels.report([p],NOW,60)['summary']
    assert r['unpaired']==1 and r['ambiguous']==1
    assert r['complete']==0 and r['failed']==1 and r['settled_success_fraction']==0
    assert channels.report([],NOW,60)['summary']['settled_success_fraction'] is None
