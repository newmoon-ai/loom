from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import harbor_once as native
from workspace import runner,package

TOKEN=b'abcdef12'*4
SOCK=b'/tmp/cc-socks/70.sock'
NAME=b'CLAUDE_CODE_MESSAGING_TOKEN'
PATH=b'CLAUDE_CODE_MESSAGING_SOCKET'
MASK=b'[REDACTED]'


def capture(tmp_path, record, *, escaped=False):
    meta=dict(agent=native.AGENT,model='test',trial='trial',task_name='pkg',
              archive_sha256='abc',task_checksum='def',started_at='test')
    prompt=tmp_path/'stdin.txt'
    prompt.write_text('Inspect the code.')
    raw=tmp_path/'cli.txt'
    text=record.decode()
    mirror={'type':'tool_result','tool_use_id':'i','content':text}
    events=[dict(type='system',subtype='init',messaging_socket_path=SOCK.decode()),
            dict(type='assistant',message=dict(content=[
                 dict(type='tool_use',name='Bash',input={'example':TOKEN.decode()},id='i')])),
            dict(type='user',message=dict(content=[mirror]),tool_use_result={'stdout':text}),
            dict(type='result',subtype='success',is_error=False,result=SOCK.decode())]
    data=b''.join(map(native.line,events))
    if escaped:
        data=data.replace(NAME,rb'\u0043'+NAME[1:]).replace(TOKEN,rb'\u0061'+TOKEN[1:]).replace(b'/',rb'\/')
    raw.write_bytes(data)
    return prompt,raw,meta


@pytest.mark.parametrize('encoded',[False,True])
@pytest.mark.parametrize('field',[NAME+b'='+TOKEN,b'"'+NAME+b'":"'+TOKEN+b'"',
                                  NAME+b'="'+TOKEN+b'"',b'export '+NAME+b"='"+TOKEN+b"'"])
def test_trace_redacts_all_mirrors_and_bare_echoes(tmp_path,encoded,field):
    prompt,raw,meta=capture(tmp_path,field+b'\n'+PATH+b'='+SOCK,escaped=encoded)
    before=native.sha(raw)
    old=tmp_path/'old'
    dest=tmp_path/'new'
    native.save(tmp_path/'runtime.json',{})
    original=native.export_stream(prompt,raw,old,meta,**runner._projection(tmp_path))
    with pytest.raises(ValueError,match='local CLI credential'):
        package.check_trace(old)
    (tmp_path/'runtime.json').unlink()
    native.save(tmp_path/'runtime.json',dict(cli_projection=native.IPC_PROJECTION))
    new=native.export_stream(prompt,raw,dest,meta,**runner._projection(tmp_path))
    assert new==original and new['tool_calls']==1 and new['output_records']==4
    package.check_trace(dest)
    for a,b in zip(old.read_bytes().splitlines(),dest.read_bytes().splitlines(),strict=True):
        assert native.line(native.loads(a)).replace(TOKEN,MASK).replace(SOCK,MASK)==native.line(native.loads(b))
    assert dest.read_bytes().count(MASK)==7
    assert native.sha(raw)==before


@pytest.mark.parametrize('extra',[b'0',b'-x',b'_',b'+',b'Z',b'.suffix',b'/'])
def test_unknown_format_never_treated_as_known_token(tmp_path,extra):
    prompt,raw,meta=capture(tmp_path,NAME+b'='+TOKEN+extra)
    with pytest.raises(ValueError,match='local CLI credential'):
        native.export_stream(prompt,raw,tmp_path/'trace',meta)


def test_second_secret_same_record_is_still_checked(tmp_path):
    prompt,raw,meta=capture(tmp_path,NAME+b'='+TOKEN+b' Bearer '+TOKEN)
    with pytest.raises(ValueError,match='possible secret'):
        native.export_stream(prompt,raw,tmp_path/'trace',meta)


def test_input_cannot_be_rewritten(tmp_path):
    prompt,raw,meta=capture(tmp_path,NAME+b'='+TOKEN)
    prompt.write_bytes(TOKEN)
    with pytest.raises(ValueError,match='CLI input'):
        native.export_stream(prompt,raw,tmp_path/'trace',meta)


def test_unknown_projection_fails_closed(tmp_path):
    native.save(tmp_path/'runtime.json',dict(cli_projection='invalid'))
    with pytest.raises(ValueError,match='unknown CLI projection'):
        runner._projection(tmp_path)


def test_unrelated_data_is_unchanged(tmp_path):
    unrelated=b'USER_TEST_TOKEN='+b'c'*32
    prompt,raw,meta=capture(tmp_path,unrelated)
    dest=tmp_path/'published'
    native.export_stream(prompt,raw,dest,meta)
    assert unrelated in dest.read_bytes() and SOCK not in dest.read_bytes() and TOKEN in dest.read_bytes()


def root_diagnostic(style):
    base='/volume/forge-infra/sandbox/docker/overlay2/'
    lower=base+'l/'+'A'*26+':'+base+'l/'+'B'*26
    upper=base+'1'*64+'/diff'
    work=base+'1'*64+'/work'
    line='rw,relatime,lowerdir='+lower+',upperdir='+upper+',workdir='+work+',nouserxattr'
    prefix='overlay on / type overlay (' if style=='mount' else '/      overlay overlay '
    return prefix+line+(')' if style=='mount' else ''),[lower,upper,work]


def event_for(msg):
    return dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id='t',content=msg)]),
                tool_use_result=dict(stdout=msg,stderr=''))


