from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import harbor_once as native
from workspace import package,evidence,runner
import p19_resume


def diagnostic():
    root='/volume/forge-infra/sandbox/docker/overlay2/'
    paths=[root+'l/'+'A'*26+':'+root+'l/'+'B'*26,root+'1'*64+'/diff',root+'1'*64+'/work']
    opts='lowerdir='+paths[0]+',upperdir='+paths[1]+',workdir='+paths[2]+',nouserxattr'
    return ('overlay / overlay rw,relatime,'+opts+' 0 0\nproc /proc proc rw 0 0\n'
            '105 90 0:101 / / rw,relatime - overlay overlay rw,'+opts),paths


def event(text):
    return dict(type='user',message=dict(content=[dict(type='tool_result',tool_use_id='t',content=text)]),
                tool_use_result=dict(stdout=text,stderr=''))


def pair():
    text,paths=diagnostic()
    before=native.line(event('unchanged 测试\n'+text+'\nlast'))
    after=before
    for v in paths:
        after=after.replace(v.encode(),b'[REDACTED]')
    return before,after


def test_only_project_two_proc_rows_and_their_stdout_copy(tmp_path):
    before,after=pair()
    assert native._redact_overlay(before)==before
    assert package.storage_material(before) and not package.storage_material(after)
    assert native._redact_proc_overlay(before)==after and native._redact_proc_overlay(after)==after
    assert after.count(b'[REDACTED]')==12
    raw=tmp_path/'raw'
    start=native.line(dict(type='system',subtype='init'))
    call=native.line(dict(type='assistant',message=dict(content=[dict(type='tool_use',name='Bash',
                     input={'command':'ls'},id='t')])))
    end=native.line(dict(type='result',subtype='success',is_error=False,result='ok'))
    raw.write_bytes(start+call+before+end)
    pin=native.sha(raw)
    prompt=tmp_path/'prompt'
    prompt.write_text('Inspect.')
    meta=dict(agent=native.AGENT,model='test',trial='trial',task_name='pkg',
              archive_sha256='abc',task_checksum='def',started_at='test')
    old,new=tmp_path/'old',tmp_path/'new'
    native.export_stream(prompt,raw,old,meta,redact_mounts=False)
    with pytest.raises(ValueError,match='host metadata'):
        package.check_trace(old)
    native.export_stream(prompt,raw,new,meta,redact_mounts=True)
    assert native.sha(raw)==pin and new.read_bytes()==old.read_bytes().replace(before,after)
    details=native.checked_mount_export(old,new)
    assert (details['masked_line'],details['capture_lines'])==(4,5)


@pytest.mark.parametrize('bad',['assistant','tool-input','no-mirror','stderr','extra','mixed','duplicate',
                                'order','no-info','no-mounts','body','non-root','wrong-id','suffix',
                                'changed-mirror','other-path','id-size','trailing-cr','extra-option'])
def test_unrecognized_diagnostic_survives_unchanged(bad):
    msg,paths=diagnostic()
    if bad=='duplicate':msg+='\n'+msg
    if bad=='order':msg='\n'.join(reversed(msg.splitlines()))
    if bad=='no-info':msg=msg.split('\n')[0]
    if bad=='no-mounts':msg=msg.split('\n')[-1]
    if bad=='body':msg='echo '+msg
    if bad=='non-root':msg=msg.replace(' / / rw,',' / /workspace rw,')
    if bad=='wrong-id':msg=msg.replace(paths[1],paths[1].replace('1','2'))
    if bad=='suffix':msg=msg.replace(' 0 0',' 1 1')
    if bad=='mixed':msg=msg.replace(paths[0],paths[0].replace('A','C'),1)
    if bad=='id-size':msg=msg.replace('105 ', '1'*11+' ')
    if bad=='trailing-cr':msg+='\r'
    if bad=='extra-option':msg+='\nupperdir=something'
    obj=event(msg)
    if bad=='assistant':obj['type']='assistant'
    if bad=='tool-input':obj['message']['content'][0]['type']='tool_use'
    if bad=='no-mirror':obj.pop('tool_use_result')
    if bad=='stderr':obj['tool_use_result']['stderr']='nonempty'
    if bad=='changed-mirror':obj['tool_use_result']['stdout']+='.'
    if bad=='extra':obj['message']['content'].append(dict(type='text',text='yo'))
    if bad=='other-path':obj['unrelated']=paths[1]
    raw=native.line(obj)
    assert native._redact_proc_overlay(raw)==raw and package.storage_material(raw)


