from pathlib import Path
import runpy
import pytest

history=runpy.run_path(str(Path(__file__).resolve().parents[1]/'core/tools/p19_history.py'))
check=history['_typed_refusal']

def record(name,args,detail,**fields):
    req=dict(type='tool_use',id='x',name=name,input=args)
    meta=dict(id='x',**fields)
    value='<tool_use_error>'+detail+'</tool_use_error>' if 'permission_decision' not in meta else detail
    block=dict(type='tool_result',tool_use_id='x',is_error=True,content=value)
    event=dict(tool_result_meta=[meta],tool_use_result='Error: '+detail)
    return block,event,req

def refusal(kind):
    decision=dict(decision='accept',source='settings',reason_type='rule')
    p='/project/file'
    missing='File does not exist. Note: your current working directory is /project.'
    if kind=='paginated':
        return record('Read',dict(file_path=p,offset=0,limit=12),missing,
                      file_refusal=dict(reason='file_not_found'),permission_decision=decision)
    if kind=='write':
        return record('Write',dict(file_path=p,content='hello'),
                      'File has not been read yet. Read it first before writing to it.',
                      file_refusal=dict(reason='not_read'))
    if kind=='io':
        return record('Read',dict(file_path=p),"EACCES: permission denied, open '/project/file'",
                      permission_decision=decision)
    if kind=='mkdir':
        return record('Write',dict(file_path=p,content='text'),"EACCES: permission denied, mkdir '/project'",
                      permission_decision=decision)
    if kind=='temp':
        return record('Write',dict(file_path=p,content='text'),"EACCES: permission denied, open '/project/file.tmp.2.012345abcdef'",
                      permission_decision=decision)
    args=dict(file_path=p,old_string='x',new_string='y',replace_all=False)
    if kind=='missing':
        return record('Edit',args,missing,file_refusal=dict(reason='file_not_found'))
    if kind=='unchanged':
        return record('Edit',dict(args,new_string='x'),
                      'No changes to make: old_string and new_string are exactly the same.',
                      file_refusal=dict(reason='no_change'))
    return record('Edit',args,
                  'Found 2 matches of the string to replace, but replace_all is false. '
                  'To replace all occurrences, set replace_all to true. To replace only one occurrence, '
                  'please provide more context to uniquely identify the instance.\nString: x',
                  file_refusal=dict(reason='text_repeated',matches=2))

@pytest.mark.parametrize('kind',['paginated','write','io','mkdir','temp','missing','unchanged','repeated'])
@pytest.mark.parametrize('bad',[None,'result','tag','conflict','unbound','changed','extra','relative','metadata','other'])
def test_exact_cli_refusal_with_request_and_result(kind,bad):
    block,event,req=refusal(kind)
    if bad=='result':event['tool_use_result']='unconfirmed'
    if bad=='tag':block['is_error']=1
    if bad=='conflict':event['tool_result_meta'][0]['non_execution_kind']='unknown'
    if bad=='unbound':req['id']='other'
    if bad=='changed':block['content']+='.'
    if bad=='extra':req['input']['run_in_background']=True
    if bad=='relative':req['input']['file_path']='file'
    if bad=='metadata':event['tool_result_meta']*=2
    if bad=='other':req['name']='Bash'
    assert check(block,event,req)==(bad is None)

def test_preserves_unmatched_edit_rules():
    args=dict(file_path='/project/file',old_string='x',new_string='y',replace_all=False)
    assert not check(*record('Edit',args,'String to replace not found in file.\nString: x',file_refusal=dict(reason='text_not_found')))

@pytest.mark.parametrize('bad',[None,'parseable','meta','validating','size','input','id'])
def test_unparsed_cli_input_cannot_be_a_dispatched_command(bad):
    raw='{"command":"'+'a'*214+('"}'if bad=='parseable'else'')
    n=len(raw)
    msg=(f'InputValidationError: Bash was called with input that could not be parsed as JSON.\n'
         f'You sent (first 200 of {n} bytes): {raw[:200]}\n'
         'Common causes: unescaped backslashes in file paths (use / or \\\\), unescaped control characters, '
         'or truncated output. Retry with valid JSON.')
    b,e,r=record('Bash',dict(__unparsedToolInput=dict(raw=raw,len=n)),msg,
                 input_invalid=True,remedy={'kind':'advice_to_claude'})
    e['tool_use_result']=f'InputValidationError: JSON parse failed ({n} bytes)'
    if bad=='meta':e['tool_result_meta'][0]['input_invalid']=False
    if bad=='validating':e['tool_use_result']='not confirmed'
    if bad=='size':r['input']['__unparsedToolInput']['len']+=1
    if bad=='input':r['input']['command']='true'
    if bad=='id':b['tool_use_id']='other'
    assert check(b,e,r)==(bad is None)