@pytest.mark.parametrize('style',['mount','findmnt'])
def test_private_overlay_only_in_two_tool_result_mirrors(tmp_path,style):
    diagnostic,paths=root_diagnostic(style)
    text='ok\n'+diagnostic+'\nПривет 42'
    original=native.line(event_for(text))
    clean=native._redact_overlay(original)
    expected=original
    for v in paths:
        expected=expected.replace(v.encode(),MASK)
    assert clean==expected and native._redact_overlay(clean)==clean
    assert package.storage_material(original) and not package.storage_material(clean)
    prompt,raw,meta=capture(tmp_path,text.encode())
    before=native.sha(raw)
    native.save(tmp_path/'runtime.json',dict(cli_projection=native.IPC_PROJECTION))
    old=tmp_path/'old'
    previous=native.export_stream(prompt,raw,old,meta,**runner._projection(tmp_path))
    with pytest.raises(ValueError,match='private host metadata'):
        package.check_trace(old)
    (tmp_path/'runtime.json').unlink()
    native.save(tmp_path/'runtime.json',dict(cli_projection=native.MOUNT_PROJECTION))
    dest=tmp_path/'projected'
    assert native.export_stream(prompt,raw,dest,meta,**runner._projection(tmp_path))==previous
    package.check_trace(dest)
    assert native.sha(raw)==before
    assert sum(a!=b for a,b in zip(old.read_bytes().splitlines(),dest.read_bytes().splitlines(),strict=True))==1


@pytest.mark.parametrize('bad',['assistant','command','extra','unmirrored','wrong-layer','relative','not-root',
                                'embedded','different-marker','quoted','no-stdout','unrelated','duplicate'])
def test_unrecognized_diagnostic_fails_closed(tmp_path,bad):
    msg,paths=root_diagnostic('mount')
    if bad=='not-root':msg=msg.replace('on / type','on /workspace type')
    if bad=='wrong-layer':msg=msg.replace(paths[2],paths[2].replace('1','2'))
    if bad=='relative':msg=msg.replace('lowerdir=/','lowerdir=./')
    if bad=='embedded':msg='echo '+msg
    if bad=='different-marker':msg=msg.replace('forge-infra','not-a-station')
    if bad=='quoted':msg='"'+msg+'"'
    if bad=='duplicate':msg=msg+'\n'+msg
    event=event_for(msg)
    if bad=='assistant':event['type']='assistant'
    if bad=='command':event['message']['content'][0]['type']='tool_use'
    if bad=='extra':event['another_field']=paths[1]
    if bad=='unmirrored':event['tool_use_result']['stdout']='clean'
    if bad=='no-stdout':event.pop('tool_use_result')
    if bad=='unrelated':event['message']['content'].append(dict(type='text',text='irrelevant'))
    orig=native.line(event)
    assert native._redact_overlay(orig)==orig
    dest=tmp_path/'unchanged'
    dest.write_bytes(orig)
    with pytest.raises(ValueError,match='private host metadata'):
        package.check_trace(dest)


@pytest.mark.parametrize('encoded',[False,True])
@pytest.mark.parametrize('quote,delimiter',[
    (b'"',b'=>'), (b"'",b' => '), (b"'",b': '), (b'',b' => '),
    (b'\\"',b'=>'), (b'\\\\"',b' : '), (b'"',b' = '),
])
def test_local_fields_in_printed_maps(tmp_path, encoded, quote, delimiter):
    def pair(name,value):
        return quote+name+quote+delimiter+quote+value+quote
    record=b'{'+pair(NAME,TOKEN)+b', '+pair(PATH,SOCK)+b'}'
    prompt, raw, meta=capture(tmp_path,record,escaped=encoded)
    before=native.sha(raw)
    native.save(tmp_path/'runtime.json',dict(cli_projection=native.MAP_PROJECTION))
    out=tmp_path/'new'
    kw=runner._projection(tmp_path)
    stats=native.export_stream(prompt,raw,out,meta,**kw)
    assert stats['tool_calls']==1 and stats['output_records']==4
    package.check_trace(out)
    assert TOKEN not in out.read_bytes() and SOCK not in out.read_bytes()
    assert out.read_bytes().count(MASK)==7
    assert native.sha(raw)==before
    with pytest.raises(ValueError,match='local CLI credential'):
        native.check_ipc(raw.read_bytes())


@pytest.mark.parametrize('version',[native.MOUNT_PROJECTION,native.IPC_PROJECTION])
def test_legacy_projection_does_not_silently_change_signed_bytes(tmp_path,version):
    record=b'{"'+NAME+b'"=>"'+TOKEN+b'"}'
    prompt,raw,meta=capture(tmp_path,record)
    native.save(tmp_path/'runtime.json',dict(cli_projection=version))
    kw=runner._projection(tmp_path)
    assert kw['redact_maps'] is False
    assert TOKEN not in native._ipc_values(raw,mappings=False)
    assert TOKEN in native._ipc_values(raw)
    with pytest.raises(ValueError,match='local CLI credential'):
        native.export_stream(prompt,raw,tmp_path/'trace',meta,**kw)


@pytest.mark.parametrize('bad',[b'unknown',TOKEN+b'_',MASK+b'suffix',b''])
def test_unrecognized_map_value_cannot_pass_as_a_mask(tmp_path,bad):
    record=b'{"'+NAME+b'"=>"'+bad+b'"}'
    prompt,raw,meta=capture(tmp_path,record)
    with pytest.raises(ValueError,match='local CLI credential'):
        native.export_stream(prompt,raw,tmp_path/'trace',meta)


def test_adjacent_assignment_cannot_hide_behind_mask():
    first=b'{"'+NAME+b'"=>"'+MASK+b'"'
    native.check_ipc(first+b'}')
    with pytest.raises(ValueError,match='local CLI credential'):
        native.check_ipc(first+b', "'+PATH+b'"=>"'+SOCK+b'"}')