@pytest.mark.parametrize('bad',['same','more','short','double','tail','head','mid','newline','link',
                                'other-storage','non-mount','wrong-mask'])
def test_never_accept_partial_rewrite_or_second_leak(tmp_path,bad):
    before,after=pair()
    header=b'{"type":"stdin"}\n'
    end=b'{"type":"result"}\n'
    a,b=header+before+end,header+after+end
    if bad=='same':a=b
    if bad=='more':b+=end
    if bad=='short':b=b[:-len(end)]
    if bad=='double':a+=before;b+=after
    if bad=='tail':b=b[:-len(end)]+header
    if bad=='head':a=before;b=after
    if bad=='mid':b=b.replace(b'last',b'wrong')
    if bad=='newline':b=b[:-1]
    if bad=='other-storage':a+=before;b+=before
    if bad=='non-mount':a=header+end
    if bad=='wrong-mask':b=b.replace(b'REDACTED',b'REPLACED')
    old,new=tmp_path/'old',tmp_path/'new'
    old.write_bytes(a);new.write_bytes(b)
    if bad=='link':(tmp_path/'other').hardlink_to(old)
    with pytest.raises(ValueError):
        native.checked_mount_export(old,new)


def test_mount_receipt_bound_to_diagnostic_and_projection(tmp_path):
    line=tmp_path/'local/lanes/01/lines/case'
    home=line/'public-trials/hash'
    runtime=home/'session/solve/runtime.json'
    runtime.parent.mkdir(parents=True)
    local=home/'recovery'
    original=local/'partial/session.jsonl'
    final=line/'p19-source/v1/payload/rollout/run-001/session.jsonl'
    for f,data in zip((original,final),pair()):
        f.parent.mkdir(parents=True)
        f.write_bytes(b'{"type":"stdin"}\n'+data)
    package.save(home/'started.json',dict(permit=True))
    package.save(local/'interruption.json',dict(phase='solver-or-regrade',exception='ValueError'))
    package.save(home/'session/solve.json',dict(trial='solver',session_sha256=package.sha(final),
                 raw_cli_sha256='raw',submission_sha256='answer'))
    receipt=tmp_path/'acceptance/recovery/case/hash.json'
    receipt.parent.mkdir(parents=True)
    note=dict(task='case',archive='hash',version='v1',interruption=package.sha(local/'interruption.json'),
              trial='solver',session=package.sha(final),submission='answer',reason='reviewed-mount',
              permit=package.sha(home/'started.json'),prefix_sha256=package.sha(original),raw_cli_sha256='raw',
              **native.checked_mount_export(original,final))
    for f in (receipt,local/'intent.json'):
        package.save(f,note)
    package.save(home/'finished.json',dict(recovery_sha256=package.sha(receipt)))
    with pytest.raises(ValueError,match='wrong mount projection'):
        evidence.recovery_proof(line,'v1','hash')
    package.save(runtime,dict(cli_projection=native.MOUNT_PROJECTION))
    assert evidence.recovery_proof(line,'v1','hash')=={'recovery':package.sha(receipt)}
    original.write_bytes(original.read_bytes().replace(b'last',b'new'))
    with pytest.raises(ValueError):
        evidence.recovery_proof(line,'v1','hash')
