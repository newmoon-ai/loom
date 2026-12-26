"""Synthetic local tokens only. No real model connection or credentials."""
from pathlib import Path
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import package,fixtures,runner,consumer


SAMPLE='c0de'*12


@pytest.mark.parametrize('name',['LOOM_MODEL_KEY','LOOM_SOLVE_KEY','ANTHROPIC_API_KEY',
                                 'ANTHROPIC_AUTH_TOKEN','api_key','X-Api-Key','aPi_KeY'])
@pytest.mark.parametrize('style',[0,1,2,3,4])
def test_local_fields(name,style,tmp_path):
    payload=[
        'other=abc\n'+name+'='+SAMPLE+'\n',
        json.dumps({name:SAMPLE}),
        json.dumps({'tool_result':json.dumps({name:SAMPLE})}),
        json.dumps({'tool_result':'env\n'+name+'='+SAMPLE+'\n'}),
        name+'\\u003d'+SAMPLE.replace('c',r'\u0063'),
    ][style].encode()
    assert package.private_material(payload)
    f=tmp_path/'session.jsonl'
    f.write_bytes(payload)
    with pytest.raises(ValueError,match='private relay') as err:
        package.check_trace(f)
    assert SAMPLE not in str(err.value)
    assert f.read_bytes()==payload
    with pytest.raises(ValueError,match='private data'):
        fixtures.Inspection().visit(payload)


@pytest.mark.parametrize('text',['Authorization: Bearer '+SAMPLE,'KEY=unused\0Xe\x00X-api-key:'+SAMPLE,
                                 'ANTHROPIC_API_KEY\\n=\\t'+SAMPLE,
                                 'ANTHROPIC_API_KEY = "'+SAMPLE+'"'])
def test_local_headers(text):
    assert package.relay_material(text.encode())


@pytest.mark.parametrize('text',['sha256='+SAMPLE,'workspace/'+SAMPLE,'x-api-key=REDACTED',
                                 'Secret_length='+SAMPLE,'hash='+SAMPLE+'e'*16,
                                 'ANTHROPIC_API_KEY=[REDACTED:LOCAL_RELAY]',
                                 'ANTHROPIC_API_KEY=placeholder', 'API_KEY='+SAMPLE+'e'*16])
def test_ordinary_trace_is_unchanged(text,tmp_path):
    f=tmp_path/'trace'
    f.write_text(text)
    package.check_trace(f)
    assert not package.relay_material(f.read_bytes())
    assert f.read_text()==text


def test_reject_before_submission_or_other_processing(tmp_path,monkeypatch):
    stage=tmp_path/'collect'
    stage.mkdir()
    monkeypatch.setattr(runner,'sha',lambda path:'0'*64)
    def synthetic_export(prompt,raw,path,meta):
        path.write_text('ANTHROPIC_API_KEY='+SAMPLE)
        return {}
    monkeypatch.setattr(runner.native,'export_stream',synthetic_export)
    monkeypatch.setattr(runner.native,'pack_submission',lambda *a:pytest.fail('must stop before packaging'))
    with pytest.raises(ValueError,match='private relay'):
        runner.collect_answer(tmp_path,stage,tmp_path,{})
    assert not (stage/'submission.tar.gz').exists()


def test_reject_before_external_archive_inspection(tmp_path,monkeypatch):
    import p19_emit
    f=tmp_path/'rollout/run-001/session.jsonl'
    f.parent.mkdir(parents=True)
    f.write_text('ANTHROPIC_API_KEY='+SAMPLE)
    monkeypatch.setattr(p19_emit,'file_set',lambda *a:{})
    monkeypatch.setattr(consumer,'inspect',lambda *a:pytest.fail('must stop before processing'))
    with pytest.raises(ValueError,match='private relay'):
        consumer.audit(tmp_path)


@pytest.mark.parametrize('msg',[
    'dial tcp: lookup example.invalid on 172.18.0.5:53: no route to host',
    'dial udp 172.16.1.1:53: network is unreachable',
    'read udp 192.0.2.1:49152->192.168.3.41:53: i/o timeout',
    'write udp 172.31.255.254:53: network is unreachable',
])
def test_private_resolver_in_raw_result_is_never_exportable(tmp_path,msg):
    f=tmp_path/'session.jsonl'
    raw=json.dumps({'tool_result':json.dumps({'body':msg})}).encode()
    f.write_bytes(raw)
    with pytest.raises(ValueError,match='private resolver') as exc:
        package.check_trace(f)
    assert '53:' not in str(exc.value)
    assert f.read_bytes()==raw


@pytest.mark.parametrize('msg',[
    'lookup example.invalid on 127.0.0.1:53: connection refused',
    'dial udp 192.0.2.1:53: network is unreachable',
    'dial udp 172.32.0.1:53: i/o timeout',
    'read udp 172.15.0.1:53: reader',
    'dial udp 192.168.0.1:5353: timeout',
    'lookup example.invalid on 192.168.1.271:53: invalid',
    'unrelated log: testing with 172.18.0.1:53 and port 443',
    'X-Forwarded-For: 192.168.1.1, 172.18.0.3',
])
def test_trace_resolver_checks_are_scoped(tmp_path,msg):
    f=tmp_path/'session.jsonl'
    f.write_text(json.dumps({'message':msg}))
    package.check_trace(f)


@pytest.mark.parametrize('first,match',[(9,False),(10,True),(11,False)])
def test_resolver_first_octet_boundary(first,match):
    addr=bytes([first,0,1,1])
    message='dial udp '+'.'.join(map(str,addr))+':53: i/o timeout'
    assert package.resolver_material(message.encode())==match
