"""Read-only evidence for closed role continuations and superseded review interruptions.

Never a trial, retry instruction or approval. No solver streams are accepted here.
"""
from pathlib import Path
import datetime
import hashlib
import json
import re
import runpy

META=re.compile(r"role=reviewer round=(\d+) rc=([01]) start=([^\r\n]+?) end=([^\r\n]+?) session=(\S+) resumed=(\S+) (.+) prompt=(.+)")
LIMIT=re.compile(r"API Error: Claude's response exceeded the [1-9]\d{0,7} output token maximum\. To configure this behavior, set the CLAUDE_CODE_MAX_OUTPUT_TOKENS environment variable\.")


def need(ok,message):
    if not ok:raise ValueError('review history: '+message)


def raw(path):
    need(path.resolve()==path and path.is_file() and path.stat().st_nlink==1,'expected original file')
    return path.read_bytes()


def sha(path):
    return hashlib.sha256(raw(path)).hexdigest()


def segment(path,sid,ended,seen):
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    fingerprint=sha(path)
    record=inspect(path,sid,history=True)
    need(not record['http'] and record['tools']>0 and not record['retry'],'unexpected transport or retry')
    init=0
    before=last=None
    with path.open('rb') as f:
        for line in f:
            need(line.endswith(b'\n'),'partial event')
            before=last
            last=json.loads(line)
            t=last['type']
            if t=='system' and last.get('subtype')=='init':init+=1
            if t not in ('assistant','user'):continue
            for b in last['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    need(b['id'] not in seen,'reused request')
                    seen.add(b['id'])
                elif b.get('type')=='tool_result':
                    content=b['content']
                    need(b.get('is_error',False) is False or
                         (ended and b.get('is_error') is True and isinstance(content,str)
                          and re.match(r'^Exit code [1-9]\d*\b',content)),'unresolved tool outcome')
    need(init==1 and last and before and last['type']=='result' and last.get('session_id')==sid and
         last.get('subtype')=='success' and type(last.get('num_turns')) is int and last['num_turns']>0 and
         sha(path)==fingerprint,'unstable or incomplete terminal')
    if ended:
        need(record['success'] and last.get('terminal_reason')=='completed','review did not finish')
    else:
        need(last.get('is_error') is True and last.get('terminal_reason')=='api_error'
             and before.get('type')=='assistant' and before.get('error')=='max_output_tokens'
             and LIMIT.fullmatch(str(last.get('result',''))),'not a closed output limit')
    return record['tools'],fingerprint


_DISCONNECT_NOTICE='API Error: Connection lost mid-response. The response above may be incomplete.'


def _summary_denial(request, notice, event, reply):
    """Match the CLI policy decision and non-execution receipt, never run the input."""
    key=request.get('id'); args=request.get('input')
    text=reply.get('content')
    need(isinstance(key,str) and key and request.get('type')=='tool_use' and
         request.get('name')=='Bash' and type(args) is dict and
         set(args)<=set(('command','description')) and isinstance(args.get('command'),str)
         and args['command'].strip() and isinstance(args.get('description',''),str),
         'ambiguous refused command')
    need(notice.get('type')=='system' and notice.get('subtype')=='permission_denied'
         and notice.get('tool_name')=='Bash' and notice.get('tool_use_id')==key
         and notice.get('decision_reason_type')=='safetyCheck'
         and isinstance(notice.get('decision_reason'),str) and notice['decision_reason'].strip()
         and isinstance(text,str) and text.strip() and not text.startswith('Exit code ')
         and notice.get('message')==text, 'missing local refusal notice')
    meta=dict(id=key,non_execution_kind='user-rejected',
              permission_decision=dict(decision='reject',source='config'))
    need(event.get('type')=='user' and 'parent_tool_use_id' in event and
         event['parent_tool_use_id'] is None and reply.get('is_error') is True
         and event.get('message')==dict(role='user',content=[reply])
         and event.get('tool_result_meta')==[meta] and event.get('tool_use_result')=='Error: '+text,
         'missing local refusal receipt')
    return dict(tool_name='Bash',tool_use_id=key,tool_input=args)


_PARTIAL_ANSWER_CUE=('Your response above was cut off mid-stream. Resume directly from where it stops '
                     '— no apology, no recap. If none of it survived, answer the request from the start.')


def _author_retry_boundary(trail):
    """The CLI asked to continue a truncated thought. No tool was requested."""
    if len(trail)<2:return False
    before,cue=trail[-2:]
    msg=before.get('message') or {}
    blocks=msg.get('content')
    return (before.get('type')=='assistant' and not before.get('is_api_error_message')
            and msg.get('role')=='assistant' and msg.get('model')=='deepseek-v4.1-flash-1214-official'
            and msg.get('stop_reason',False) is None and type(blocks) is list and len(blocks)==1
            and type(blocks[0]) is dict and blocks[0].get('type')=='thinking'
            and cue.get('type')=='user' and cue.get('isSynthetic') is True
            and cue.get('parent_tool_use_id',False) is None and not cue.get('tool_use_result')
            and cue.get('message')==dict(role='user',content=[dict(type='text',text=_PARTIAL_ANSWER_CUE)]))


def _summarized_part(path,sid,ended,seen,*,summary_only=False,author=False,final_drop=False,
                     author_drop=False,review_drop=False,probe_label=None,held=False):
    """Check a closed summary failure and its already completed continuation."""
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    fingerprint=sha(path)
    checked=inspect(path,sid,history=True)
    need(not checked['http'] and not checked['retry'],'unexpected transport or retry')
    if summary_only:
        need((author or review_drop) and not ended and checked['tools']==0,'unexpected tools during summary')
    else:
        need(checked['tools']>0,'empty active segment')
    pending={};trail=[];errors=0;boundary=False;started=False
    need(not held or (review_drop and not summary_only and not probe_label),'unexpected held action')
    closed_author=author_drop and ended
    continued=closed_author or (held and ended)
    held_retries=0
    interrupted_summary=False;denials=[];awaiting_response=False;throttled=False
    for i,raw_line in enumerate(raw(path).splitlines(keepends=True)):
        need(raw_line.endswith(b'\n'),'partial event')
        event=json.loads(raw_line)
        kind=event.get('type');sub=event.get('subtype')
        need((i==0)==(kind=='system' and sub=='init'),'misplaced session start')
        if author_drop or review_drop:
            # Evidence only. A single observed throttle must be answered in this
            # dispatch. The author CLI can emit progress for the interrupted turn.
            progress=kind=='system' and sub=='thinking_tokens'
            if awaiting_response and author_drop and progress:
                need(set(event)=={'type','subtype','estimated_tokens','estimated_tokens_delta','session_id','uuid'}
                     and type(event['estimated_tokens']) is int and type(event['estimated_tokens_delta']) is int,
                     'invalid continuation counter')
            if awaiting_response and not ((held or author_drop) and progress):
                msg=event.get('message') or {}
                need(kind=='assistant' and not event.get('is_api_error_message') and
                     msg.get('role')=='assistant' and msg.get('model')=='deepseek-v4.1-flash-1214-official'
                     and msg.get('content'),'missing resumed reviewer reply')
                awaiting_response=False
            if sub=='api_retry':
                delay=event.get('retry_delay_ms')
                prior=trail[-1] if trail else {}
                limited=bool(probe_label and review_drop and not ended and not summary_only and not throttled and
                             prior.get('compact_result')=='failed' and prior.get('compact_error')==_DISCONNECT_NOTICE and
                             event.get('error')=='rate_limit' and type(event.get('error_status')) is int and
                             event['error_status']==429)
                if author_drop and not ended and not summary_only and not throttled:
                    limited=bool(event.get('error')=='rate_limit' and type(event.get('error_status')) is int
                                 and event['error_status']==429 and _author_retry_boundary(trail))
                if limited:throttled=awaiting_response=True
                resumed=bool(held and ended and boundary and not interrupted_summary and
                             ((event.get('error')=='unknown' and event.get('error_status',False) is None)
                              or (event.get('error')=='rate_limit' and type(event.get('error_status')) is int
                                  and event['error_status']==429)))
                if resumed:
                    held_retries+=1
                    need(not awaiting_response and held_retries<=2,'unanswered held retry')
                    awaiting_response=True
                need((limited or resumed or (author_drop and event.get('error')=='unknown' and
                     event.get('error_status',False) is None)) and kind=='system' and not pending and
                     type(event.get('attempt')) is int and
                     event['attempt']==1 and type(event.get('max_retries')) is int and
                     event['max_retries']==10 and type(delay) is int and 0<delay<=10000 and
                     not set(event).difference({'type','subtype','attempt','max_retries','retry_delay_ms',
                          'error_status','error','session_id','uuid','written_at'}),'unexpected API retry')
            need(author==author_drop and author!=review_drop and not final_drop and event.get('session_id')==sid and
                 (not event.get('error') or event.get('is_api_error_message') is True or sub=='api_retry'),
                 'different summary session')
            previous_success=bool(trail and trail[-1].get('compact_result')=='success')
            is_boundary=kind=='system' and sub=='compact_boundary'
            need(previous_success==is_boundary and (not is_boundary or
                 event.get('compact_metadata',{}).get('trigger')=='auto'),
                 'unmatched automatic compaction boundary')
            if event.get('compact_result') is not None:
                # Earlier auto-compactions can succeed in the same dispatch.
                # A failed attempt must be the same typed local disconnect.
                need(kind=='system' and sub=='status' and not pending and trail and
                     trail[-1].get('type')=='system' and trail[-1].get('subtype')=='status' and
                     trail[-1].get('status')=='compacting' and
                     ((event['compact_result']=='success' and not event.get('compact_error')) or
                      ((not ended or (continued and boundary)) and event['compact_result']=='failed'
                       and event.get('compact_error')==_DISCONNECT_NOTICE)),
                     'mixed summary errors')
                if continued and event['compact_result']=='failed':
                    need(event.get('status') is None and not set(event).difference({
                        'type','subtype','status','session_id','uuid','written_at',
                        'compact_result','compact_error'}), 'unexpected compaction failure details')
                    interrupted_summary=True
        if final_drop:
            need(event.get('session_id')==sid and not (author or summary_only)
                 and (not event.get('error') or event.get('is_api_error_message') is True),
                 'different final summary session')
            if event.get('compact_result') is not None:
                need(kind=='system' and sub=='status' and not pending and
                     ((ended and event['compact_result']=='success') or
                      (not ended and event['compact_result']=='failed'
                       and event.get('compact_error')==_DISCONNECT_NOTICE)),
                     'mixed final summary errors')
        if event.get('is_api_error_message'):errors+=1
        if kind=='system' and sub=='status' and event.get('status')=='compacting':started=True
        if kind=='system' and sub=='compact_boundary' and started and trail:
            status=trail[-1]
            if (not pending and status.get('type')=='system' and status.get('subtype')=='status'
                    and status.get('compact_result')=='success'
                    and event.get('compact_metadata',{}).get('trigger')=='auto'):
                boundary=True
                # The initial boundary predates any later disconnect. A fresh
                # automatic success must close each intervening failure.
                interrupted_summary=False
        if kind in ('assistant','user'):
            for block in event['message']['content']:
                if not isinstance(block,dict):continue
                if block.get('type')=='tool_use':
                    need(not ended or boundary,'request before successful compaction')
                    need(not closed_author or kind=='assistant','invalid author request')
                    need(not probe_label or kind=='assistant','invalid reviewer request')
                    key=block['id']
                    need(key not in seen,'reused request')
                    seen.add(key);pending[key]=block
                elif block.get('type')=='tool_result':
                    request=pending.pop(block['tool_use_id'],None)
                    if author_drop or review_drop:
                        need(request,'unknown action in interrupted summary')
                        if review_drop and not ended and request.get('name') not in ('Read','Bash'):
                            if held:
                                # The entire sequence is reconciled by _held_changes.
                                need(request.get('name') in ('Write','Edit'),'unknown held action')
                            else:
                                need(probe_label and not summary_only,'unexpected action in interrupted summary')
                                _closed_probe(path,probe_label,request,event,block)
                        if (closed_author and request.get('name')=='Bash' and trail and
                                trail[-1].get('subtype')=='permission_denied'):
                            denials.append(_summary_denial(request,trail[-1],event,block))
                        else:
                            _disconnect_tool(request,event,block)
                    if final_drop and block.get('is_error'):
                        need(request and request.get('name')=='Bash' and isinstance(block.get('content'),str)
                             and re.match(r'^Exit code [1-9]\d*\b',block['content']),'uncertain final action')
                    need(request and (_closed_tool(block,event,request) or
                         (author and ended and _unmatched_edit(block,event,request,
                             path.parents[1]/'work',unchanged=True))),'unresolved tool outcome')
        trail=(trail+[event])[-4:]
    need(len(trail)==4 and not pending and not awaiting_response and sha(path)==fingerprint,
         'unstable or incomplete review')
    start,status,message,terminal=trail
    need(terminal.get('type')=='result' and terminal.get('session_id')==sid and
         terminal.get('subtype')=='success' and type(terminal.get('num_turns')) is int and
         terminal['num_turns']>0,'missing terminal')
    if continued:
        need(not interrupted_summary,'unresolved intermediate compaction')
        need(terminal.get('permission_denials',[])==denials,'unmatched refusal in completed summary')
    if ended:
        need(boundary and not errors and checked['success'] and terminal.get('terminal_reason')=='completed',
             'uncompleted review after summarization')
    else:
        why=_DISCONNECT_NOTICE if (final_drop or author_drop or review_drop) else 'summarization produced empty response'
        if author_drop or review_drop:
            need('api_error_status' in terminal and terminal.get('stop_reason')=='stop_sequence' and
                 message.get('parent_tool_use_id') is None and
                 all('api_error' not in ev and 'request_id' not in ev and
                     'api_error_params' not in ev and ev.get('api_error_status') is None
                     for ev in (message,terminal)) and _empty_error_usage(message.get('message') or {}),
                 'unconfirmed compaction disconnect')
        if final_drop or author_drop or review_drop:
            need(message['message'].get('model')=='<synthetic>' and
                 message['message'].get('role')=='assistant' and
                 message['message'].get('stop_reason')=='stop_sequence','wrong summary failure message')
        text='Prompt is too long · automatic compaction failed: '+why
        need(errors==1 and not checked['success'] and
             start.get('type')=='system' and start.get('subtype')=='status' and start.get('status')=='compacting' and
             status.get('type')=='system' and status.get('subtype')=='status' and
             status.get('compact_result')=='failed' and status.get('compact_error')==why and
             message.get('type')=='assistant' and message.get('error')=='invalid_request' and
             message.get('is_api_error_message') is True and message['message']['content']==[dict(type='text',text=text)] and
             terminal.get('is_error') is True and terminal.get('terminal_reason')=='blocking_limit' and
             terminal.get('api_error_status') is None and terminal.get('result')==text,'unexpected summary failure')
    if author and not ended:
        need(message['message'].get('model')=='<synthetic>' and
             all(x.get('session_id')==sid for x in trail),'unbound author summary failure')
    if summary_only:
        events=list(map(json.loads,raw(path).splitlines()))
        need(len(events)>=5 and terminal['num_turns']==1 and
             all(e.get('session_id')==sid and e.get('type')=='system' and
                 e.get('subtype')=='status' and e.get('status')=='compacting' and
                 not e.get('compact_result') and 'message' not in e
                 for e in events[1:-4]),'unexpected events in summary-only continuation')
    return checked['tools'],fingerprint


def _narrative_rejection(line,label,version,archive,n,observations,docs,marker,findings):
    """Prove a historical rejection only. Never infer a permit from a narrative."""
    short=(marker.startswith('TRIAL — '+line.name+' '+label+' initial review of '+version+
                             ' (archive '+archive+'). ') and
           marker.rstrip('\n').endswith('See '+label+'-findings.md and '+label+'-request.md.') and
           len(marker.splitlines())==1)
    long=marker.startswith(label+'-TRIAL\n\n'+line.name+' / ') and (
        '\nInitial review of PRE-REVIEW '+version+' archive\n'+archive+'.\n' in marker)
    need((short or long) and len(marker)<=16384 and '\x00' not in marker and
         re.findall(r'[0-9a-f]{64}',marker)==[archive] and 'PUBLIC_TRIAL' not in marker and
         len([s for s in findings if s.strip().startswith('PUBLIC_TRIAL')])==1,
         'wrong rejected marker identity')
    _review_writes(line,label,n,observations,docs)


def _review_writes(line,label,n,observations,docs,*,split_final=False,final_request=False,initial_correction=False,
                   script=None,script_digest=None):
    paths={line/'review'/(label+'-'+k):k for k in docs}
    if script is not None:
        need(not (split_final or final_request or initial_correction) and script not in paths and
             script.parent==line/'review/ws' and sha(script)==script_digest,'different review generator')
        docs=dict(docs,source=script_digest)
        paths[script]='source'
    pending={};contents={};edited=0
    last=len(observations)-1
    for part,(_,expected) in enumerate(observations):
        stream=line/f'rounds/reviewer-r{n+part}.jsonl'
        need(sha(stream)==expected,'changed review segment')
        for data in raw(stream).splitlines():
            event=json.loads(data)
            if event.get('type') not in ('assistant','user'):continue
            for b in event['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use' and b.get('name') in ('Write','Edit'):
                    args=b['input']
                    dest=Path(args['file_path'])
                    if dest not in paths:continue
                    expected_part=0 if split_final and paths[dest]=='findings.md' else last
                    need(part==expected_part and event['type']=='assistant' and not pending and
                         (not split_final or b['name']=='Write') and
                         str(dest)==args['file_path'],'wrong review action')
                    pending[b['id']]=(dest,b['name'],args)
                if b.get('type')!='tool_result' or b['tool_use_id'] not in pending:continue
                dest,action,args=pending.pop(b['tool_use_id'])
                result=event.get('tool_use_result')
                need(event['type']=='user' and b.get('is_error',False) is False and
                     type(result) is dict and result.get('filePath')==str(dest) and
                     result.get('userModified') is False,'unbound reviewer receipt')
                if action=='Write':
                    text=args['content']
                    need(dest not in contents and set(args)=={'file_path','content'} and
                         b['content'].startswith('File created successfully at: '+str(dest)+' ') and
                         result==dict(filePath=str(dest),content=text,originalFile=None,
                                      type='create',structuredPatch=[],userModified=False),
                         'unproven review creation')
                else:
                    before=contents.get(dest)
                    old=args['old_string'];new=args['new_string']
                    doc_expected='source' if script is not None else 'request.md' if final_request else 'findings.md'
                    need(paths[dest]==doc_expected and before and edited<(2 if final_request or initial_correction else 1) and
                         set(args)=={'file_path','old_string','new_string','replace_all'} and
                         args['replace_all'] is False and old and old!=new and before.count(old)==1 and
                         result.get('oldString')==old and result.get('newString')==new and
                         result.get('replaceAll') is False and result.get('originalFile')==before and
                         type(result.get('structuredPatch')) is list and result['structuredPatch'] and
                         b['content'].startswith('The file '+str(dest)+' has been updated successfully.'),
                         'unproven review correction')
                    edited+=1
                    text=before.replace(old,new,1)
                contents[dest]=text
        need(not pending and sha(stream)==expected,'unstable reviewer receipts')
    need(contents.keys()==paths.keys() and all(raw(f)==value.encode() and sha(f)==docs[paths[f]]
         for f,value in contents.items()),'different review documents')


def _closed_probe(path,stage,request,event,reply):
    """Only acknowledge a completed write to a still-identical reviewer probe."""
    dest=Path(request['input']['file_path'])
    data=request['input']['content']
    receipt=event.get('tool_use_result')
    need(request['name']=='Write' and set(request['input'])=={'file_path','content'}
         and str(dest)==request['input']['file_path'] and dest.parent==path.parents[1]/'review/ws'
         and re.fullmatch(re.escape(stage)+r'-[A-Za-z0-9][A-Za-z0-9_-]*\.py',dest.name)
         and event['type']=='user' and reply.get('is_error',False) is False
         and isinstance(data,str) and data.strip() and raw(dest)==data.encode()
         and type(receipt) is dict and receipt.get('filePath')==str(dest)
         and receipt.get('content')==data and receipt.get('userModified') is False,
         'unconfirmed reviewer probe')
    _review_write_result(receipt,dest,reply)
    m=ROLE_META.fullmatch(raw(path.with_suffix('.meta')).decode().strip())
    need(m and datetime.datetime.fromisoformat(m[4]).timestamp()<=dest.stat().st_mtime
         <datetime.datetime.fromisoformat(m[5]).timestamp()+1,'probe outside interrupted review')


def _review_write_result(receipt,dest,reply):
    before=receipt['originalFile']
    updated=receipt['type']=='update'
    prefix=('The file '+str(dest)+' has been updated successfully.' if updated else
            'File created successfully at: '+str(dest)+' ')
    need(set(receipt)=={'type','filePath','originalFile','content','structuredPatch','userModified'}
         and type(reply['content']) is str and reply['content'].startswith(prefix)
         and type(receipt['structuredPatch']) is list and
         ((updated and receipt['structuredPatch'] and type(before) is str and before!=receipt['content']) or
          (receipt['type']=='create' and before is None and not receipt['structuredPatch'])),
         'ambiguous reviewer write')


def _compacted_initial_docs(line,label,n,observations,docs,version,archive,marker):
    """Only the final dispatch may have written the rejected opinion."""
    need(marker.startswith(label+'-TRIAL\n\nTRIAL — '+version+' initial review passed for archive\n'+archive+'\n')
         and re.findall(r'[0-9a-f]{64}',marker)==[archive] and len(marker)<=16384 and '\x00' not in marker
         and 'PUBLIC_TRIAL '+archive not in marker,'wrong rejected opinion')
    files={line/'review'/(label+'-'+suffix):suffix for suffix in docs}
    marker_path=line/'review'/(label+'-TRIAL')
    documents=set(files)-{marker_path}
    state={};pending={};closed=False
    for part,(_,digest) in enumerate(observations):
        f=line/f'rounds/reviewer-r{n+part}.jsonl'
        need(sha(f)==digest,'changed initial continuation')
        for row in raw(f).splitlines():
            event=json.loads(row)
            if event.get('type') not in ('assistant','user'):continue
            for b in event['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    name=b['name'];args=b['input']
                    if name=='Bash':
                        if label+'-TRIAL' not in args['command']:continue
                        dest=marker_path
                    elif name in ('Write','Edit'):
                        dest=Path(args['file_path'])
                        if dest not in files:continue
                        need(dest in documents and str(dest)==args['file_path'],'wrong opinion document')
                    else:continue
                    need(part==len(observations)-1 and not pending and not closed and
                         event['type']=='assistant','opinion outside completed dispatch')
                    pending[b['id']]=(name,args,dest)
                if b.get('type')!='tool_result' or b['tool_use_id'] not in pending:continue
                op,args,dest=pending.pop(b['tool_use_id'])
                result=event.get('tool_use_result')
                need(event['type']=='user' and b.get('is_error',False) is False and
                     type(result) is dict,'missing initial opinion receipt')
                if op=='Bash':
                    creation='cat > "$LINE_DIR/review/'+label+'-TRIAL" <<\'EOF\'\n'+marker+'EOF\n'
                    lines=result['stdout'].splitlines()
                    need(set(state)==documents and args['command'].count(creation)==1 and
                         'sha256sum ' in args['command'].split(creation,1)[1]
                         and result['stdout']==b['content'] and not result['stderr']
                         and result['interrupted'] is False and not result.get('backgroundTaskId') and
                         all(lines.count(docs[key]+'  '+str(fpath))==1 for fpath,key in files.items()),
                         'incomplete rejected opinion checksum receipt')
                    closed=True
                    continue
                need(result['filePath']==str(dest) and result['userModified'] is False and
                     result['originalFile']==state.get(dest),'different review document history')
                if op=='Write':
                    _review_write_result(result,dest,b)
                    need(set(args)=={'file_path','content'} and result['content']==args['content'],
                         'changed review write')
                    state[dest]=args['content']
                else:
                    old=args['old_string'];new=args['new_string']
                    need(dest in state and old and old!=new and state[dest].count(old)==1 and
                         set(args)=={'file_path','old_string','new_string','replace_all'} and
                         args['replace_all'] is False and result['replaceAll'] is False and
                         result['oldString']==old and result['newString']==new and
                         type(result['structuredPatch']) is list and result['structuredPatch'] and
                         b['content'].startswith('The file '+str(dest)+' has been updated successfully.'),
                         'unconfirmed change to opinion')
                    state[dest]=state[dest].replace(old,new,1)
        need(not pending and sha(f)==digest,'unclosed opinion action')
    need(closed and all(raw(p)==state[p].encode() for p in documents) and
         all(sha(p)==docs[k] for p,k in files.items()),'unproven retired initial review')


def _rejected_initial(line,label,n,times,observations,*,compacted=False,disconnected=False):
    """A rejected initial opinion never substitutes for the new independent review."""
    gates=line/'gates'
    verdict=gates/(label+'-rejected.txt')
    need(raw(verdict).decode().splitlines()==[
        'TRIAL rejected',f'ValueError station history check FAIL trace-continuity reviewer-r{n} unresolved-review-interruption'
    ],'no recorded historical rejection')
    k=int(label[1:])
    gate=gates/(label+'-workspace.json')
    audit=gates/(label+'-audit.json')
    report=json.loads(raw(gate))
    review=json.loads(raw(audit))
    previous=report['binding']['archive_sha256']
    need(re.fullmatch(r'[0-9a-f]{64}',previous) and report['status']=='PASS' and report['phase']=='initial'
         and review['gate']==sha(gate) and type(review['reviewer_prior']) is int
         and review['reviewer_prior']==n-1,'unbound initial review')
    version=report['version']
    need(re.fullmatch(r'v[1-9]\d*',version) and raw(line/'snap'/label/'VERSION').decode().strip()==version and
         sha(line/'p19-source'/version/'payload/task.tar')==previous,'wrong rejected archive')
    for f in (gates/(label+'-permit.json'),line/'author-trials'/(previous+'.permit.json'),
              line/'public-trials'/previous):
        need(not f.is_symlink() and not f.exists(),'rejected opinion used for a trial')
    later=gates/(f'i{k+1}-workspace.json')
    folder=line/'review'
    for name in ('REVISE','READY','ABANDON'):
        f=folder/(label+'-'+name)
        need(not f.exists() and not f.is_symlink(),'conflicting decision')
    docs={}
    for name in ('TRIAL','findings.md','request.md'):
        f=folder/(label+'-'+name)
        docs[name]=sha(f)
        need(raw(f).strip() and times[2].timestamp()<=f.stat().st_mtime<times[3].timestamp()+1,
             'opinion outside completed review')
    token='PUBLIC_TRIAL '+previous
    marker=raw(folder/(label+'-TRIAL')).decode()
    findings=raw(folder/(label+'-findings.md')).decode().splitlines()
    need(findings.count(token)==1,'wrong initial opinion')
    standard=[
        'TRIAL','line='+line.name,'round='+label,'archive='+previous,'reviewer=independent',
        'findings=review/'+label+'-findings.md','request=review/'+label+'-request.md','signature='+token
    ]
    if compacted:
        need(len(observations)>2 and len([t for t in findings if t.strip().startswith('PUBLIC_TRIAL')])==1,
             'ambiguous compacted review')
        _compacted_initial_docs(line,label,n,observations,docs,version,previous,marker)
    elif disconnected and marker=='TRIAL\n':
        reason='ValueError station history check FAIL trace-continuity reviewer-r%d unresolved-review-interruption'%n
        handoff=line/'in'/('i%d.txt'%(k+1))
        need(len(observations)==2 and raw(handoff).decode().count('未通过验签 '+reason)==1
             and times[3].timestamp()<=verdict.stat().st_mtime<=handoff.stat().st_mtime
             and [s for s in findings if s.strip().startswith('PUBLIC_TRIAL')]==[token],
             'missing rejected initial handoff')
        _review_writes(line,label,n,observations,docs,initial_correction=True)
    elif marker.splitlines()!=standard:
        _narrative_rejection(line,label,version,previous,n,observations,docs,marker,findings)
    need(later.is_file(),'missing superseding gate')
    follow=json.loads(raw(later))
    need(follow['phase']=='initial' and follow['status']=='PASS' and
         re.fullmatch(r'[0-9a-f]{64}',follow['binding']['archive_sha256']) and
         follow['binding']['archive_sha256']!=previous and follow['version']!=version and
         times[3].timestamp()<=verdict.stat().st_mtime<=later.stat().st_mtime,'initial review not superseded')
    return dict(stage=label,role='reviewer',interruption=n,completed=n+len(observations)-1,streams=observations,
                verdict='REJECTED_TRIAL',records=docs,approves=False,rejected=sha(verdict),
                gate=sha(gate),audit=sha(audit),superseded=sha(later))


_ENGINE_ABORT=('API Error: An error occurred in model serving, error message is: '
               '[Inference engine abort. Finish reason: [UNKNOWN].]')


def _ends_in_engine_abort(path):
    # This is only a parser selector. The complete signed history is checked below.
    with path.open('rb') as stream:
        last=None
        for last in stream:pass
    return bool(last and json.loads(last).get('result')==_ENGINE_ABORT)


def _review_service_part(path,sid,ended,seen):
    """No unfinished action, retry command, synthetic completion or second failure."""
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    fingerprint=sha(path)
    record=inspect(path,sid,history=True)
    need(not record['http'] and record['tools']>0 and not record['retry']
         and record['success']==ended,'unexpected reviewer service outcome')
    pending={};errors=0;count=0;before=last=None
    with path.open('rb') as f:
        for i,row in enumerate(f):
            need(row.endswith(b'\n'),'partial reviewer event')
            before,last=last,json.loads(row)
            kind=last.get('type')
            need(last.get('session_id')==sid and
                 (i==0)==(kind=='system' and last.get('subtype')=='init'),'unbound service session')
            if last.get('is_api_error_message') or last.get('error'):errors+=1
            if kind not in ('assistant','user'):continue
            for b in last['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    key=b['id']
                    need(key not in seen,'reused reviewer request')
                    seen.add(key);pending[key]=b;count+=1
                elif b.get('type')=='tool_result':
                    request=pending.pop(b['tool_use_id'],None)
                    need(request and _closed_tool(b,last,request),'unresolved reviewer action')
    need(not pending and count==record['tools'] and before and last and
         last['type']=='result' and last.get('subtype')=='success' and
         type(last.get('num_turns')) is int and last['num_turns']>0 and
         last.get('api_error_status') is None and sha(path)==fingerprint,'unstable reviewer evidence')
    if ended:
        need(not errors and last.get('terminal_reason')=='completed','reviewer did not complete')
    else:
        msg=before.get('message',{})
        need(errors==1 and last.get('terminal_reason')=='api_error' and last.get('is_error') is True
             and last.get('result')==_ENGINE_ABORT and before.get('type')=='assistant'
             and before.get('is_api_error_message') is True and before.get('error')=='unknown'
             and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',before.get('request_id',''))
             and msg.get('role')=='assistant' and msg.get('model')=='<synthetic>'
             and msg.get('stop_reason')=='stop_sequence'
             and msg.get('content')==[dict(type='text',text=_ENGINE_ABORT)],'unrecognized reviewer abort')
    return count,fingerprint


def _continued_initial(line,label,n,times,observations):
    """The failed part is evidence only. Keep the second native opinion and its disposition separate."""
    gate,prior,archive=_initial_gate(line,label)
    version=gate['version']
    review=line/'review';gates=line/'gates'
    audit=gates/(label+'-audit.json')
    k=int(label[1:])
    need(prior==n-1 and audit.stat().st_mtime<times[0].timestamp()+1,'wrong service review boundary')
    for key in ('READY','REVISE','ABANDON','BLOCKED'):
        f=review/(label+'-'+key)
        need(not f.is_symlink() and not f.exists(),'conflicting service review verdict')
    docs={}
    for key in ('findings.md','request.md','TRIAL'):
        f=review/(label+'-'+key)
        docs[key]=sha(f)
        need(raw(f).strip() and times[2].timestamp()<=f.stat().st_mtime<times[3].timestamp()+1,
             'opinion outside resumed reviewer dispatch')
    findings=review/(label+'-findings.md')
    marker=review/(label+'-TRIAL')
    need(raw(marker)==b'TRIAL\n' and
         [s for s in raw(findings).decode().splitlines() if s.strip().startswith('PUBLIC_TRIAL')]
         ==['PUBLIC_TRIAL '+archive],'wrong resumed reviewer signature')
    _review_writes(line,label,n,observations,{k:v for k,v in docs.items() if k!='TRIAL'})
    rejected=gates/(label+'-rejected.txt')
    receipt=gates/(label+'-permit.json')
    later=line/'in'/('i%d.txt'%(k+1))
    proof=dict(stage=label,role='reviewer',interruption=n,completed=n+1,streams=observations,
               records=docs,approves=False,gate=sha(gates/(label+'-workspace.json')),audit=sha(audit),
               verdict='CLOSED_REVIEWER_ABORT')
    if rejected.exists() or rejected.is_symlink():
        reason=f'ValueError station history check FAIL trace-continuity reviewer-r{n} unresolved-review-interruption'
        need(raw(rejected).decode().splitlines()==['TRIAL rejected',reason] and
             ('未通过验签 '+reason) in raw(later).decode() and
             times[3].timestamp()<=rejected.stat().st_mtime<=later.stat().st_mtime,
             'missing service rejection handoff')
        _later_review_only(line,label,version,archive,n+1)
        proof.update(verdict='REJECTED_TRIAL',rejected=sha(rejected),handoff=sha(later))
    else:
        # A first preapproval still goes through the normal live review and grant code.
        # On every later check demand the native grant and its original station receipt.
        grant=line/'author-trials'/(archive+'.permit.json')
        trial=line/'public-trials'/archive
        if receipt.exists() or receipt.is_symlink():
            issued=json.loads(raw(receipt))
            decision=json.loads(raw(grant))
            need(issued['permit']==decision==dict(task=line.name,version=version,round=k,
                 archive_sha256=archive,intake_sha256=sha(line/'intake.json'),review_sha256=sha(findings),
                 marker_sha256=sha(marker),gate_sha256=proof['gate'],audit_sha256=proof['audit'],
                 session=sha(line/'session.reviewer')) and issued['review']==sha(findings) and
                 issued['reviewer']['n']==n+1 and issued['reviewer']['stream']==observations[1][1],
                 'different resumed review permit')
            need(not trial.is_symlink() and
                 (not trial.exists() or json.loads(raw(trial/'started.json'))['permit']==decision),
                 'different service review trial')
        else:
            need(int(raw(line/'IROUND'))==k and
                 all(not p.exists() and not p.is_symlink() for p in (later,grant,trial)),
                 'unapproved service review')
    return proof


def _sealed_archive(line,label,data):
    version=data['version']
    archive=data['binding']['archive_sha256']
    need(re.fullmatch(r'v[1-9]\d*',version) and re.fullmatch('[a-f0-9]{64}',archive)
         and raw(line/'snap'/label/'VERSION').decode().strip()==version,'wrong sealed version')
    sealed=line/'p19-source'/version
    need(json.loads(raw(sealed/'sealed.json'))==dict(task=line.name,archive=archive,
         receipt=sha(sealed/'build/build.json')) and sha(sealed/'payload/task.tar')==archive,
         'wrong sealed archive')
    return version,archive


def _inline_final_receipt(line,label,stream,expected,version,target):
    """Match a direct, read-only checker reply in a previously refused review."""
    findings=str(line/'review'/(label+'-findings.md'))
    request=str(line/'review'/(label+'-request.md'))
    ready=str(line/'review'/(label+'-READY'))
    cmd='p19 check-review '+version+'; echo "rc=$?"'
    prefix='L='+str(line)+'\n'+"""printf 'READY\\n' > "$L/review/"""+label+'-READY"\n'
    footer='\n'+json.dumps(target,indent=2)+'\nrc=0'
    order=[];pending={}
    for data in raw(stream).splitlines():
        event=json.loads(data)
        if event.get('type') not in ('assistant','user'):continue
        for b in event['message']['content']:
            if not isinstance(b,dict):continue
            if b.get('type')=='tool_use':
                args=b['input']
                if b.get('name')=='Write' and args.get('file_path') in (findings,request):
                    kind=args['file_path']
                elif b.get('name')=='Bash' and args.get('command')==cmd:
                    kind='checker'
                elif b.get('name')=='Bash' and args.get('command','').startswith(prefix):
                    kind='marker'
                else:continue
                need(event['type']=='assistant' and not pending,'overlapping receipt')
                pending[b['id']]=kind
            if b.get('type')!='tool_result' or b['tool_use_id'] not in pending:continue
            kind=pending.pop(b['tool_use_id'])
            order.append(kind)
            if kind in (findings,request):continue  # Bound by _review_writes.
            result=event.get('tool_use_result')
            need(event['type']=='user' and b.get('is_error',False) is False and
                 type(result) is dict and result.get('interrupted') is False and
                 not result.get('backgroundTaskId') and result.get('stderr')=='' and
                 isinstance(b.get('content'),str) and b['content']==result.get('stdout'),
                 'unconfirmed direct check')
            out=b['content']
            if kind=='checker':
                need(('\n'+out).endswith(footer) and out.count('"draft":')==1,
                     'different inline checker receipt')
            else:
                need(any(row==ready or re.fullmatch(r'[0-9]+ '+re.escape(ready),row)
                         for row in out.splitlines()),'unconfirmed final marker')
    need(not pending and order==[findings,'checker',request,'marker'] and sha(stream)==expected,
         'missing or reordered checker receipts')
    return expected


def _recorded_review_receipt(line,label,stream,expected,times,version,target):
    """Match the reviewer's saved output to the foreground checker and its exact response."""
    folder=line/'review'
    filename=label+'-check-review.log'
    path=folder/'ws'/filename
    log=raw(path)
    text=log.decode()
    need(text.endswith('\n'+json.dumps(target,indent=2)+'\n') and
         text.count('"draft":')==1 and not text.startswith('rc='),
         'wrong saved checker footer')
    cmd=('"$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" check-review '+version+
         ' </dev/null > '+filename+' 2>&1; rc=$?; echo "rc=$rc"; cat '+filename)
    files={str(folder/(label+'-'+part)):part for part in ('findings.md','request.md','READY')}
    when=[times[2].timestamp()]+[f.stat().st_mtime for f in (
        folder/(label+'-findings.md'),folder/(label+'-request.md'),path,folder/(label+'-READY'))]
    need(when==sorted(when) and when[-1]<times[3].timestamp()+1,'misdated saved checker')
    order=[];pending={}
    for data in raw(stream).splitlines():
        event=json.loads(data)
        if event.get('type') not in ('assistant','user'):continue
        for b in event['message']['content']:
            if not isinstance(b,dict):continue
            if b.get('type')=='tool_use':
                args=b['input']
                if b.get('name') in ('Write','Edit') and args.get('file_path') in files:
                    kind=files[args['file_path']]
                    if b['name']=='Edit':kind='edit'
                elif b.get('name')=='Bash' and args.get('command')==cmd:
                    kind='checker'
                else:continue
                need(event['type']=='assistant' and not pending,'overlapping saved checker actions')
                pending[b['id']]=kind
            if b.get('type')!='tool_result' or b['tool_use_id'] not in pending:continue
            kind=pending.pop(b['tool_use_id']);order.append(kind)
            if kind!='checker':continue  # _review_writes verifies all writes and edits.
            result=event.get('tool_use_result')
            need(event['type']=='user' and b.get('is_error',False) is False and
                 type(result) is dict and result.get('interrupted') is False and
                 not result.get('backgroundTaskId') and result.get('stderr')=='' and
                 result.get('stdout')==b.get('content')=='rc=0\n'+text[:-1],
                 'incomplete saved checker response')
    need(not pending and order[:2]==['findings.md','request.md'] and
         order[-2:]==['checker','READY'] and order[2:-2] in ([],['edit'],['edit','edit']) and
         sha(stream)==expected and raw(path)==log,'missing or reordered saved checker')
    return sha(path)


def _sealed_marker_command(line,label,previous,ready):
    """The historical foreground command. Match text only. Never invoke a shell."""
    return (
        f'LINE={line}; echo "=== {previous}-TRIAL ==="; cat "$LINE/review/{previous}-TRIAL"; '
        f'echo "=== create {label}-READY ==="; '
        f"printf '{ready.rstrip()}\\n' > \"$LINE/review/{label}-READY\"; "
        'echo "=== review dir ==="; ls -la "$LINE/review"; echo "=== mtimes ==="; '
        f"stat -c '%y %s %n' \"$LINE/gates/{label}-audit.json\" "
        f'"$LINE/review/{label}-findings.md" "$LINE/review/{label}-request.md" '
        f'"$LINE/review/{label}-READY"; echo "=== sha ==="; '
        f'sha256sum "$LINE/review/{label}-findings.md" "$LINE/review/{label}-request.md" '
        f'"$LINE/review/{label}-READY"; echo "=== markers ==="; '
        f'find "$LINE/review" -maxdepth 1 -name \'{label}-*\' -printf \'%f\\n\' | sort; '
        'echo "=== signature/case lines check ==="; '
        f'grep -c \'^PUBLIC_REVIEWER_ALIGNED \' "$LINE/review/{label}-findings.md"; '
        f'grep -c \'^CASE_REVIEW \' "$LINE/review/{label}-findings.md"'
    )


def _sealed_marker_record(line,label,previous,docs,count,out):
    base=line/'review'
    header=(f'=== {previous}-TRIAL ===\n'+raw(base/(previous+'-TRIAL')).decode()+
            f'=== create {label}-READY ===\n=== review dir ===\n')
    need(out.startswith(header) and out.count('=== mtimes ===\n')==1
         and out.count('=== sha ===\n')==1,'missing sealed marker context')
    listing,_,record=out[len(header):].partition('=== mtimes ===\n')
    need(re.fullmatch(r'total [0-9]+\n(?:[d-][rwx-]{9} [^\n]+\n)+',listing),
         'bad review directory receipt')
    stats,_,tail=record.partition('=== sha ===\n')
    paths=[base/(label+'-'+part) for part in ('findings.md','request.md','READY')]
    values=stats.splitlines()
    need(len(values)==4,'missing recorded review times')
    for path,row in zip([line/'gates'/(label+'-audit.json'),*paths],values):
        detail=path.stat()
        ns=detail.st_mtime_ns
        offset=re.match(r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{9} ([+-]\d{4}) ',row)
        need(offset,'invalid recorded review time')
        zone=datetime.datetime.strptime(offset[1],'%z').tzinfo
        ts=datetime.datetime.fromtimestamp(ns//10**9,zone).strftime('%Y-%m-%d %H:%M:%S')
        need(row==f'{ts}.{ns%10**9:09d} {offset[1]} {detail.st_size} {path}',
             'changed recorded review time or size')
    hashes=''.join(docs[path.name[len(label)+1:]]+'  '+str(path)+'\n' for path in paths)
    names=''.join(p.name+'\n' for p in sorted(paths))
    need(tail==hashes+'=== markers ===\n'+names+
         '=== signature/case lines check ===\n1\n'+str(count),'wrong sealed marker digest or count')


def _sealed_checker_receipt(line,label,stream,expected,docs,version,target,ready,count):
    """A closed, already refused opinion with a direct check and printed digests."""
    need(re.fullmatch(r'i[1-9]\d*',label) and int(label[1:])>1
         and re.fullmatch(r'/[A-Za-z0-9_./-]+',str(line)) and line.resolve()==line,
         'wrong sealed review path')
    previous='i'+str(int(label[1:])-1)
    check=(f'LINE={line}; cd "$LINE/work" && "$LOOM_PY" -IB '
           f'"$LOOM_CORE/../tools/p19_author.py" check-review {version}; echo "check-review rc=$?"')
    marker=_sealed_marker_command(line,label,previous,ready)
    actions=[('Write',str(line/'review'/(label+'-'+part))) for part in ('findings.md','request.md')]
    actions.extend([('Bash',check),('Bash',marker)])
    complete=0
    pending=None
    seen=set()
    for data in raw(stream).splitlines():
        event=json.loads(data)
        if event.get('type') not in ('assistant','user'):continue
        for b in event['message']['content']:
            if not isinstance(b,dict):continue
            if b.get('type')=='tool_use':
                args=b['input']
                need(event['type']=='assistant' and pending is None and b['id'] not in seen
                     and b['id'] and complete<len(actions),'ambiguous sealed review')
                tool,value=actions[complete]
                need(b['name']==tool and (args.get('file_path')==value if tool=='Write' else
                     set(args)=={'command','description'} and args['command']==value),
                     'unexpected sealed review action')
                pending=b['id'];seen.add(pending)
            if b.get('type')!='tool_result':continue
            need(event['type']=='user' and pending and b['tool_use_id']==pending
                 and b.get('is_error',False) is False,'unmatched sealed review reply')
            pending=None
            complete+=1
            if complete<=2:continue  # The caller binds both Write receipts and contents.
            result=event.get('tool_use_result')
            stderr='\nShell cwd was reset to '+str(line/'review/ws') if complete==3 else ''
            need(type(result) is dict and result.get('interrupted') is False
                 and not result.get('backgroundTaskId') and result.get('stderr')==stderr
                 and isinstance(result.get('stdout'),str)
                 and b['content']==result['stdout']+stderr,'invalid sealed checker result')
            out=result['stdout']
            if complete==3:
                footer='\n'+json.dumps(target,indent=2)+'\ncheck-review rc=0'
                need(out.endswith(footer) and out.count('"draft":')==1
                     and out.count('check-review rc=')==1,'wrong sealed checker response')
            else:
                _sealed_marker_record(line,label,previous,docs,count,out)
    need(pending is None and complete==4 and sha(stream)==expected
         and all(sha(line/'review'/(label+'-'+p))==h for p,h in docs.items()),
         'incomplete sealed review')
    return expected


def _generated_review_receipt(line,label,n,observations,times,docs,version,result,target,case_count,structured):
    """Recognize a rejected review built by a saved script. Never run it.

    Require the corresponding creation, exact script, generated file hashes,
    direct checker response and original marker in the same completed segment.
    In particular the checker itself is not a signature.
    """
    review=line/'review';stream=line/f'rounds/reviewer-r{n+len(observations)-1}.jsonl'
    name=(label+'-build-findings.py' if structured else 'make_'+label+'_findings.py')
    script=review/'ws'/name
    findings=review/(label+'-findings.md');request=review/(label+'-request.md')
    marker=review/(label+'-READY')
    need(times[2].timestamp()<=script.stat().st_mtime<times[3].timestamp()+1,
         'generation script outside reviewer dispatch')
    script_digest=sha(script)
    direct={'READY':docs['READY']}
    if not structured:direct['request.md']=docs['request.md']
    _review_writes(line,label,n,observations,direct,script=script,script_digest=script_digest)
    entry='"$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" check-review '+version
    cd='cd '+str(line)
    actions={entry:'checker','"$LOOM_PY" -IB '+name:'generated'}
    expected=['source','generated','request','checker','marker']
    if structured:
        hashes=' '.join('review/'+label+'-'+k for k in ('findings.md','request.md','READY'))
        prefix=cd+" && ls -la --time-style=full-iso review/"+label+"-* && echo '---' && sha256sum "
        suffix=(" && echo '---' && cat STATE && echo '---' && grep -c '^PUBLIC_REVIEWER_ALIGNED ' review/"
                +label+"-findings.md && grep -c '^CASE_REVIEW ' review/"+label+"-findings.md")
        actions={cd+'/review && '+entry:'checker',cd+' && python3 -I -B review/ws/'+name:'generated',
                 prefix+hashes+suffix:'hashes'}
        expected=['source','generated','checker','marker','hashes']
    pending={};order=[];checked={}
    paths={str(script):'source',str(marker):'marker',str(request):'request',str(findings):'findings'}
    err='\nShell cwd was reset to '+str(review/'ws') if structured else ''
    for data in raw(stream).splitlines():
        event=json.loads(data)
        if event.get('type') not in ('assistant','user'):continue
        for b in event['message']['content']:
            if not isinstance(b,dict):continue
            if b.get('type')=='tool_use':
                args=b['input'];tool=b['name']
                kind=(actions.get(args.get('command')) if tool=='Bash' else
                      paths.get(args.get('file_path')) if tool in ('Write','Edit') else None)
                if kind is None:continue
                need(event['type']=='assistant' and not pending and not args.get('run_in_background'),
                     'overlapping generated review')
                pending[b['id']]=kind
            if b.get('type')!='tool_result' or b['tool_use_id'] not in pending:continue
            kind=pending.pop(b['tool_use_id'])
            if kind=='source' and order==['source']:continue  # Edit bound to its original file.
            order.append(kind)
            if kind in paths.values():continue
            reply=event.get('tool_use_result')
            need(event['type']=='user' and b.get('is_error',False) is False and
                 type(reply) is dict and reply.get('interrupted') is False and
                 not reply.get('backgroundTaskId') and reply.get('stderr')==err and
                 type(reply.get('stdout')) is str and b.get('content')==reply['stdout']+err,
                 'unconfirmed generation command')
            checked[kind]=reply['stdout']
    need(not pending and order==expected and sha(stream)==observations[-1][1],
         'missing ordered review receipts')
    if structured:
        message=(f"rows: {case_count} ids: {result['tests']}\n"
                 f"findings sha256: {docs['findings.md']} bytes: {len(raw(findings))}\n"
                 f"request sha256: {docs['request.md']} bytes: {len(raw(request))}\nvalidation: OK")
        sums='\n'.join(docs[k]+'  review/'+label+'-'+k for k in ('findings.md','request.md','READY'))
        need(checked['hashes'].split('\n---\n')[1:2]==[sums] and
             checked['hashes'].endswith('\n---\n1\n'+str(case_count)),'wrong review checksum receipt')
    else:
        message=(f"WROTE {findings} bytes {len(raw(findings))} sha256 {docs['findings.md']}\n"
                 f"COVERAGE {case_count} INDEPENDENT_FROM_AUTHOR True")
    out=checked['checker']
    need(checked['generated']==message and out.endswith('\n'+json.dumps(target,indent=2)) and
         out.count('"draft":')==1 and result['archive_sha256'] in out and
         sha(script)==script_digest and all(sha(review/(label+'-'+k))==v for k,v in docs.items()),
         'unmatched generated review evidence')
    return hashlib.sha256(out.encode()).hexdigest()


def _rejected_final_receipt(line,label,n,times,observations,docs,version,result):
    """Bind the final checker's read-only receipt to a historical, refused opinion."""
    stream=line/f'rounds/reviewer-r{n+len(observations)-1}.jsonl'
    review=line/'review'
    ready=raw(review/(label+'-READY')).decode()
    tests=result['tests']
    rows=result['test_results']
    need(type(tests) is int and tests>0 and isinstance(rows,list) and len(rows)==tests,
         'missing signed trial tests')
    expected=[(r['name'],r['status']) for r in rows]
    cases=[json.loads(r[12:]) for r in raw(review/(label+'-findings.md')).decode().splitlines()
           if r.startswith('CASE_REVIEW ')]
    checked=[(name,r['status']) for r in cases for name in r['tests']]
    need(len({name for name,_ in expected})==tests and sorted(checked)==sorted(expected),
         'different refused case coverage')
    target=dict(draft=label+'-findings.md',sha256=docs['findings.md'],tests=tests,
                coverage='complete',approval=False)
    compact='READY '+line.name+' '+version+' '+result['archive_sha256']+' '+result['verify_sha256']+'\n'
    structured=ready.startswith('READY '+label+' reviewer '+line.name+'\n')
    if (ready==compact or structured) and len(observations)==2:
        if structured:
            controls=json.loads(raw(line/'public-trials'/result['archive_sha256']/'controls.json'))
            need(len(controls)==2 and all(re.fullmatch('[a-z][a-z0-9_-]*',key) and
                 entry['agent']==key and entry['archive_sha256']==result['archive_sha256'] and
                 entry['tests']==tests and type(entry['passed']) is int and
                 0<=entry['passed']<=tests and entry['failed']==tests-entry['passed']
                 for key,entry in controls.items()),'unbound review baselines')
            first,second=sorted(controls,key=lambda k:controls[k]['passed'],reverse=True)
            expected=(f"READY {label} reviewer {line.name}\nversion: {version}\n"
                      f"archive: {result['archive_sha256']}\nverify: {result['verify_sha256']}\n"
                      f"verdict: READY (final review passed; {first} {tests}/{tests}, "
                      f"{second} {controls[second]['passed']}/{tests}, solve {tests}/{tests}, replay {tests}/{tests}; "
                      "independent per-case alignment complete)\n"
                      f"evidence: review/{label}-findings.md, review/{label}-request.md, "
                      f"public-trials/{result['archive_sha256']}/, snap/{label}/{label}-alignment.md\n")
            need(ready==expected and result['passed']==tests==controls[first]['passed']
                 and controls[second]['passed']<tests,'different generated marker')
        return _generated_review_receipt(line,label,n,observations,times,docs,version,result,target,len(cases),structured)
    if len(observations)==2 and ready=='READY '+version+' '+result['archive_sha256']+' '+result['verify_sha256']+'\n':
        _review_writes(line,label,n,observations,{k:docs[k] for k in ('findings.md','request.md')},
                       final_request=True)
        return _sealed_checker_receipt(line,label,stream,observations[-1][1],docs,version,target,
                                       ready,len(cases))
    if len(observations)>2 and ready=='READY '+label+' '+version+' '+result['archive_sha256']+' '+result['verify_sha256']+'\n':
        _review_writes(line,label,n,observations,docs,final_request=True)
        return _recorded_review_receipt(line,label,stream,observations[-1][1],times,version,target)
    if ready=='READY\n':
        _review_writes(line,label,n,observations,{k:docs[k] for k in ('findings.md','request.md')},
                       final_request=True)
        return _inline_final_receipt(line,label,stream,observations[-1][1],version,target)
    need(ready.startswith('READY\n\n') and len(ready)<=16384 and '\x00' not in ready and
         re.findall(r'[0-9a-f]{64}',ready)==[result['archive_sha256'],result['verify_sha256']] and
         not re.search(r'(?m)^\s*(TRIAL|READY|REVISE|BLOCKED|ABANDON|PUBLIC_\w+)\b',ready[6:]),
         'unconfirmed refused verdict')
    _review_writes(line,label,n,observations,{k:docs[k] for k in ('READY','request.md')},
                   final_request=True)
    # No review code runs here. Confirm the already completed check against its log.
    subpath='review/ws/'+label+'-logs/check_review.log'
    path=line/subpath
    log=raw(path).decode()
    need(times[2].timestamp()<=path.stat().st_mtime<times[3].timestamp()+1,
         'late checker receipt')
    footer=json.dumps(target,indent=2)
    need(log.rstrip().endswith(footer) and sha(review/(label+'-findings.md'))==docs['findings.md'],
         'different checker findings')
    stdout='\n'.join(log.splitlines()[-12:])+'\ncheck-review exit=0'
    cmd=('cd "$LINE_DIR/work" && "$LOOM_PY" -IB "$LOOM_CORE/../tools/p19_author.py" check-review '+version+
         ' > "$LINE_DIR/'+subpath+'" 2>&1; rc=$?; tail -n 12 "$LINE_DIR/'+subpath+
         '"; echo "check-review exit=$rc"; exit $rc')
    ids=set();confirmed=[]
    for data in raw(stream).splitlines():
        event=json.loads(data)
        if event.get('type') not in ('assistant','user'):continue
        for b in event['message']['content']:
            if not isinstance(b,dict):continue
            if (event['type']=='assistant' and b.get('type')=='tool_use' and b.get('name')=='Bash'
                    and b['input'].get('command')==cmd):
                ids.add(b['id'])
            if b.get('type')=='tool_result' and b.get('tool_use_id') in ids:
                receipt=event.get('tool_use_result')
                need(event['type']=='user' and b.get('is_error',False) is False and
                     type(receipt) is dict and receipt.get('interrupted') is False and
                     not receipt.get('backgroundTaskId') and not receipt.get('stderr') and
                     b.get('content')==receipt.get('stdout'),'unproven checker command')
                confirmed.append(receipt['stdout'])
                ids.remove(b['tool_use_id'])
    need(not ids and confirmed and confirmed[-1]==stdout and
         sha(stream)==observations[-1][1] and raw(path)==log.encode(),'different checker receipt')
    return sha(path)


def _rejected_final(line,label,n,times,observations,*,after_disconnect=False):
    """Retire a refused final opinion only after its rejection reached the next round.

    This is deliberately separate from consent to run or publish. The later
    reviewer must sign through the live gate, even for an unchanged archive.
    """
    k=int(label[1:])
    gates=line/'gates'
    verdict=gates/(label+'-rejected.txt')
    later=line/'in'/('i%d.txt'%(k+1))
    refusal=f'ValueError station history check FAIL trace-continuity reviewer-r{n} unresolved-review-interruption'
    need(raw(verdict).decode().splitlines()==['READY rejected',refusal] and
         raw(later).decode().count('未通过验签 '+refusal)==1 and
         times[3].timestamp()<=verdict.stat().st_mtime<=later.stat().st_mtime,
         'missing final rejection handoff')
    gate=gates/(label+'-workspace.json')
    audit=gates/(label+'-audit.json')
    snap=line/'snap'/label
    record=json.loads(raw(gate))
    service=json.loads(raw(audit))
    need(service['gate']==sha(gate) and type(service['reviewer_prior']) is int
         and service['reviewer_prior']==n-1 and audit.stat().st_mtime<times[0].timestamp()+1
         and record['status']=='PASS' and record['phase']=='final'
         and record['report']==sha(snap/(label+'-report.md')),'wrong rejected final boundary')
    version,archive=_sealed_archive(line,label,record)
    trial=line/'public-trials'/archive
    feedback=trial/'feedback.json'
    result=record['feedback']
    need(json.loads(raw(feedback))==result and result['task']==line.name and result['valid'] is True
         and result['version']==version and result['archive_sha256']==archive
         and sha(trial/'controls.json')==result['controls_sha256']
         and result['trial'] and result['replay'] and result['trial']!=result['replay']
         and json.loads(raw(trial/'finished.json'))['feedback_sha256']==sha(feedback)
         and re.fullmatch('[a-f0-9]{64}',result['verify_sha256']),'different rejected final trial')
    review=line/'review'
    conflicts=[review/(label+'-'+m) for m in ('TRIAL','REVISE','ABANDON','BLOCKED')]
    for f in conflicts+[gates/(label+'-permit.json')]:
        need(not f.exists() and not f.is_symlink(),'conflicting final opinion')
    docs={}
    generated=not after_disconnect and raw(review/(label+'-READY')).startswith(
        ('READY '+label+' reviewer '+line.name+'\n').encode())
    for key,part in [('findings.md',2 if after_disconnect or generated else 0),('request.md',2),('READY',2)]:
        path=review/(label+'-'+key)
        docs[key]=sha(path)
        need(raw(path).strip() and times[part].timestamp()<=path.stat().st_mtime<times[part+1].timestamp()+1,
             'final opinion outside reviewer dispatch')
    extra={}
    if after_disconnect or generated:
        extra['checker']=_rejected_final_receipt(line,label,n,times,observations,docs,version,result)
    else:
        need(raw(review/(label+'-READY'))==b'READY\n','wrong refused verdict')
        _review_writes(line,label,n,observations,{k:v for k,v in docs.items()if k!='READY'},split_final=True)
    for role,base,file in [('REVIEWER',review,'findings.md'),('AUTHOR',snap,'alignment.md')]:
        rows=raw(base/(label+'-'+file)).decode().splitlines()
        need([s for s in rows if s.strip().startswith('PUBLIC_')]==[
            'PUBLIC_'+role+'_ALIGNED '+archive+' '+result['verify_sha256']],'different final alignment')
    return dict(stage=label,role='reviewer',interruption=n,completed=n+len(observations)-1,streams=observations,
                records=docs,approves=False,gate=sha(gate),audit=sha(audit),feedback=sha(feedback),
                verdict='REJECTED_FINAL',rejected=sha(verdict),handoff=sha(later),**extra)


def _held_changes(line,label,first,streams,times,*,check=None):
    """Match the whole file history in order, never reapply an interrupted edit."""
    root=line/'review'
    notes={root/(label+'-'+suffix) for suffix in ('findings.md','request.md')}
    advisory=root/'COORD-NOTE.md'
    marker=root/(label+'-BLOCKED')
    checked=False
    contents={}
    changed={}
    pending={}
    for offset,(_,digest) in enumerate(streams):
        path=line/f'rounds/reviewer-r{first+offset}.jsonl'
        need(sha(path)==digest,'changed held stream')
        for data in raw(path).splitlines():
            event=json.loads(data)
            if event.get('type')=='result':
                need(event.get('permission_denials',[])==[],'unresolved tool refusal')
            if event.get('type') not in ('assistant','user'):continue
            for b in event['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    action=b['name']
                    need(action in ('Read','Bash','Write','Edit') and event['type']=='assistant',
                         'unrecognized held audit operation')
                    if action=='Read':continue
                    if action=='Bash':
                        # A final audit may render a draft via a local helper. The
                        # official, foreground check must attest its exact bytes.
                        if check and re.fullmatch(r'"/[A-Za-z0-9._/-]+/python" -IB "/[A-Za-z0-9._/-]+/p19_author\.py" '
                                r'check-review '+re.escape(check['version'])+r'; echo "RC=\$\?"',
                                b['input'].get('command','')):
                            need(not pending and not checked and offset==len(streams)-1
                                 and marker not in contents,'overlapping or misplaced checker')
                            pending[b['id']]=(root/(label+'-findings.md'),'check',None)
                        continue
                    args=b['input']
                    dest=Path(args['file_path'])
                    rel=dest.relative_to(root).as_posix()
                    probe=re.fullmatch(r'ws/(?:'+label+r'/[A-Za-z0-9_-]+/|'+label+
                                       r'[_-]|validate_'+label+r'_)[A-Za-z0-9_-]+\.(?:py|sh)',rel)
                    generated=check and rel=='ws/'+label+'-probe/make_'+label+'_findings.py'
                    need(not pending and str(dest)==args['file_path'] and
                         (probe or dest in notes or dest==advisory or generated or (check and dest==marker)) and
                         (offset==len(streams)-1 or probe or dest.name==label+'-findings.md'),
                         'unscoped or concurrent held review write')
                    pending[b['id']]=(dest,action,args)
                if b.get('type')!='tool_result' or b['tool_use_id'] not in pending:continue
                dest,action,args=pending.pop(b['tool_use_id'])
                result=event.get('tool_use_result')
                if action=='check':
                    body=raw(dest)
                    target=dict(draft=dest.name,sha256=sha(dest),tests=check['tests'],
                                coverage='complete',approval=False)
                    footer='\n'+json.dumps(target,indent=2)+'\nRC=0'
                    output=b.get('content')
                    need(event['type']=='user' and b.get('is_error',False) is False
                         and type(result) is dict and result.get('interrupted') is False
                         and not result.get('backgroundTaskId') and result.get('stderr')==''
                         and type(output) is str and output==result.get('stdout')
                         and ('\n'+output).endswith(footer) and output.count('"draft":')==1
                         and sha(dest)==hashlib.sha256(body).hexdigest(),
                         'unconfirmed held checker response')
                    if dest not in contents:
                        helper=root/'ws'/(label+'-probe')/('make_'+label+'_findings.py')
                        need(helper in contents and root/(label+'-request.md') in contents,
                             'missing renderer or request')
                        contents[dest]=body.decode()
                        changed[dest]=offset
                    else:need(contents[dest]==body.decode(),'different checked findings')
                    checked=True
                    continue
                need(event['type']=='user' and b.get('is_error',False) is False and
                     type(result) is dict and result.get('filePath')==str(dest) and
                     result.get('userModified') is False,'unbound held receipt')
                need(not checked or dest not in notes,'review changed after recorded check')
                if action=='Write':
                    text=args['content']
                    need(dest not in contents and set(args)=={'file_path','content'} and
                         type(text) is str and text.strip() and result.get('content')==text
                         and result.get('type')=='create','unproven held creation')
                    _review_write_result(result,dest,b)
                else:
                    before=contents.get(dest)
                    old=args['old_string'];new=args['new_string']
                    need(before and set(args)=={'file_path','old_string','new_string','replace_all'}
                         and args['replace_all'] is False and old and old!=new and before.count(old)==1
                         and result.get('originalFile')==before and result.get('oldString')==old
                         and result.get('newString')==new and result.get('replaceAll') is False
                         and type(result.get('structuredPatch')) is list and result['structuredPatch']
                         and b['content'].startswith('The file '+str(dest)+' has been updated successfully.'),
                         'unbound held correction')
                    text=before.replace(old,new,1)
                contents[dest]=text
                changed[dest]=offset
        need(not pending and sha(path)==digest,'unfinished held write')
    need(notes<=contents.keys() and (marker not in contents or checked),'incomplete held review documents')
    for f,text in contents.items():
        # This shared advisory is rotated by the operator. Its receipt is
        # checked above, but it never represents a verdict or a signature.
        if f==advisory:continue
        pos=2*changed[f]
        need(raw(f)==text.encode() and times[pos].timestamp()<=f.stat().st_mtime<times[pos+1].timestamp()+1,
             'held receipt differs from file')
    return {f:sha(f) for f in contents if f!=advisory}


def _held_audit(line,n,sid):
    """Recognize only a closed audit followed by a documented operator hold.

    The initial opinion was refused before any trial, or a separately
    permitted trial preceded a final BLOCKED decision. Neither can sign.
    """
    binding=line/'in'/f'with-inbox-reviewer-r{n}.binding.json'
    name=json.loads(raw(binding))['original']
    if not re.fullmatch(r'audit-i[1-9]\d*\.txt',name):return
    label=Path(name).stem[6:]
    review=line/'review';gates=line/'gates'
    later='i'+str(int(label[1:])+1)
    final=(review/(label+'-BLOCKED')).is_file()
    if not final and not ((review/(later+'-BLOCKED')).is_file() and
                          (review/(label+'-TRIAL')).is_file()):return
    blocked=label if final else later
    observed={}
    def watch(f):
        observed.setdefault(f,sha(f))
        return observed[f]
    def absent(f):
        need(not f.is_symlink() and not f.exists(),'conflicting held decision')
    def gate_for(stage,phase):
        gate=gates/(stage+'-workspace.json')
        audit=gates/(stage+'-audit.json')
        info=json.loads(raw(audit))
        data=json.loads(raw(gate))
        watch(audit)
        need(info['gate']==watch(gate) and type(info['reviewer_prior']) is int
             and data['phase']==phase and data['status']=='PASS'
             and data['report']==watch(line/'snap'/stage/(stage+'-report.md')),'unbound held workspace')
        return info['reviewer_prior'],data,_sealed_archive(line,stage,data)
    prior,data,(version,archive)=gate_for(label,'final' if final else 'initial')
    first=prior+1
    need(first>0 and first<=n,'wrong held audit boundary')
    # The same failed compaction can repeat before any tool is called.
    # Derive the number from the bound role records. Each empty dispatch
    # must pass the existing summary-only validator, including all events.
    active=first+int(final)
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    start,parts=_summary_window(line,active,sid,inspect,True,role='reviewer')
    sequence=((1,) if final else ())+parts
    need(start==active and n<first+len(sequence)-1,'wrong held summary boundary')
    pointer=line/'session.reviewer'
    other=line/'session.author'
    watch(other);watch(pointer)
    need(raw(other).strip() and raw(other).decode().strip()!=sid and raw(pointer).decode().strip()==sid,'missing held identities')
    records=[];streams=[];seen=set();times=[];inputs=set()
    for offset,rc in enumerate(sequence):
        number=first+offset
        key='reviewer-r'+str(number)
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        stream=line/'rounds'/(key+'.jsonl')
        link=prompt.with_suffix('.binding.json')
        src=prompt.with_suffix('.source')
        note=json.loads(raw(link))
        watch(link)
        need(note['original']==name and note.get('source')==src.name
             and note['original_sha256']==watch(src)==watch(line/'in'/name),'changed held review input')
        row=dict(role='reviewer',n=number,rc=rc,stage=label,prompt=watch(prompt),stream=watch(stream),
                 meta=watch(stream.with_suffix('.meta')),session=watch(pointer))
        count=len(seen)
        gateway=final and offset==0
        idle=bool(rc and number>active)
        summary=None if gateway else ('idle' if idle else 'active')
        bound,when=_transport_bound(line,row,sid,seen,gateway=gateway,disconnect=not gateway,
                                    summary=summary,held=not (gateway or idle))
        need((len(seen)==count)==idle,'unexpected activity in held review')
        streams.append((len(seen)-count,row['stream']))
        times.extend(when);records.append(row);inputs.add(bound)
    audit=gates/(label+'-audit.json')
    gate=gates/(label+'-workspace.json')
    need(len(inputs)==1 and times==sorted(times) and audit.stat().st_mtime<times[0].timestamp()+1,
         'overlapping or unfrozen held review')
    check=dict(version=version,tests=data['feedback'].get('tests')) if final else None
    changes=_held_changes(line,label,first,streams,times,check=check)
    observed.update(changes)
    marker=review/(blocked+'-BLOCKED')
    docs={suffix:watch(review/(label+'-'+suffix)) for suffix in ('request.md','findings.md')}
    docs['BLOCKED']=watch(marker)
    for suffix in ('TRIAL','READY','REVISE','ABANDON'):absent(review/(blocked+'-'+suffix))
    absent(gates/(blocked+'-permit.json'))
    absent(gates/(blocked+'-rejected.txt'))
    def signatures(path):
        return [s for s in raw(path).decode().splitlines() if s.strip().startswith('PUBLIC_')]
    findings=review/(label+'-findings.md')
    if not final:
        trial=review/(label+'-TRIAL')
        docs['TRIAL']=watch(trial)
        for suffix in ('READY','BLOCKED','REVISE','ABANDON'):absent(review/(label+'-'+suffix))
        absent(gates/(label+'-permit.json'))
        rejected=gates/(label+'-rejected.txt')
        docs['rejected']=watch(rejected)
        why=f'trace-continuity reviewer-r{first} unresolved-review-interruption'
        now,_,current=gate_for(later,'initial')
        next_audit=gates/(later+'-audit.json')
        token='PUBLIC_TRIAL '+archive
        need(now==first+len(sequence)-1 and current==(version,archive)
             and raw(rejected).decode().splitlines()==['TRIAL rejected','ValueError station history check FAIL '+why]
             and times[-2].timestamp()<=trial.stat().st_mtime<times[-1].timestamp()+1
             and times[-1].timestamp()<=rejected.stat().st_mtime<=next_audit.stat().st_mtime<=marker.stat().st_mtime
             and raw(trial).decode().splitlines()[0]==label+'-TRIAL'
             and raw(marker).decode().splitlines()[0]==later+'-BLOCKED' and why in raw(marker).decode()
             and signatures(findings)==[token] and signatures(review/(later+'-findings.md'))==[token],
             'undocumented initial hold')
        for k in ('findings.md','request.md'):watch(review/(later+'-'+k))
        _later_review_only(line,later,version,archive,now+1)
    else:
        trial=line/'public-trials'/archive
        feedback=trial/'feedback.json'
        result=data['feedback']
        docs['feedback']=watch(feedback)
        need(json.loads(raw(feedback))==result and result['task']==line.name and result['valid'] is True
             and result['version']==version and result['archive_sha256']==archive
             and watch(trial/'controls.json')==result['controls_sha256']
             and result['trial'] and result['replay'] and result['trial']!=result['replay']
             and json.loads(raw(trial/'finished.json'))['feedback_sha256']==watch(feedback)
             and re.fullmatch('[a-f0-9]{64}',result['verify_sha256']),'unbound held trial')
        for path in (trial/'started.json',trial/'finished.json',line/'author-trials'/(archive+'.permit.json')):
            watch(path)
        grant=json.loads(raw(line/'author-trials'/(archive+'.permit.json')))
        num=grant['round']
        need(type(num) is int and 0<num<int(label[1:]),'wrong earlier permit')
        old='i'+str(num)
        _,_,identity=gate_for(old,'initial')
        watch(gates/(old+'-permit.json'))
        proof=json.loads(raw(gates/(old+'-permit.json')))
        absent(gates/(old+'-rejected.txt'))
        need(identity==(version,archive) and grant==json.loads(raw(trial/'started.json'))['permit']==proof['permit']
             and grant==dict(task=line.name,version=version,round=num,archive_sha256=archive,
                 intake_sha256=watch(line/'intake.json'),review_sha256=watch(review/(old+'-findings.md')),
                 marker_sha256=watch(review/(old+'-TRIAL')),gate_sha256=watch(gates/(old+'-workspace.json')),
                 audit_sha256=watch(gates/(old+'-audit.json')),session=watch(pointer)),
             'held trial without independent permit')
        marker_text=raw(marker).decode()
        typed=marker_text.split()[:3]==['BLOCKED',line.name,archive]
        written=(marker in changes and type(check['tests']) is int and check['tests']>0 and
                 re.fullmatch(r'BLOCKED\nreviewer='+re.escape(line.name)+r'-[a-z0-9_-]+-'+label+
                              r'\nreason=[^\r\n]+\n?',marker_text))
        need((typed or written) and times[-2].timestamp()<=marker.stat().st_mtime<times[-1].timestamp()+1,
             'unbound final hold')
        for role,doc in [('REVIEWER',findings),('AUTHOR',line/'snap'/label/(label+'-alignment.md'))]:
            watch(doc)
            need(signatures(doc)==['PUBLIC_'+role+'_ALIGNED '+archive+' '+result['verify_sha256']],
                 'different held alignment')
    need(all(sha(f)==h for f,h in observed.items()),'changed held review')
    return dict(stage=label,role='reviewer',kind='retired_disconnect',segments=records,records=docs,
                streams=streams[n-first:],interruption=first,completed=first+len(sequence)-1,
                gate=observed[gate],audit=observed[audit],verdict='BLOCKED' if final else 'REJECTED_TRIAL',
                approves=False)


_LOCAL_ROLE_MODEL='gpt-6.3-astra'
_LOCAL_REJECT='API Error: 400 P19 turn rejected, inspect station logs'
_LOCAL_COMPACT='Prompt is too long · automatic compaction failed: '


def _local_role_failure(path):
    # This classification is read-only. It does not change transport eligibility.
    if not path.is_file():return False
    first=raw(path).split(b'\n',1)[0]
    return b'gpt-6.3-astra' in first and json.loads(first).get('model')==_LOCAL_ROLE_MODEL


def _local_role_stream(path,sid,cwd,failed,seen):
    """Check the serial tool protocol on both sides of an interrupted role."""
    data=raw(path)
    need(data.endswith(b'\n'),'partial local stream')
    events=[json.loads(line) for line in data.splitlines()]
    need(len(events)>=3 and all(isinstance(e,dict) and e.get('session_id')==sid for e in events),
         'local role session mismatch')
    init,reply,end=events[0],events[-2],events[-1]
    need(init.get('type')=='system' and init.get('subtype')=='init' and
         init.get('model')==_LOCAL_ROLE_MODEL and init.get('cwd')==str(cwd),
         'wrong local role or location')
    need(end.get('type')=='result' and end.get('subtype')=='success' and end.get('is_error') is failed
         and (set(end.get('modelUsage',{}))=={_LOCAL_ROLE_MODEL} or
              (failed and len(events)==3 and end.get('modelUsage')=={} and end.get('total_cost_usd')==0
               and all(end.get('usage',{}).get(k)==0 for k in ('input_tokens','output_tokens',
                       'cache_creation_input_tokens','cache_read_input_tokens')))),
         'wrong local terminal')
    content=reply['message']['content']
    need(reply.get('type')=='assistant' and reply['message'].get('role')=='assistant'
         and len(content)==1 and content[0].get('type')=='text'
         and isinstance(end.get('result'),str) and end['result'].strip()
         and content[0]['text']==end['result'],'missing local response')
    status=[];job=None;pending=None;calls=0
    denied=[];refusal=None;request=None
    for event in events[1:-2]:
        kind=event['type']
        # A local permission refusal is a terminal error for that request.
        # It is never a successful command, a dispatch or permission to replay.
        if refusal is not None:
            need(kind=='user','expected a permission error receipt')
        if kind=='system' and event.get('subtype')=='permission_denied':
            need(not failed and pending,'unbound local permission refusal')
            refusal=event
            continue
        if kind=='system':
            need(event.get('subtype')=='status' and not calls and not pending and failed,
                 'unexpected system event')
            status.append(event['status'])
            continue
        if kind=='tool_progress':
            need(pending and event.get('tool_name')=='Bash' and event.get('parent_tool_use_id')==pending
                 and re.fullmatch(re.escape(pending)+r'-heartbeat-\d+',event['tool_use_id'])
                 and event['elapsed_time_seconds']>0,'unbound tool heartbeat')
            continue
        need(kind in ('assistant','user') and event['message']['role']==kind and not status,
             'unexpected local message')
        blocks=event['message']['content']
        need(isinstance(blocks,list) and len(blocks)==1,'mixed local message')
        block=blocks[0]
        if kind=='assistant':
            token=re.fullmatch(r'toolu_(g[0-9a-f]{24})_(\d{5})',block['id'])
            need(token and int(token[2])==calls and not pending and block['type']=='tool_use'
                 and block['name']=='Bash' and event['message']['model']==_LOCAL_ROLE_MODEL,
                 'invalid local tool request')
            if not job:
                job=token[1]
                need(job not in seen,'reused local dispatch')
                seen.add(job)
            args=block['input']
            need(job==token[1] and set(args)<=set(('command','description','timeout'))
                 and isinstance(args.get('command'),str) and args['command'].strip()
                 and not ('author_trial' in args['command'] and '--retry' in args['command']),
                 'changed dispatch or unsupported tool')
            pending=block['id'];calls+=1;request=block
        else:
            need(pending and block['type']=='tool_result' and block['tool_use_id']==pending
                 and isinstance(block['content'],str),'missing local result')
            returned=event['tool_use_result']
            if refusal is not None:
                denied.append(_summary_denial(request,refusal,event,block))
                refusal=None
            else:
                need(not any(m.get('non_execution_kind')=='user-rejected'
                             for m in event.get('tool_result_meta',[])),'missing refusal notice')
            if block.get('is_error') is True:
                need(isinstance(returned,str) and returned.strip() and block['content'].strip(),
                     'missing error result')
            else:
                need(block.get('is_error',False) is False and isinstance(returned,dict)
                     and returned.get('interrupted') is False and not returned.get('backgroundTaskId')
                     and 'stdout' in returned and 'stderr' in returned,'open local command')
            pending=None
    need(not pending and type(end.get('num_turns')) is int and end['num_turns']==calls+1,
         'incomplete local role')
    need(refusal is None and end.get('permission_denials',[])==denied and
         (not denied or len(denied)<calls),'unverified local refusal list')
    if failed:
        need(reply['message']['model']=='<synthetic>' and end.get('stop_reason')=='stop_sequence',
             'expected a terminal client error')
        if status:
            need(not calls and 2<=len(status)<=16 and status[-1] is None
                 and all(s=='compacting' for s in status[:-1]) and end.get('terminal_reason')=='blocking_limit'
                 and end.get('api_error_status') is None and reply.get('error')=='invalid_request'
                 and end['result'] in (_LOCAL_COMPACT+_LOCAL_REJECT,
                                      _LOCAL_COMPACT+'summarization produced empty response'),
                 'unknown local compaction failure')
        else:
            need(end.get('terminal_reason')=='api_error' and end.get('api_error_status')==400
                 and reply.get('error')=='unknown' and end['result']==_LOCAL_REJECT,
                 'unknown local API error')
    else:
        need(calls and reply['message']['model']==_LOCAL_ROLE_MODEL
             and end.get('terminal_reason')=='completed' and end.get('stop_reason')=='end_turn'
             and end.get('api_error_status') is None and not reply.get('error'),
             'incomplete local successor')
    need(raw(path)==data,'local stream changed')
    return calls,hashlib.sha256(data).hexdigest()


def _closed_local_role(line,role,n):
    """Match failed role dispatches to an already completed same-stage successor."""
    need(role in ('author','reviewer') and type(n) is int and n>0 and (line/'PUBLISH-HOLD').is_file()
         and not (line/'PUBLISHED').exists(),'local unpublished role required')
    pointer=line/('session.'+role)
    sid=raw(pointer).decode().strip()
    other='reviewer' if role=='author' else 'author'
    need(sid and sid!=raw(line/('session.'+other)).decode().strip(),'distinct local sessions required')
    cwd=line/('work' if role=='author' else 'review/ws')
    seen=set();rows=[];streams=[];times=[];inputs=set();snap={}
    # A rejected bridge reply may be followed by multiple zero-tool
    # client failures before the original session can finish its brief.
    # The extended window is only for an attested first implementation.
    returned=False
    for k in range(n,n+32):
        key=role+'-r'+str(k)
        meta=line/'rounds'/(key+'.meta')
        stream=meta.with_suffix('.jsonl')
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        binding=prompt.with_suffix('.binding.json')
        for path in (pointer,meta,stream,prompt,binding,prompt.with_suffix('.source')):
            snap.setdefault(path,sha(path))
        m=ROLE_META.fullmatch(raw(meta).decode().strip())
        need(m and m[1]==role and m[2]==str(k) and m[3] in ('0','1') and m[6]==sid
             and m[7]==('no' if k==1 else sid) and Path(m[9])==prompt
             and m[8].endswith(' effort=low'),'wrong local role metadata')
        rc=int(m[3])
        name=json.loads(raw(binding))['original']
        pattern=r'[di][1-9]\d*\.txt' if role=='author' else r'(?:review-d|audit-i)[1-9]\d*\.txt'
        need(re.fullmatch(pattern,name),'unexpected local input')
        origin=line/'in'/name
        snap.setdefault(origin,sha(origin))
        link=_frozen_source(prompt,origin)
        label=Path(name).stem.split('-')[-1]
        header=raw(prompt).decode().splitlines()[0].split(' | ')
        need(len(header)==5 and header[:2]==['# P19 工作区合成',line.name] and header[3:]==[label,role]
             and link['role']==role and type(link['round']) is int and link['round']==k,
             'local input does not match role')
        inputs.add((name,link['original_sha256'],header[2]))
        calls,digest=_local_role_stream(stream,sid,cwd,rc==1,seen)
        need(m[8].startswith(f'result=success turns={calls+1} '),'wrong local tool count')
        if rc and calls and not (k==1 and label=='d1'):
            need(not returned and role=='author' and label=='i1' and k>1,
                 'unexpected interrupted local work')
            # Only a completed Bash exchange is eligible. An old solve
            # request must never be treated as unfinished authoring.
            for entry in raw(stream).splitlines():
                event=json.loads(entry)
                if event.get('type')!='assistant':continue
                for item in event['message']['content']:
                    if item.get('type')!='tool_use':continue
                    cmd=item['input']['command']
                    need(not re.search(r'\bp19\s+(?:run|retry|resume)\b|author_trial',cmd)
                         and not item['input'].get('run_in_background'),
                         'unexpected initial trial command')
            returned=True
        times.extend(datetime.datetime.fromisoformat(t) for t in (m[4],m[5]))
        rows.append(dict(role=role,n=k,stage=label,rc=rc,stream=digest,
                         meta=snap[meta],session=snap[pointer],prompt=snap[prompt]))
        streams.append((calls,digest))
        if not rc:break
    need(len(rows)>1 and rows[-1]['rc']==0 and len(inputs)==1 and times==sorted(times)
         and all(sha(p)==v for p,v in snap.items()),'unsettled local role history')
    if returned or len(rows)>16:
        need(role=='author' and label=='i1' and rows[0]['n']>1,
             'extended local history outside initial implementation')
        data,prior,_=_initial_gate(line,label)
        need(prior>=1 and data['author']==dict(rows[-1],tools=streams[-1][0])
             and data['report']==sha(line/'snap'/label/(label+'-report.md'))
             and all(sha(p)==v for p,v in snap.items()),'unbound initial local return')
    return dict(kind='closed_local_role',stage=label,records=rows,streams=streams,approves=False)


def retired_review(line,n):
    """Bind same-session fragments without treating earlier verdicts as approval."""
    line=Path(line)
    need(type(n) is int and n>0 and (line/'PUBLISH-HOLD').is_file() and
         not (line/'PUBLISHED').exists(),'local held review required')
    sid=raw(line/'session.reviewer').decode().strip()
    need(sid and sid!=raw(line/'session.author').decode().strip(),'distinct reviewer session required')
    if _local_role_failure(line/f'rounds/reviewer-r{n}.jsonl'):
        return _closed_local_role(line,'reviewer',n)
    if _is_local_disconnect(line/f'rounds/reviewer-r{n}.jsonl'):
        return _closed_disconnect(line,'reviewer',n)
    current_log=line/f'rounds/reviewer-r{n}.jsonl'
    last=json.loads(raw(current_log).splitlines()[-1])
    if last.get('api_error_status')==502:
        # A plain gateway return uses the original validator, even when a
        # subsequent stage is on hold. Only a second typed stop is mixed.
        following=line/f'rounds/reviewer-r{n+1}.jsonl'
        end=json.loads(raw(following).splitlines()[-1])
        if (end.get('terminal_reason')=='blocking_limit' and
                end.get('result')=='Prompt is too long · automatic compaction failed: '+_DISCONNECT_NOTICE):
            held=_held_audit(line,n,sid)
            if held:return held
        return _archived_gateway(line,'reviewer',n)
    if (last.get('terminal_reason')=='blocking_limit' and
            last.get('result')=='Prompt is too long · automatic compaction failed: '+_DISCONNECT_NOTICE):
        held=_held_audit(line,n,sid)
        if held:return held
        inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
        first,sequence=_summary_window(line,n,sid,inspect,True,role='reviewer')
        if len(sequence)>2:
            proof=_closed_disconnect(line,'reviewer',first,review_summary=True)
            entries=proof['segments']
            need(tuple(row['rc'] for row in entries)==sequence and entries[n-first]['stream']==sha(current_log),
                 'changed interrupted review')
            # The station checks each individual failure. Keep the entire sequence
            # in segments, and report tool counts starting at the requested log.
            return dict(proof,streams=proof['streams'][n-first:])
    service=_ends_in_engine_abort(current_log)
    stages=[];times=[];observations=[];seen=set()
    for current in (n,n+1):
        key='reviewer-r'+str(current)
        meta=raw(line/'rounds'/(key+'.meta')).decode().strip()
        match=META.fullmatch(meta)
        need(match and match[1]==str(current) and match[2]==('1' if current==n else '0') and
             match[5]==sid and match[6]==('no' if current==1 else sid) and
             'result=success ' in match[7],'wrong role, round, exit, or resume')
        times.extend(datetime.datetime.fromisoformat(x) for x in (match[3],match[4]))
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        binding=json.loads(raw(prompt.with_suffix('.binding.json')))
        original=binding['original']
        need(re.fullmatch(r'audit-i[1-9]\d*\.txt',original) and Path(match[8])==prompt and
             binding['role']=='reviewer' and binding['round']==current and
             binding['prompt_sha256']==sha(prompt) and
             binding['original_sha256']==sha(line/'in'/original),'unbound review input')
        stages.append((original,binding['original_sha256']))
        label=Path(original).stem.removeprefix('audit-')
        rejected=(line/'review'/(label+'-TRIAL')).exists()
        final=(line/'review'/(label+'-READY')).exists()
        if current==n:first_kind=(rejected,final)
        else:need(first_kind==(rejected,final),'verdict changed during review check')
        if rejected or final:
            source=prompt.with_suffix('.source')
            need(binding.get('source')==source.name and binding['original_sha256']==sha(source),
                 'missing original review prompt')
        if final:
            need(not (service or rejected),'mixed review type')
            observations.append(_summarized_part(line/'rounds'/(key+'.jsonl'),sid,current!=n,seen,final_drop=True))
            continue
        if service:
            need(rejected,'service interruption requires an independent initial opinion')
            check=_review_service_part
        else:
            check=_summarized_part if rejected else segment
        observations.append(check(line/'rounds'/(key+'.jsonl'),sid,current!=n,seen))
    need(times==sorted(times) and stages[0]==stages[1],'unrelated continuation')
    label=Path(stages[0][0]).stem.removeprefix('audit-')
    if final:return _rejected_final(line,label,n,times,observations)
    if service:return _continued_initial(line,label,n,times,observations)
    if rejected:return _rejected_initial(line,label,n,times,observations)
    review=line/'review'
    need(not any((review/(label+'-'+m)).exists() for m in ('TRIAL','READY','ABANDON')),'not a retired revision')
    docs={}
    for name in ('REVISE','findings.md','request.md'):
        path=review/(label+'-'+name)
        docs[name]=sha(path)
        # Native role metadata records times to whole seconds in the station's local clock.
        need(times[2].timestamp()<=path.stat().st_mtime<times[3].timestamp()+1,'decision outside completed review')
        if name!='REVISE':need(raw(path).strip(),'empty review document')
    return dict(stage=label,role='reviewer',interruption=n,completed=n+1,streams=observations,
                verdict='REVISE',records=docs,approves=False)


ROLE_META=re.compile(r'role=(author|reviewer) round=(\d+) rc=([01]) start=([^\r\n]+?) end=([^\r\n]+?) session=(\S+) resumed=(\S+) (.+) prompt=(.+)')
TRANSPORT=re.compile(r'TRANSPORT group=(author|reviewer)-r([1-9]\d*) retry=([12])')


def _compacted_review_files(line,label,first,second,times):
    """Require one clean compaction and exactly three correlated file creations after it."""
    folder=line/'review'
    files={folder/(label+'-'+suffix):suffix for suffix in ('TRIAL','findings.md','request.md')}
    for suffix in ('READY','BLOCKED','REVISE','CONVERGED','UNSUITABLE','ABANDON'):
        p=folder/(label+'-'+suffix)
        need(not p.exists() and not p.is_symlink(),'conflicting review marker')
    writes={};docs={}
    for part,log in enumerate((first,second)):
        boundary=False
        started=False
        previous={}
        pending=set();after={};continued=False
        for row in raw(log).splitlines():
            e=json.loads(row)
            kind=e['type']
            if kind=='system' and e.get('subtype')=='status' and e.get('status')=='compacting':
                started=True
            if kind=='system' and e.get('subtype')=='compact_boundary':
                need(not part and not boundary and started and not pending and
                     previous.get('type')=='system' and previous.get('subtype')=='status' and
                     previous.get('compact_result')=='success' and e['compact_metadata']['trigger']=='auto',
                     'unexpected compaction')
                boundary=True
            if boundary and previous.get('subtype')=='compact_boundary' and kind=='user':
                content=e.get('message',{}).get('content')
                continued=(e.get('isSynthetic') is True and type(content) is list and len(content)==1
                           and content[0].get('type')=='text' and content[0].get('text','').startswith(
                               'This session is being continued from a previous conversation that ran out of context'))
            previous=e
            if kind not in ('assistant','user'):continue
            for b in e['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    need(kind=='assistant' and b['name'] in ('Read','Bash','Write') and
                         (not boundary or (continued and b['name'] in ('Read','Bash'))),
                         'unexpected review action')
                    if boundary:after[b['id']]=b
                    pending.add(b['id'])
                    if b['name']!='Write':continue
                    data=b['input']
                    dest=Path(data['file_path'])
                    if part==0:
                        # A scratch file is separate from the three opinion documents.
                        need(dest.parent==folder/'ws'/label and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*\.sh',dest.name)
                             and set(data)=={'file_path','content'} and str(dest)==data['file_path']
                             and dest not in writes.values() and data['content'].strip()
                             and raw(dest)==data['content'].encode()
                             and times[0].timestamp()<=dest.stat().st_mtime<times[1].timestamp()+1,
                             'unbound review scratch file')
                        writes[b['id']]=dest
                        continue
                    need(part==1 and set(data)=={'file_path','content'} and dest in files
                         and str(dest)==data['file_path'] and dest not in writes.values()
                         and data['content'].strip() and raw(dest)==data['content'].encode()
                         and times[2].timestamp()<=dest.stat().st_mtime<times[3].timestamp()+1,
                         'unbound review write')
                    writes[b['id']]=dest
                elif b.get('type')=='tool_result':
                    ident=b['tool_use_id']
                    need(ident in pending and kind=='user','unmatched review result')
                    pending.remove(ident)
                    if ident in after:
                        request=after.pop(ident)
                        need(b.get('is_error',False) is False,'incomplete post-compaction action')
                        _disconnect_tool(request,e,b)
                    if ident not in writes:continue
                    dest=writes[ident]
                    need(e['message']['content']==[b] and b.get('is_error',False) is False and
                         b['content'].startswith('File created successfully at: '+str(dest)+' ') and
                         e.get('tool_use_result')==dict(type='create',filePath=str(dest),
                            content=raw(dest).decode(),originalFile=None,structuredPatch=[],userModified=False),
                         'unproven review write')
                    if dest in files:docs[files[dest]]=sha(dest)
        need(not pending and boundary==(part==0),'unsettled review actions')
    need(set(docs)==set(files.values()),'incomplete review documents')
    return docs


def _later_review_only(line,label,version,archive,prior):
    """Allow a subsequent approval of this archive, never the rejected marker."""
    old=line/'gates'/(label+'-permit.json')
    need(not old.exists() and not old.is_symlink(),'rejected stage has permit')
    permission=line/'author-trials'/(archive+'.permit.json')
    trial=line/'public-trials'/archive
    need(not trial.is_symlink() and not permission.is_symlink(),'linked review history')
    if not permission.exists():
        need(not trial.exists(),'unapproved historical trial')
        return
    grant=json.loads(raw(permission))
    num=grant['round']
    need(type(num) is int and num>int(label[1:]),'rejected round cannot authorize')
    later='i'+str(num)
    gate=line/'gates'/(later+'-workspace.json')
    audit=line/'gates'/(later+'-audit.json')
    report=json.loads(raw(gate))
    info=json.loads(raw(audit))
    opinion=line/'review'/(later+'-findings.md')
    marker=line/'review'/(later+'-TRIAL')
    refused=line/'gates'/(later+'-rejected.txt')
    need(report['phase']=='initial' and report['status']=='PASS' and report['version']==version
         and report['binding']['archive_sha256']==archive and info['gate']==sha(gate)
         and type(info['reviewer_prior']) is int and info['reviewer_prior']>=prior
         and not refused.exists() and not refused.is_symlink()
         and min(marker.stat().st_mtime_ns,opinion.stat().st_mtime_ns)>=audit.stat().st_mtime_ns
         and raw(opinion).decode().splitlines().count('PUBLIC_TRIAL '+archive)==1
         and grant==dict(task=line.name,version=version,round=num,archive_sha256=archive,
                         intake_sha256=sha(line/'intake.json'),review_sha256=sha(opinion),
                         marker_sha256=sha(marker),gate_sha256=sha(gate),audit_sha256=sha(audit),
                         session=sha(line/'session.reviewer')),'unbound later approval')
    if trial.exists():
        need(json.loads(raw(trial/'started.json'))['permit']==grant,'different trial permit')


def rejected_summary(line,n):
    """A completed but verdict-free summary and a later rejected review are history only."""
    line=Path(line)
    need(type(n) is int and n>0 and (line/'PUBLISH-HOLD').is_file() and
         not (line/'PUBLISHED').exists(),'local held review required')
    sid=raw(line/'session.reviewer').decode().strip()
    need(sid and sid!=raw(line/'session.author').decode().strip(),'distinct reviewer session required')
    times=[];seen=set();parts=[];logs=[];keys=set()
    for current in (n,n+1):
        key='reviewer-r'+str(current)
        meta=line/'rounds'/(key+'.meta')
        m=META.fullmatch(raw(meta).decode().strip())
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        need(m and m[1]==str(current) and m[2]=='0' and m[5]==sid
             and m[6]==('no' if current==1 else sid) and 'result=success ' in m[7] and Path(m[8])==prompt,
             'different reviewer session')
        times.extend(datetime.datetime.fromisoformat(x) for x in (m[3],m[4]))
        record=json.loads(raw(prompt.with_suffix('.binding.json')))
        name=record['original']
        source=prompt.with_suffix('.source')
        need(re.fullmatch(r'audit-i[1-9]\d*\.txt',name) and sha(line/'in'/name)==sha(source) and
             record==dict(role='reviewer',round=current,original=name,source=source.name,
                          original_sha256=sha(source),prompt_sha256=sha(prompt)),'different audit prompt')
        keys.add(name)
        logs.append(meta.with_suffix('.jsonl'))
        parts.append(segment(logs[-1],sid,True,seen))
    need(times==sorted(times) and len(keys)==1,'mixed reviews')
    label=Path(keys.pop()).stem[6:]
    gate=line/'gates'/(label+'-workspace.json')
    audit=line/'gates'/(label+'-audit.json')
    fail=line/'gates'/(label+'-rejected.txt')
    report=json.loads(raw(gate));review=json.loads(raw(audit))
    archive=report['binding']['archive_sha256'];version=report['version']
    need(re.fullmatch(r'[0-9a-f]{64}',archive) and re.fullmatch(r'v[1-9]\d*',version) and
         report['status']=='PASS' and report['phase']=='initial' and review['gate']==sha(gate) and
         type(review['reviewer_prior']) is int and review['reviewer_prior']==n-1 and
         raw(line/'snap'/label/'VERSION').decode().strip()==version and
         sha(line/'p19-source'/version/'payload/task.tar')==archive,'unbound rejected initial review')
    need(raw(fail).decode().splitlines()==['TRIAL rejected',
         f'ValueError station history check FAIL trace-continuity reviewer-r{n+1} multiple-review-results'],
         'missing recorded rejection')
    events=raw(line.parents[1]/'EVENTS.log').split(b'\n')
    token=f' {line.name} AUDIT-END {label} '
    need(token.encode() not in events[-1],'incomplete event')
    endings=[s.decode() for s in events[:-1] if token.encode() in s]
    # The event follows the closing of the role record. Both timestamps
    # are truncated to seconds and can straddle the next second.
    need(len(endings)==2 and endings[0][19:]==token+'NOVERDICT rc=0' and
         endings[1][19:]==token+'REVISE rc=0','unexpected review decisions')
    recorded=datetime.datetime.fromisoformat(endings[0][:19])
    need(str(recorded)==endings[0][:19] and times[1]<=recorded<=times[2]
         and recorded-times[1]<=datetime.timedelta(seconds=1),'unexpected first review time')
    stamp=datetime.datetime.fromisoformat(endings[1][:19]).timestamp()
    need(times[3].timestamp()<=fail.stat().st_mtime<stamp+1 and times[3].timestamp()<=stamp,
         'wrong review order')
    docs=_compacted_review_files(line,label,*logs,times)
    need([sha(f) for f in logs]==[v for _,v in parts],'unstable review history')
    _later_review_only(line,label,version,archive,n+1)
    return dict(stage=label,role='reviewer',streams=parts,completed=n+1,approves=False,
                verdict='REJECTED_TRIAL',records=docs,rejected=sha(fail),gate=sha(gate),audit=sha(audit))


def _closed_tool(block,event,request=None):
    if block.get('is_error',False) is False:return True
    if block.get('is_error') is not True:return False
    content=block['content']
    if isinstance(content,str) and re.match(r'^Exit code [1-9]\d*\b',content):
        # A shell status cannot resolve a failed directory read.
        return not (isinstance(request,dict) and request.get('name')=='Read')
    # A recorded refusal proves non-execution. Plain error text cannot establish that.
    metas=event.get('tool_result_meta')
    if not isinstance(metas,list):return False
    matches=[m for m in metas if isinstance(m,dict) and m.get('id')==block['tool_use_id']]
    if len(matches)!=1:return False
    meta=matches[0];decision=meta.get('permission_decision')
    if 'file_refusal' in meta:
        # Match only a typed refusal and the corresponding CLI result. Never
        # infer non-execution for a command or edit from similar output.
        if not isinstance(request,dict) or request.get('name')!='Read':return False
        path=request.get('input')
        if not (request.get('id')==block['tool_use_id'] and isinstance(path,dict)
                and set(path)=={'file_path'} and isinstance(path['file_path'],str)
                and Path(path['file_path']).is_absolute() and '\x00' not in path['file_path']
                and len(metas)==1 and set(meta)=={'id','file_refusal','permission_decision'}
                and isinstance(decision,dict) and decision.get('decision')=='accept'
                and isinstance(content,str)
                and event.get('tool_use_result')=='Error: '+content):
            return False
        if meta['file_refusal']=={'reason':'file_not_found'}:
            return re.fullmatch(r'File does not exist\. Note: your current working directory is /[^\n\r\x00]+\.',content) is not None
        name=path['file_path']
        return (meta['file_refusal']=={'reason':'is_folder'}
                and not any(c in name for c in '\n\r')
                and content==f"EISDIR: illegal operation on a directory, read '{name}'")
    return (meta.get('non_execution_kind')=='user-rejected'
            and isinstance(decision,dict) and decision.get('decision')=='reject')


OUTPUT_REJECTION=('API Error: Output data may contain inappropriate content. For details, see: '
                  'https://help.aliyun.com/zh/model-studio/error-code#inappropriate-content')
HOST_NOTICE=('宿主机多人共用。只清理自己创建且已核实的单个子进程。禁止按账号、用户名或进程名批量终止进程。'
             '判题器的超时清理只在本题隔离容器内复现。')


def _closed_output_interruption(line,n):
    """Read an already completed author continuation. Never enable a retry or grant READY."""
    result=_closed_author_chain(line,n,(1,0),summary=False,output_error=True)
    label=result['stage']
    need(re.fullmatch(r'i[1-9]\d*',label) and int(label[1:])<int(raw(line/'IROUND')),
         'only historical implementation roles')
    first,second=result['records']
    prompts=[raw(line/'in'/('with-inbox-author-r%d.txt'%r['n'])).decode() for r in (first,second)]
    notice=HOST_NOTICE+'\n'
    need(prompts[0]==prompts[1] or
         (notice not in prompts[0] and prompts[1].count(notice)==1 and
          prompts[1].replace(notice,'')==prompts[0]),'changed interrupted author instructions')
    gate=line/'gates'/(label+'-workspace.json')
    audit=json.loads(raw(line/'gates'/(label+'-audit.json')))
    body=json.loads(raw(gate))
    record=body['author']
    need(body['status']=='PASS' and body['phase']=='final' and audit['gate']==sha(gate) and
         record['tools']>0 and {k:v for k,v in record.items() if k!='tools'}==second and
         raw(line/'gates'/(label+'-rejected.txt')).decode().splitlines()==[
             'READY rejected',
             f'ValueError station history check FAIL trace-continuity author-r{n} unresolved-author-interruption'],
         'not a rejected final review')
    stream=line/'rounds'/('author-r%d.jsonl'%(n+1))
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    need(record['tools']==inspect(stream,raw(line/'session.author').decode().strip())['tools'] and
         sha(stream)==second['stream'],'wrong completed author tool history')
    return dict(result,kind='closed_output_interruption')


# Bound the work of inspecting archived compaction attempts. This is not a
# retry budget. Every intervening segment must prove it performed no action.
_MAX_QUIET_COMPACTIONS=8


def _summary_window(line,n,sid,inspect,dropped,*,role='author'):
    """Locate a completed summary from any of its failed role segments."""
    limit=_MAX_QUIET_COMPACTIONS if dropped else 1
    first=n
    while True:
        stream=line/f'rounds/{role}-r{first}.jsonl'
        need(stream.resolve()==stream and stream.is_file() and stream.stat().st_nlink==1,
             'missing role summary segment')
        if inspect(stream,sid,history=True)['tools']:
            break
        need(first>1 and n-first<limit,'no interrupted role segment')
        first-=1
    # Metadata only locates a possible end. The role-specific checker subsequently
    # validates the input, session, receipts and exact failure type throughout.
    for number in range(first+1,first+limit+2):
        marker=ROLE_META.fullmatch(raw(line/f'rounds/{role}-r{number}.meta').decode().strip())
        need(marker is not None,'missing role continuation')
        if marker[3]=='0':
            need(first<=n<number,'unrelated continuation segment')
            return first,(1,)*(number-first)+(0,)
    raise ValueError('unfinished role compaction')


def resumed_author(line,n):
    """Read an existing failure only. A continuation is never a verdict or a retry request."""
    need(type(n) is int and n>0 and (line/'PUBLISH-HOLD').is_file() and
         not (line/'PUBLISHED').exists(),'local role history required')
    log=line/'rounds'/f'author-r{n}.jsonl'
    if _local_role_failure(log):return _closed_local_role(line,'author',n)
    last=json.loads(raw(log).splitlines()[-1])
    if last.get('api_error')=='connection_failed':
        return _closed_disconnect(line,'author',n)
    if last.get('result')==OUTPUT_REJECTION:
        return _closed_output_interruption(line,n)
    if last.get('api_error_status')==502:
        return _archived_gateway(line,'author',n)
    if last.get('api_error_status')==400:
        # A completed same-input candidate continuation. This does not make
        # HTTP 400 eligible for transport retries or authorize any new call.
        record=_closed_author_chain(line,n,(1,0),summary=False,candidate_error=True)
        return dict(record,kind='closed_candidate_error')
    if last.get('terminal_reason')!='blocking_limit':
        return resumed_internal(line,n)
    sid=raw(line/'session.author').decode().strip()
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    dropped=last.get('result')=='Prompt is too long · automatic compaction failed: '+_DISCONNECT_NOTICE
    first,sequence=_summary_window(line,n,sid,inspect,dropped)
    record=_closed_author_chain(line,first,sequence,summary=True,summary_drop=dropped)
    need(record['records'][n-first]['stream']==sha(log),'changing summary continuation')
    return dict(record,kind='summary_disconnect' if dropped else 'empty_summary')


def resumed_internal(line,n):
    return _closed_author_chain(line,n,(1,0),summary=False)


def _closed_author_chain(line,n,sequence,*,summary,candidate_error=False,output_error=False,summary_drop=False):
    """Prove a previously completed author continuation. This never authorizes a retry."""
    need(type(n) is int and n>0 and (line/'PUBLISH-HOLD').is_file() and
         not (line/'PUBLISHED').exists(),'local role history required')
    pointer=line/'session.author'
    sid=raw(pointer).decode().strip()
    need(sid and sid!=raw(line/'session.reviewer').decode().strip(),'missing independent session')
    observed=[];seen=set();times=[];inputs=set();records=[]
    for number,rc in enumerate(sequence,n):
        key='author-r'+str(number)
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        src=prompt.with_suffix('.source')
        link=prompt.with_suffix('.binding.json')
        stream=line/'rounds'/(key+'.jsonl')
        meta=line/'rounds'/(key+'.meta')
        binding=json.loads(raw(link))
        name=binding['original']
        need(re.fullmatch(r'[di][1-9]\d*\.txt',name) and binding.get('source')==src.name
             and sha(src)==binding['original_sha256'],'missing original dispatch')
        files=(prompt,src,link,stream,meta,pointer,line/'in'/name)
        observed.extend((p,sha(p)) for p in files)
        row=dict(role='author',n=number,rc=rc,stage=Path(name).stem,prompt=sha(prompt),
                 stream=sha(stream),meta=sha(meta),session=sha(pointer))
        kind=('idle' if number>n and rc else 'active') if summary else None
        if candidate_error:
            need(not summary and sequence==(1,0) and re.fullmatch(r'd[1-9]\d*\.txt',name)
                 and (not records or records[0]['prompt']==row['prompt']),
                 'candidate continuation needs the same input and prompt')
        bound,when=_transport_bound(line,row,sid,seen,internal=bool(rc) and not summary and not candidate_error,
                                    summary=kind,candidate_error=candidate_error,output_error=output_error,
                                    disconnect=summary_drop)
        inputs.add(bound);times.extend(when);records.append(row)
    need(len(inputs)==1 and times==sorted(times) and all(sha(p)==h for p,h in observed),
         'mixed, overlapping or unstable internal error history')
    return dict(approves=False,stage=records[0]['stage'],records=records)


def _closed_candidate_message(message,terminal,checked):
    """Match the paired synthetic provider message and an unsuccessful CLI terminal."""
    text=('API Error: 400 DashScope returned HTTP 400\n\n'
          'If other sessions work and this one keeps failing, start a new session.')
    payload=message.get('message') or {}
    need(message.get('type')=='assistant' and message.get('error')=='unknown'
         and message.get('is_api_error_message') is True and message.get('session_id')==terminal['session_id']
         and message.get('parent_tool_use_id') is None and payload.get('role')=='assistant'
         and payload.get('model')=='<synthetic>' and payload.get('stop_reason')=='stop_sequence'
         and payload.get('content')==[dict(type='text',text=text)]
         and all(type(e.get('api_error_status')) is int and e['api_error_status']==400
                 and e.get('api_error_type')=='api_error' for e in (message,terminal))
         and terminal.get('subtype')=='success' and terminal.get('terminal_reason')=='api_error'
         and terminal.get('stop_reason')=='stop_sequence' and terminal.get('is_error') is True
         and terminal.get('result')==text and checked['http'] is None and checked['tools']>0
         and not checked['success'],'not a closed candidate interruption')


def _output_message(message,terminal,checked):
    """Only the native paired synthetic error. A generic content error is not proof."""
    payload=message.get('message') or {}
    need(message.get('type')=='assistant' and message.get('error')=='unknown'
         and message.get('is_api_error_message') is True and message.get('session_id')==terminal['session_id']
         and message.get('parent_tool_use_id') is None and payload.get('role')=='assistant'
         and payload.get('model')=='<synthetic>' and payload.get('stop_reason')=='stop_sequence'
         and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',str(message.get('request_id')))
         and payload.get('content')==[dict(type='text',text=OUTPUT_REJECTION)]
         and message.get('api_error_status') is None and terminal.get('api_error_status',False) is None
         and terminal.get('subtype')=='success' and terminal.get('terminal_reason')=='api_error'
         and terminal.get('stop_reason')=='stop_sequence' and terminal.get('is_error') is True
         and terminal.get('result')==OUTPUT_REJECTION and checked['http'] is None and checked['tools']>0
         and not checked['success'],'not a closed provider output interruption')


def _internal_message(message,terminal,checked):
    """Require the CLI's actual synthetic error and the matching provider request."""
    ident=message.get('request_id')
    need(isinstance(ident,str) and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',ident),
         'missing provider request')
    text='API Error: '+json.dumps(dict(code='InternalError',message='',request_id=ident),
                                  separators=(',',':'))
    payload=message.get('message') or {}
    need(message.get('type')=='assistant' and message.get('error')=='unknown'
         and message.get('is_api_error_message') is True and message.get('session_id')==terminal['session_id']
         and payload.get('role')=='assistant' and payload.get('model')=='<synthetic>'
         and payload.get('content')==[dict(type='text',text=text)] and payload.get('stop_reason')=='stop_sequence'
         and terminal.get('subtype')=='success' and terminal.get('terminal_reason')=='api_error'
         and terminal.get('is_error') is True and terminal.get('api_error_status',False) is None
         and terminal.get('result')==text and checked['http'] is None and checked['tools']>0,
         'not a closed internal error')


def _unmatched_edit(block,event,request,role_dir,*,unchanged=False):
    """Recognize only a typed rejection of one exact Edit in a completed role.

    Do not open the target, reconstruct its contents, retry an edit, or infer
    its outcome from a message alone.
    """
    if (role_dir is None or not isinstance(request,dict) or
        set(request)!={'type','name','id','input'} or request.get('type')!='tool_use' or
        request.get('name')!='Edit' or not isinstance(request.get('id'),str) or not request['id'] or
        not isinstance(request.get('input'),dict) or event.get('type')!='user' or
        event.get('message',{}).get('content')!=[block] or
        event.get('tool_result_meta')!=[dict(id=request['id'],file_refusal=dict(reason='no_change' if unchanged else 'text_not_found'))]):
        return False
    data=request['input']
    if (set(data)!={'file_path','old_string','new_string','replace_all'} or data['replace_all'] is not False
        or not all(isinstance(data[k],str) and '\0' not in data[k] for k in ('file_path','old_string','new_string'))
        or not data['old_string'] or (data['new_string']==data['old_string'])!=unchanged):
        return False
    target=Path(data['file_path'])
    if (not target.is_absolute() or '..' in target.parts or role_dir not in target.parents or
        str(target)!=data['file_path'] or '\n' in data['file_path'] or '\r' in data['file_path']):
        return False
    text=('No changes to make: old_string and new_string are exactly the same.' if unchanged else
          'String to replace not found in file.\nString: '+data['old_string'])
    return (block.get('is_error') is True and
            block==dict(type='tool_result',tool_use_id=request['id'],is_error=True,
                        content='<tool_use_error>'+text+'</tool_use_error>') and
            event.get('tool_use_result')=='Error: '+text)


def _typed_refusal(block, event, request, *, disconnect=False):
    """Match closed CLI refusals while auditing a role transport continuation.

    A tool error string, a generic permission field or a failed shell invocation
    alone is insufficient. Neither a command nor an edit is reissued here.
    """
    if not isinstance(request, dict) or block.get('is_error') is not True:
        return False
    ident = block.get('tool_use_id')
    if not isinstance(ident, str) or not ident or request.get('id') != ident or request.get('type') != 'tool_use':
        return False
    metas = event.get('tool_result_meta')
    if not isinstance(metas, list) or len(metas) != 1 or not isinstance(metas[0], dict):
        return False
    meta, text = metas[0], block.get('content')
    args, tool = request.get('input'), request.get('name')
    if meta.get('id') != ident or not isinstance(text, str) or not isinstance(args, dict):
        return False
    result = event.get('tool_use_result')
    # The CLI did not dispatch this input. For Write during a local stream
    # loss, the SDK logs up to 2048 characters of the rejected input. The
    # placeholder has neither path nor content. Bind the typed error and
    # both length receipts, independent of the truncated string's syntax.
    rejected_write = disconnect and tool == 'Write' and '__unparsedToolInput' in args
    if tool == 'Bash' or rejected_write:
        if (set(args) != {'__unparsedToolInput'} or
                meta != {'id': ident, 'input_invalid': True, 'remedy': {'kind': 'advice_to_claude'}} or
                meta.get('input_invalid') is not True):
            return False
        item = args['__unparsedToolInput']
        if not isinstance(item, dict) or set(item) != {'raw', 'len'}:
            return False
        value, size = item['raw'], item['len']
        if not (isinstance(value, str) and value.isascii() and type(size) is int and
                200 < len(value) == (min(2048,size) if rejected_write else size) and size <= 1000000):
            return False
        try:
            json.loads(value)
        except json.JSONDecodeError:
            pass
        else:
            return False
        preview = value[:200]
        if rejected_write:
            preview = preview.replace('<','‹').replace('>','›')
        return (result == f'InputValidationError: JSON parse failed ({size} bytes)' and text ==
                f'<tool_use_error>InputValidationError: {tool} was called with input that could not be parsed as JSON.\n'
                f'You sent (first 200 of {size} bytes): {preview}\n'
                'Common causes: unescaped backslashes in file paths (use / or \\\\), unescaped control characters, '
                'or truncated output. Retry with valid JSON.</tool_use_error>')
    path = args.get('file_path')
    if not (isinstance(path, str) and Path(path).is_absolute() and not any(c in path for c in '\x00\r\n')):
        return False
    if tool == 'Read':
        if (set(args) - {'file_path', 'offset', 'limit'} or
                any(type(v) is not int or v < int(k == 'limit') for k,v in args.items() if k != 'file_path')):
            return False
    elif tool == 'Write':
        if set(args) != {'file_path', 'content'} or not isinstance(args['content'], str):
            return False
    elif tool == 'Edit':
        if (set(args) != {'file_path', 'old_string', 'new_string', 'replace_all'}
                or not isinstance(args['old_string'], str) or not args['old_string']
                or not isinstance(args['new_string'], str) or args['replace_all'] is not False):
            return False
    else:
        return False
    # Some filesystem denials are emitted after approval of the tool call.
    # Require the CLI error paired to this exact operation and path.
    if set(meta) == {'id', 'permission_decision'} and tool in ('Read', 'Write'):
        decision = meta['permission_decision']
        if not (isinstance(decision, dict) and decision.get('decision') == 'accept' and
                set(decision) == {'decision','source','reason_type'} and result == 'Error: ' + text):
            return False
        import os
        if tool == 'Read':
            return text == f"EACCES: permission denied, open '{os.path.normpath(path)}'"
        if '..' in Path(path).parts:
            return False
        denied = re.fullmatch(r"EACCES: permission denied, mkdir '([^'\n\r]+)'", text)
        if denied:
            return denied[1] in {str(parent) for parent in Path(path).parents if parent != Path('/')}
        return re.fullmatch(r"EACCES: permission denied, open '" + re.escape(path) +
                            r"\.tmp\.[1-9]\d*\.[0-9a-f]{12}'", text) is not None
    if tool == 'Read':
        return (set(meta) == {'id','file_refusal','permission_decision'} and
                isinstance(meta['permission_decision'], dict) and meta['permission_decision'].get('decision') == 'accept' and
                meta['file_refusal'] == {'reason': 'file_not_found'} and result == 'Error: ' + text and
                re.fullmatch(r'File does not exist\. Note: your current working directory is /[^\n\r\x00]+\.', text) is not None)
    if set(meta) != {'id', 'file_refusal'} or not isinstance(meta['file_refusal'], dict):
        return False
    reason = meta['file_refusal']
    if not (text.startswith('<tool_use_error>') and text.endswith('</tool_use_error>')):
        return False
    detail = text[len('<tool_use_error>'):-len('</tool_use_error>')]
    if result != 'Error: ' + detail:
        return False
    if tool == 'Write':
        return reason == {'reason':'not_read'} and detail == 'File has not been read yet. Read it first before writing to it.'
    old, new = args['old_string'], args['new_string']
    if old == new:
        return reason == {'reason':'no_change'} and detail == 'No changes to make: old_string and new_string are exactly the same.'
    if reason == {'reason':'file_not_found'}:
        return re.fullmatch(r'File does not exist\. Note: your current working directory is /[^\n\r\x00]+\.', detail) is not None
    # text_not_found stays under the stricter path and final-round checks in _unmatched_edit.
    matches = reason.get('matches')
    return (set(reason) == {'reason','matches'} and reason['reason'] == 'text_repeated' and
            type(matches) is int and matches > 1 and detail ==
            f'Found {matches} matches of the string to replace, but replace_all is false. '
            'To replace all occurrences, set replace_all to true. To replace only one occurrence, '
            'please provide more context to uniquely identify the instance.\nString: ' + old)


def _is_local_disconnect(stream):
    # Select a parser. This does not classify the provider or authorize a retry.
    with stream.open('rb') as f:
        last=None
        for last in f:pass
    return bool(last and json.loads(last).get('api_error')=='connection_failed')


def _empty_error_usage(msg):
    usage=msg.get('usage')
    fields=('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')
    return type(usage) is dict and all(type(usage.get(k)) is int and usage[k]==0 for k in fields)


def _disconnect_message(event,*,between_calls=False):
    msg=event.get('message') or {}
    need(event.get('type')=='assistant' and event.get('is_api_error_message') is True
         and event.get('error')=='server_error' and event.get('parent_tool_use_id') is None
         and event.get('api_error')=='connection_failed' and 'request_id' not in event
         and event.get('api_error_status') is None
         and (event.get('api_error_params')=={'stream_cut_line':_DISCONNECT_NOTICE}
              if between_calls else 'api_error_params' not in event)
         and msg.get('role')=='assistant' and msg.get('model')=='<synthetic>'
         and msg.get('stop_reason')==('tool_use' if between_calls else 'stop_sequence')
         and _empty_error_usage(msg)
         and msg.get('content')==[dict(type='text',text=_DISCONNECT_NOTICE)],
         'not a recorded local stream cut')


def _disconnect_terminal(event,end):
    _disconnect_message(event)
    need(end.get('api_error')=='connection_failed' and 'request_id' not in end
         and end.get('api_error_status') is None and 'api_error_params' not in end
         and 'api_error_status' in end and end.get('stop_reason')=='stop_sequence'
         and end.get('terminal_reason')=='api_error' and end.get('is_error') is True
         and end.get('result')==_DISCONNECT_NOTICE,'not a paired local stream disconnect')


_TOKENPLAN_FAILURE=re.compile(
    r'API Error: 502 TokenPlan transport unavailable\. This is a server-side issue, '
    r'usually temporary — try again in a moment\. If it persists, check your inference gateway '
    r'\(127\.0\.0\.1:([1-9]\d{0,4})\)\.')


def _tokenplan_terminal(message,end,trail):
    """Verify the ten exhausted attempts and both logged error envelopes."""
    text=end.get('result')
    match=isinstance(text,str) and _TOKENPLAN_FAILURE.fullmatch(text)
    payload=message.get('message') or {}
    need(match and 0<int(match[1])<=65535 and len(trail)==10
         and all(e.get('type')=='system' and e.get('subtype')=='api_retry'
                 and type(e.get('attempt')) is int and e['attempt']==i
                 and type(e.get('max_retries')) is int and e['max_retries']==10
                 and type(e.get('error_status')) is int and e['error_status']==502
                 and e.get('error')=='server_error' and not e.get('is_api_error_message')
                 and 'message' not in e for i,e in enumerate(trail,1))
         and all(e.get('session_id')==end.get('session_id') for e in [*trail,message])
         and message.get('type')=='assistant' and message.get('is_api_error_message') is True
         and message.get('error')=='server_error' and message.get('parent_tool_use_id') is None
         and all(e.get('api_error_type')=='api_error' and type(e.get('api_error_status')) is int
                 and e['api_error_status']==502 and 'api_error' not in e
                 and 'request_id' not in e and 'api_error_params' not in e for e in (message,end))
         and payload.get('role')=='assistant' and payload.get('model')=='<synthetic>'
         and payload.get('stop_reason')=='stop_sequence' and _empty_error_usage(payload)
         and payload.get('content')==[dict(type='text',text=text)]
         and end.get('terminal_reason')=='api_error' and end.get('stop_reason')=='stop_sequence'
         and end.get('is_error') is True,'not an exhausted TokenPlan interruption')


def _closed_report(line,rows,times):
    """Match a text-only handoff to an existing report created before the outage."""
    first,second=rows
    label=first['stage']
    need(first['role']=='author' and label.startswith('i') and first['prompt']==second['prompt'],
         'not a same-prompt implementation report')
    log=line/'rounds'/('author-r%d.jsonl'%first['n'])
    snapshot=line/'snap'/label
    version=raw(snapshot/'VERSION').decode().strip()
    need(re.fullmatch(r'v[1-9]\d*',version),'unbound report version')
    archive=sha(line/'p19-source'/version/'payload/task.tar')
    report=label+'-report.md'
    dest=line/'work/out'/report
    content=None;pending=None;edits=0
    for data in raw(log).splitlines():
        event=json.loads(data)
        if event.get('type') not in ('assistant','user'):continue
        for b in event['message']['content']:
            if not isinstance(b,dict):continue
            if (b.get('type')=='tool_use' and b.get('name') in ('Write','Edit')
                    and b['input'].get('file_path')==str(dest)):
                need(pending is None,'unsettled report action')
                pending=b
            elif pending and b.get('type')=='tool_result' and b['tool_use_id']==pending['id']:
                result=event.get('tool_use_result')
                need(b.get('is_error',False) is False and type(result) is dict
                     and result.get('filePath')==str(dest) and result.get('userModified') is False,
                     'unconfirmed report change')
                args=pending['input']
                if pending['name']=='Write':
                    need(content is None and set(args)=={'file_path','content'}
                         and result.get('content')==args['content'] and result.get('type')=='create',
                         'different report creation')
                    _review_write_result(result,dest,b)
                    content=args['content']
                else:
                    before,after=args['old_string'],args['new_string']
                    need(content and not edits and before and content.count(before)==1 and before!=after
                         and set(args)=={'file_path','old_string','new_string','replace_all'}
                         and args['replace_all'] is False and result.get('originalFile')==content
                         and result.get('oldString')==before and result.get('newString')==after
                         and result.get('replaceAll') is False and result.get('structuredPatch'),
                         'unconfirmed report edit')
                    content=content.replace(before,after,1)
                    edits+=1
                pending=None
    need(pending is None and content and raw(snapshot/report)==content.encode()
         and archive in content and times[3].timestamp()<= (snapshot/report).stat().st_mtime+1
         and sha(log)==first['stream'],'missing authored report')
    log=line/'rounds'/('author-r%d.jsonl'%second['n'])
    events=[json.loads(s) for s in raw(log).splitlines()]
    result=events[-1]['result']
    need(sha(log)==second['stream'] and result.startswith('**IMPLEMENT REPORT**')
         and archive in result and events[-1]['num_turns']==1 and events[-2]['type']=='assistant'
         and events[-2]['message']['content']==[dict(type='text',text=result)]
         and all(e['type'] in ('system','assistant','result') for e in events),
         'different text-only report')


def _archived_gateway(line,role,n):
    """Validate a completed history without dispatching a role or repeating a trial."""
    line=Path(line)
    need(type(n) is int and n>0 and role in ('author','reviewer') and
         (line/'PUBLISH-HOLD').is_file() and not (line/'PUBLISHED').exists(),'local role pair required')
    pointer=line/('session.'+role)
    other=line/('session.'+('author' if role=='reviewer' else 'reviewer'))
    observed={pointer:sha(pointer),other:sha(other)}
    sid=raw(pointer).decode().strip()
    need(sid and raw(other).strip() and sid!=raw(other).decode().strip(),'distinct identities required')
    records=[];streams=[];inputs=set();times=[];seen=set()
    # Inspect the additional local cuts only to select the parser. Each
    # dispatch needs its own receipts. A mixed implementation return also
    # requires the frozen rejected handoff and a subsequent held review.
    middle=line/'rounds'/f'{role}-r{n+1}.jsonl'
    observed[middle]=sha(middle)
    split=role=='author' and _is_local_disconnect(middle)
    expected=(1,0)
    if split:
        third=line/'rounds'/f'{role}-r{n+2}.jsonl'
        observed[third]=sha(third)
        expected=(1,1,1,0) if _is_local_disconnect(third) else (1,1,0)
    for offset,rc in enumerate(expected):
        number=n+offset
        key=f'{role}-r{number}'
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        src=prompt.with_suffix('.source')
        link=prompt.with_suffix('.binding.json')
        stream=line/'rounds'/(key+'.jsonl')
        meta=stream.with_suffix('.meta')
        binding=json.loads(raw(link))
        name=binding['original']
        pattern=r'[di][1-9]\d*\.txt' if role=='author' else r'(?:review-d|audit-i)[1-9]\d*\.txt'
        need(re.fullmatch(pattern,name) and binding.get('source')==src.name and
             sha(src)==binding['original_sha256'],'unbound gateway role dispatch')
        for f in (prompt,src,link,stream,meta,line/'in'/name):
            observed.setdefault(f,sha(f))
        row=dict(role=role,n=number,rc=rc,stage=Path(name).stem.split('-')[-1],
                 prompt=observed[prompt],stream=observed[stream],meta=observed[meta],session=observed[pointer])
        prior=len(seen)
        local=offset>0 and rc==1
        if len(expected)==4:
            need(name.startswith('i'),'too many mixed candidate interruptions')
        bound,when=_transport_bound(line,row,sid,seen,gateway=not local,disconnect=local)
        if split:
            need(len(seen)>prior,'mixed gateway segment without tools')
        inputs.add(bound);times.extend(when);records.append(row)
        streams.append((len(seen)-prior,row['stream']))
    need(len(inputs)==1 and times==sorted(times) and all(sha(f)==h for f,h in observed.items()),
         'mixed, overlapping or unstable gateway history')
    if split and records[0]['stage'].startswith('i'):
        _held_author_return(line,records,streams,times,gateway=True)
    elif not streams[1][0]:
        _closed_report(line,records,times)
    return dict(approves=False,kind='closed_gateway',stage=records[0]['stage'],
                records=records,streams=streams)


def _refused_shell(request,event,reply):
    """Only a linked command denial recorded before execution is conclusive."""
    ident=request.get('id')
    body=reply.get('content')
    return (request.get('type')=='tool_use' and request.get('name')=='Bash'
            and isinstance(ident,str) and ident and reply.get('tool_use_id')==ident
            and isinstance(request.get('input'),dict) and isinstance(request['input'].get('command'),str)
            and request['input']['command'].strip() and request['input'].get('run_in_background',False) is False
            and reply.get('type')=='tool_result' and reply.get('is_error') is True
            and isinstance(body,str) and body.startswith((
                'Dangerous rm operation detected in ', 'Dangerous rm operation detected: ',
                'This command passes a shell -c script that '))
            and event.get('tool_use_result')=='Error: '+body
            and event.get('tool_result_meta')==[dict(id=ident,non_execution_kind='user-rejected',
                                                    permission_decision=dict(decision='reject',source='config'))])


def _disconnect_tool(request,event,reply):
    """Treat a stopped or background command as unresolved, even if it returned some text."""
    result=event.get('tool_use_result')
    if request.get('name')=='Bash':
        need(request['input'].get('run_in_background',False) is False,'background role command')
        if reply.get('is_error',False) is False:
            need(type(result) is dict and result.get('interrupted') is False
                 and not result.get('backgroundTaskId'),'no completed role command receipt')
        else:
            need(isinstance(reply.get('content'),str) and result=='Error: '+reply['content']
                 and (re.match(r'^Exit code [1-9]\d*\b',reply['content']) or
                      _refused_shell(request,event,reply)),'uncertain role command')
    elif reply.get('is_error',False) is not False:
        need(_typed_refusal(reply,event,request,disconnect=True) or
             (request.get('name')=='Read' and _closed_tool(reply,event,request)),
             'uncertain role file operation')


def _held_author_return(line,records,streams,times,*,gateway=False):
    """Bind extended disconnects to a frozen return and refused handoff.

    This exception is not available during execution, in candidate work,
    during summary failures or for an unsigned attempt to retry a call.
    """
    first=records[0]['n'];label=records[0]['stage']
    sizes=(3,4) if gateway else (4,)
    need(re.fullmatch(r'i[1-9]\d*',label) and len(records) in sizes
         and len(streams)==len(records) and len(times)==2*len(records)
         and all(e['role']=='author' and e['stage']==label and e['n']==first+j for j,e in enumerate(records))
         and [e['rc'] for e in records]==[1]*(len(records)-1)+[0] and all(s[0]>0 for s in streams),
         'unexpected extended author return')
    later='i'+str(int(label[1:])+1)
    data,prior,archive=_initial_gate(line,label)
    nxt,other,again=_initial_gate(line,later)
    version=data['version']
    need(nxt['version']==version and again==archive and other>prior>=0
         and data['author']==dict(records[-1],tools=streams[-1][0])
         and data['report']==sha(line/'snap'/label/(label+'-report.md'))
         and nxt['report']==sha(line/'snap'/later/(later+'-report.md')),
         'extended return is not the frozen author')
    gates=line/'gates'
    review=line/'review'
    rejection=gates/(label+'-rejected.txt')
    error=f'trace-continuity author-r{first} unresolved-author-interruption'
    need(raw(rejection).decode().splitlines()==['TRIAL rejected','ValueError station history check FAIL '+error]
         and times[-1].timestamp()<=(gates/(label+'-audit.json')).stat().st_mtime
         <=(review/(label+'-TRIAL')).stat().st_mtime<=rejection.stat().st_mtime
         <=(gates/(later+'-audit.json')).stat().st_mtime<=(review/(later+'-BLOCKED')).stat().st_mtime,
         'wrong extended return handoff')
    for stage,decision in ((label,'TRIAL'),(later,'BLOCKED')):
        path=gates/(stage+'-permit.json')
        need(not path.is_symlink() and not path.exists(),'held stage has a permit')
        for verdict in ('READY','BLOCKED','REVISE','TRIAL','ABANDON'):
            path=review/(stage+'-'+verdict)
            if verdict==decision:
                need(re.match(r'^'+verdict+r'\b',raw(path).decode()),'wrong extended return marker')
            else:need(not path.is_symlink() and not path.exists(),'conflicting extended decision')
        opinion=raw(review/(stage+'-findings.md')).decode()
        request=raw(review/(stage+'-request.md')).decode()
        signed=[s for s in opinion.splitlines() if s.strip().startswith('PUBLIC_')]
        if gateway and decision=='BLOCKED' and not signed:
            # A blocked reviewer may deliberately withhold the trial signature.
            # Both notes must independently identify the same archive and
            # rejected interruption. This never grants a trial permit.
            for note in (opinion,request):
                need(re.search(r'(?<![0-9A-Za-z])'+archive+r'(?![0-9A-Za-z])',note)
                     and set(re.findall(r'author-r\d+ unresolved-author-interruption',note))=={f'author-r{first} unresolved-author-interruption'}
                     and re.findall(r'\bMUSTFIX_COUNT\s*=\s*(\d+)\b',note)==['0'],
                     'unbound unsigned hold')
        else:
            need(signed==['PUBLIC_TRIAL '+archive] and request.strip(),'different extended opinion')
    _later_review_only(line,later,version,archive,other+1)


def _closed_disconnect(line,role,n,*,review_summary=False):
    """Bind closed tool receipts and, where present, consecutive failed summaries."""
    need(not review_summary or role=='reviewer','unexpected summary role')
    need(role in ('author','reviewer') and type(n) is int and n>0 and
         (line/'PUBLISH-HOLD').is_file() and not (line/'PUBLISHED').exists(),'local role history required')
    pointer=line/('session.'+role)
    other='reviewer' if role=='author' else 'author'
    sid=raw(pointer).decode().strip()
    other_sid=raw(line/('session.'+other)).decode().strip()
    need(sid and other_sid and sid!=other_sid,'missing distinct session')
    observed={};seen=set();times=[];inputs=set();records=[];streams=[]
    compact=False;quiet=0;initial=None
    # A third cut is confined to the frozen, rejected author handoff below.
    extended=False
    for number in range(n,n+4+_MAX_QUIET_COMPACTIONS):
        key=f'{role}-r{number}'
        prompt=line/'in'/('with-inbox-'+key+'.txt')
        src=prompt.with_suffix('.source')
        link=prompt.with_suffix('.binding.json')
        stream=line/'rounds'/(key+'.jsonl')
        meta=stream.with_suffix('.meta')
        m=ROLE_META.fullmatch(raw(meta).decode().strip())
        need(m and m[3] in ('0','1') and (number!=n or m[3]=='1'),'bad disconnect status')
        rc=int(m[3])
        binding=json.loads(raw(link))
        name=binding['original']
        pattern=r'[di][1-9]\d*\.txt' if role=='author' else r'(?:review-d|audit-i)[1-9]\d*\.txt'
        need(re.fullmatch(pattern,name) and binding.get('source')==src.name
             and sha(src)==binding['original_sha256'],'unbound role continuation')
        for f in (prompt,src,link,stream,meta,pointer,line/('session.'+other),line/'in'/name):
            observed.setdefault(f,sha(f))
        row=dict(role=role,n=number,rc=rc,stage=Path(name).stem.split('-')[-1],
                 prompt=observed[prompt],stream=observed[stream],meta=observed[meta],session=observed[pointer])
        prior=len(seen)
        summary=None
        if review_summary and number==n:
            compact=True
            summary='active'
            label=row['stage']
            if label.startswith('i') and (line/'review'/(label+'-TRIAL')).is_file():
                initial=label
        elif compact:
            quiet+=rc
            need(quiet<=_MAX_QUIET_COMPACTIONS,'unresolved summary after local disconnect')
            summary='idle' if rc else 'active'
        elif rc and role=='author' and number>n and not _is_local_disconnect(stream):
            # A separate typed summary failure can follow a local stream cut.
            # Validate this segment and the entire continuation in one pass.
            compact=True
            summary='active'
        else:
            if number-n>=2 and rc:
                need(role=='author' and number==n+2 and row['stage'].startswith('i'),
                     'too many consecutive local disconnects')
                extended=True
        bound,when=_transport_bound(line,row,sid,seen,disconnect=True,summary=summary,
                                    probe_label=initial if number==n else None)
        inputs.add(bound);times.extend(when);records.append(row)
        streams.append((len(seen)-prior,row['stream']))
        if rc==0:break
    else:raise ValueError('unfinished local disconnect chain')
    need(len(inputs)==1 and times==sorted(times) and all(sha(f)==h for f,h in observed.items()),
         'mixed, overlapping or unstable disconnect records')
    if review_summary:
        need(records[0]['stage'].startswith('i') and quiet>0 and len(records)==quiet+2,
             'not a completed review summary')
        # The middle dispatches contain no actions or opinion. All decisive
        # records must come from the single completed reviewer dispatch.
        times=times[:2]+times[-2:]
    if extended:
        need(not compact,'unexpected compaction after third author disconnect')
        _held_author_return(line,records,streams,times)
    if role=='reviewer' and records[0]['stage'].startswith('i'):
        need(review_summary or len(records)==2,'not a single interrupted final review')
        if initial:
            proof=_rejected_initial(line,initial,n,times,streams,compacted=True)
        elif (line/'review'/(records[0]['stage']+'-TRIAL')).is_file():
            proof=_rejected_initial(line,records[0]['stage'],n,times,streams,disconnected=True)
        else:
            proof=_rejected_final(line,records[0]['stage'],n,times,streams,after_disconnect=True)
        return dict(proof,kind='retired_disconnect',segments=records)
    return dict(approves=False,kind='closed_disconnect',stage=records[0]['stage'],
                records=records,streams=streams)


def _transport_part(path,sid,seen,failed,internal=False,role_dir=None,*,candidate_error=False,retired_summary=False,
                    output_error=False,disconnect=False,gateway=False):
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    checked=inspect(path,sid)
    need(not checked['retry'],'unexpected solver retry')
    init=0;last=None;prior=None;errors=0;compacting=False;pending={}
    tail=[];recovered=None;resumed=False
    with path.open('rb') as f:
        for i,line in enumerate(f):
            need(line.endswith(b'\n'),'partial role record')
            prior=last
            last=json.loads(line)
            if gateway:
                need(last.get('session_id')==sid,'different gateway session')
                if failed:
                    if last.get('is_api_error_message') and last.get('api_error')=='connection_failed':
                        need(recovered is None,'multiple local cuts before gateway interruption')
                        _disconnect_message(last,between_calls=True)
                        recovered=last
                    tail.append(last)
                    if len(tail)>12:tail.pop(0)
            if disconnect:
                status=(last.get('type')=='system' and last.get('subtype')=='api_retry'
                        and ((last.get('error')=='unknown' and last.get('error_status') is None)
                             or (last.get('error')=='rate_limit' and last.get('error_status')==429
                                 and type(last.get('error_status')) is int and last.get('max_retries')==10
                                 and type(last.get('retry_delay_ms')) is int and last['retry_delay_ms']>0))
                        and 'message' not in last and type(last.get('attempt')) is int
                        and type(last.get('max_retries')) is int and 0<last['attempt']<=last['max_retries'])
                need(last.get('session_id')==sid and
                     (not last.get('error') or last.get('is_api_error_message') is True or status),
                     'unbound disconnect event')
            if last.get('is_api_error_message'):errors+=1
            if (last.get('type')=='system' and last.get('subtype')=='status' and
                    last.get('status')=='compacting' and init==1):compacting=True
            if last['type']=='system' and last.get('subtype')=='init':
                need(i==0,'misplaced session start')
                init+=1
            if last['type'] not in ('assistant','user'):continue
            for b in last['message']['content']:
                if not isinstance(b,dict):continue
                if b.get('type')=='tool_use':
                    need(b['id'] not in seen,'reused request across continuation')
                    seen.add(b['id']);pending[b['id']]=b
                elif b.get('type')=='tool_result':
                    request=pending.pop(b['tool_use_id'])
                    refused_edit=gateway and _unmatched_edit(b,last,request,role_dir)
                    if (disconnect or gateway) and not refused_edit:
                        _disconnect_tool(request,last,b)
                    if gateway and recovered is not None and b.get('is_error',False) is False:
                        resumed=True
                    if candidate_error:
                        need(b.get('is_error',False) is False,'candidate tool failed')
                        if request.get('name')=='Bash':
                            result=last.get('tool_use_result')
                            need(isinstance(result,dict) and result.get('interrupted') is False
                                 and request['input'].get('run_in_background',False) is False
                                 and not result.get('backgroundTaskId'),'candidate command not closed')
                    need(_closed_tool(b,last,request) or refused_edit or
                         (not internal and not candidate_error and _typed_refusal(
                             b,last,request,disconnect=disconnect or gateway)) or
                         (not failed and not internal and not candidate_error and _unmatched_edit(b,last,request,role_dir)),
                         'unresolved tool outcome')
    need(init==1 and last and last['type']=='result','incomplete role segment')
    if gateway:
        need(not (internal or candidate_error or retired_summary or output_error or pending or disconnect)
             and checked['http'] is None and checked['success']==(not failed)
             and last.get('subtype')=='success' and type(last.get('num_turns')) is int
             and last['num_turns']>0 and errors==int(failed)+int(resumed)
             and (recovered is None or resumed),'invalid gateway role terminal')
        if failed:
            need(prior and len(tail)==12,'incomplete gateway attempts')
            _tokenplan_terminal(prior,last,tail[:-2])
        else:
            need(last.get('terminal_reason')=='completed'
                 and last.get('stop_reason')=='end_turn' and not last.get('api_error')
                 and last.get('api_error_status') is None,'uncompleted gateway continuation')
        return
    if disconnect:
        need(not (internal or candidate_error or retired_summary or output_error or pending)
             and errors==int(failed) and checked['http'] is None and checked['success']==(not failed)
             and checked['tools']>0 and last.get('subtype')=='success'
             and type(last.get('num_turns')) is int and last['num_turns']>0,'unresolved role disconnect')
        if failed:
            _disconnect_terminal(prior,last)
        else:
            need(last.get('terminal_reason')=='completed' and last.get('stop_reason')=='end_turn'
                 and not last.get('api_error') and last.get('api_error_status') is None,'uncompleted role continuation')
        return
    if output_error:
        need(not pending and errors==int(failed) and failed==internal and not candidate_error,
             'open or mixed author interruption')
    if retired_summary:
        need(not failed and not internal and not candidate_error and not errors and not pending
             and checked['success'] and checked['tools']==0 and last.get('terminal_reason')=='completed'
             and type(last.get('num_turns')) is int and last['num_turns']==1
             and isinstance(last.get('result'),str) and last['result'].strip()
             and last.get('api_error_status') is None,'invalid superseded reviewer summary')
        return
    if candidate_error:
        need(not pending and not internal and errors==int(failed) and role_dir is not None,
             'open or ambiguous candidate continuation')
        if failed:
            need(prior and not compacting,'unexpected candidate interruption')
            _closed_candidate_message(prior,last,checked)
            return
    if internal:
        need(failed and errors==1 and compacting and prior,'expected an interrupted author record')
        if output_error:
            _output_message(prior,last,checked)
        else:
            _internal_message(prior,last,checked)
    elif failed:
        code=last.get('api_error_status')
        need(type(code) is int and code in (502,503,504) and checked['http']==code and
             last.get('terminal_reason')=='api_error' and last['is_error'] is True,'not a transport interruption')
    else:
        need(checked['success'] and last.get('terminal_reason')=='completed' and checked['tools']>0,
             'continuation was not completed')


def _transport_bound(line,record,sid,seen,internal=False,*,summary=None,candidate_error=False,retired_summary=False,
                     output_error=False,disconnect=False,probe_label=None,gateway=False,held=False):
    role=record['role'];n=record['n']
    key=role+'-r'+str(n)
    prompt=line/'in'/('with-inbox-'+key+'.txt')
    link=prompt.with_suffix('.binding.json')
    folder=line/'rounds'
    meta=folder/(key+'.meta')
    stream=folder/(key+'.jsonl')
    m=ROLE_META.fullmatch(raw(meta).decode().strip())
    need(m and m[1]==role and m[2]==str(n) and int(m[3])==record['rc'] and m[6]==sid
         and m[7]==('no' if n==1 else sid) and Path(m[9])==prompt and 'result=success ' in m[8],
         'role, round, session or input mismatch')
    binding=json.loads(raw(link))
    name=binding['original']
    pattern=r'[di][1-9]\d*\.txt' if role=='author' else r'(?:review-d|audit-i)[1-9]\d*\.txt'
    need(re.fullmatch(pattern,name) and Path(name).stem.split('-')[-1]==record['stage']
         and binding['role']==role and type(binding['round']) is int and binding['round']==n and
         binding['original_sha256']==sha(line/'in'/name) and binding['prompt_sha256']==record['prompt']==sha(prompt),
         'unbound continuation prompt')
    need(not output_error or (role=='author' and summary is None and not candidate_error),
         'not a native author interruption')
    need(not retired_summary or (role=='reviewer' and summary is None),'unexpected retired summary')
    if summary is None:
        _transport_part(stream,sid,seen,record['rc']==1,internal=internal,retired_summary=retired_summary,output_error=output_error,
                        # A typed, unexecuted Edit in a completed reviewer return
                        # is restricted to that round's own probe directory.
                        role_dir=(line/'work' if role=='author' else
                                  line/'review/ws'/record['stage'] if gateway and record['rc']==0
                                  and name.startswith('audit-i') else None),
                        candidate_error=candidate_error,
                        disconnect=disconnect,gateway=gateway)
    else:
        need(not gateway,'unexpected gateway summary')
        review=role=='reviewer' and disconnect and name.startswith('audit-i')
        need((role=='author' or review) and not internal and summary in ('idle','active'),'unexpected summary')
        _summarized_part(stream,sid,record['rc']==0,seen,summary_only=summary=='idle',author=not review,
                         author_drop=disconnect and not review,review_drop=review,probe_label=probe_label,held=held)
    need(record['stream']==sha(stream) and record['meta']==sha(meta)
         and record['session']==sha(line/('session.'+role)),'changed role evidence')
    times=[datetime.datetime.fromisoformat(x) for x in (m[4],m[5])]
    return (name,binding['original_sha256']),times


def _frozen_source(prompt, original):
    """The compact P19 prompt has an immutable input sidecar, not an inline suffix."""
    record=json.loads(raw(prompt.with_suffix('.binding.json')))
    source=prompt.with_suffix('.source')
    need(record.get('source')==source.name and record['original']==original.name and
         record['original_sha256']==sha(original)==sha(source) and
         record['prompt_sha256']==sha(prompt),'changed frozen compact input')
    return record


def native_revision(line,label,author_n):
    """Verify that a later author actually received the earlier review in a native prompt."""
    line=Path(line)
    need(re.fullmatch(r'i[1-9]\d*',label) and type(author_n) is int and author_n>1 and
         (line/'PUBLISH-HOLD').is_file() and not (line/'PUBLISHED').exists(),'local prior review only')
    k=int(label[1:])
    need(k<int(raw(line/'IROUND')),'current review cannot be retired')
    after='i'+str(k+1)
    original=line/'in'/(after+'.txt')
    key='author-r'+str(author_n)
    prompt=line/'in'/('with-inbox-'+key+'.txt')
    bound=_frozen_source(prompt,original)
    info=json.loads(raw(line/'intake.json'))
    body=raw(prompt).decode()
    request=raw(line/'review'/(label+'-request.md')).decode()
    reference=f'review/{label}-findings.md、{label}-request.md'
    # workspace.prompt.compose incorporates up to 4800 characters of the request
    # and points at the full findings/request, independently of the input snapshot.
    need(bound['role']=='author' and type(bound['round']) is int and bound['round']==author_n
         and body.startswith(f"# P19 工作区合成 | {line.name} | {info['pipeline']} | {after} | author\n")
         and request.strip() and reference in body and request[:4800] in body.split(reference,1)[1],
         'missing native revision request')
    meta=line/'rounds'/(key+'.meta')
    match=ROLE_META.fullmatch(raw(meta).decode().strip())
    sid=raw(line/'session.author').decode().strip()
    need(match and match[1]=='author' and match[2]==str(author_n) and match[3] in ('0','1') and
         sid and sid==match[6]==match[7] and sid!=raw(line/'session.reviewer').decode().strip()
         and 'result=success ' in match[8] and Path(match[9])==prompt and
         original.stat().st_mtime_ns<=meta.stat().st_mtime_ns,'wrong receiving author')
    return after


def _initial_gate(line,label):
    gate=line/'gates'/(label+'-workspace.json')
    audit=json.loads(raw(line/'gates'/(label+'-audit.json')))
    data=json.loads(raw(gate))
    need(sha(gate)==audit['gate'] and type(audit['reviewer_prior']) is int and
         data['status']=='PASS' and data['phase']=='initial','expected bound initial gate')
    _,archive=_sealed_archive(line,label,data)
    return data,audit['reviewer_prior'],archive


def _retired_group(line,group,slots,markers):
    """Prior rejected initial review only. Never supply a verdict or a trial permit."""
    label=group[0]['stage']
    k=int(label[1:])
    need(k<int(raw(line/'IROUND')),'current failure')
    after='i'+str(k+1)
    gate,prior,archive=_initial_gate(line,label)
    later,last,replacement=_initial_gate(line,after)
    need([v['n'] for v in group]==list(range(prior+1,last+1)),'incomplete reviewer interval')
    # Only the two historical terminal failures, a one-turn summary, or a fresh
    # dispatch after exactly two logged retries plus an exhausted failure.
    exits=tuple(r['rc'] for r in group)
    need(exits in ((1,1),(1,0),(1,1,0),(1,1,1,0)),'unexpected retired group')
    author=later['author']
    received=slots.get(('author',author['n']))
    need(received and author.get('tools',0)>0 and author['stage']==after and
         author['role']=='author' and author['rc']==0 and
         {k:v for k,v in author.items() if k!='tools'}==received,'missing later author gate')
    native_revision(line,label,author['n'])
    stream=line/'rounds'/('author-r%d.jsonl'%author['n'])
    inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
    check=inspect(stream,raw(line/'session.author').decode().strip())
    need(check['success'] and not check['retry'] and check['tools']==author['tools'] and
         received['stream']==sha(stream) and received['meta']==sha(stream.with_suffix('.meta')) and
         received['session']==sha(line/'session.author') and
         received['prompt']==sha(line/'in'/('with-inbox-author-r%d.txt'%author['n'])),
         'changed receiving author record')
    review=line/'review'
    request=review/(label+'-request.md')
    findings=review/(label+'-findings.md')
    follow=line/'in'/(after+'.txt')
    marks=[p for p in review.glob(label+'-*') if p.name.split('-',1)[1] not in ('findings.md','request.md')]
    need(len(marks)==1 and raw(findings).strip() and raw(request).strip(),'ambiguous retired review')
    marker=marks[0]
    raw(marker)
    denied=line/'gates'/(label+'-rejected.txt')
    if marker.name==label+'-REVISE':
        need(not denied.exists() and not denied.is_symlink() and exits!=(1,1,1,0)
             and archive!=replacement and int(later['version'][1:])>int(gate['version'][1:]),
             'revision did not supersede the original')
        if exits==(1,1):
            need(raw(request).strip() in raw(follow),'missing full revision handoff')
    else:
        reason={(1,0):'incomplete reviewer tool history',
                (1,1,0):'incomplete reviewer tool history',
                (1,1,1,0):'review history: wrong continuation order'}.get(exits)
        need(reason and marker.name==label+'-TRIAL' and archive==replacement and
             gate['version']==later['version'] and
             raw(denied).decode().splitlines()==['TRIAL rejected','ValueError '+reason] and
             ('ValueError '+reason) in raw(follow).decode() and
             marker.stat().st_mtime_ns<=denied.stat().st_mtime_ns<=follow.stat().st_mtime_ns,
             'missing explicit trial rejection')
    permit=line/'author-trials'/(archive+'.permit.json')
    if permit.exists() or permit.is_symlink():
        decision=json.loads(raw(permit))
        need(marker.name==label+'-TRIAL' and decision['archive_sha256']==archive and
             decision['version']==gate['version'] and decision['task']==line.name and
             type(decision['round']) is int and decision['round']>k and
             decision['round']<=int(raw(line/'IROUND')) and
             decision['review_sha256']==sha(review/('i%d-findings.md'%decision['round'])),
             'retired review cannot issue a permit')
    else:
        need(not (line/'public-trials'/archive).exists() and
             not (line/'public-trials'/archive).is_symlink(),'trial without later permit')
    sid=raw(line/'session.reviewer').decode().strip()
    need(sid and sid!=raw(line/'session.author').decode().strip(),'independent sessions required')
    seen=set();times=[];taken=set();last_pos=-1
    for pos,row in enumerate(group):
        key=('reviewer',row['n'])
        if row['rc'] and pos<2:
            retry,offset=markers.get(key,(None,-1))
            need(retry==pos+1 and offset>last_pos,'wrong retired retry order')
            taken.add(key);last_pos=offset
        else:
            need(key not in markers,'unexpected retry beyond budget')
        prompt=line/'in'/('with-inbox-reviewer-r%d.txt'%row['n'])
        _frozen_source(prompt,line/'in'/('audit-'+label+'.txt'))
        summary=not row['rc'] and exits!=(1,1,1,0)
        before=len(seen)
        _,when=_transport_bound(line,row,sid,seen,retired_summary=summary)
        need(summary or len(seen)>before,'missing tools in prior review')
        times.extend(when)
    meta=line/'rounds'/('reviewer-r%d.meta'%last)
    audit=line/'gates'/(label+'-audit.json')
    need(times==sorted(times) and meta.stat().st_mtime_ns<=follow.stat().st_mtime_ns and
         all(audit.stat().st_mtime_ns<=p.stat().st_mtime_ns<=meta.stat().st_mtime_ns and
             any(a.timestamp()<=p.stat().st_mtime<b.timestamp()+1
                 for a,b in zip(times[::2],times[1::2]))
             for p in (marker,request,findings)),'unordered retired reviewer evidence')
    return taken


def _retired_candidate(line,row,slots):
    if row['role']!='reviewer' or not re.fullmatch(r'i[1-9]\d*',row.get('stage') or ''):
        return None
    group=sorted([r for r in slots.values() if r['role']=='reviewer' and r['stage']==row['stage']],
                 key=lambda r:r['n'])
    if row!=group[0]:
        return None
    exits=tuple(v['rc'] for v in group)
    if exits in ((1,1),(1,1,1,0)):
        return group
    if exits in ((1,0),(1,1,0)):
        stream=line/'rounds'/('reviewer-r%d.jsonl'%group[-1]['n'])
        inspect=runpy.run_path(str(Path(__file__).with_name('transport_check.py')))['inspect_stream']
        if inspect(stream,raw(line/'session.reviewer').decode().strip())['tools']==0:
            return group
    return None



def check_continuations(line,records):
    """Validate logged P19 run_agent continuations without merging or reissuing any work."""
    line=Path(line)
    need((line/'PUBLISH-HOLD').is_file() and not (line/'PUBLISHED').exists(),'local role history required')
    log=line/'rounds/transport.log'
    data=raw(log) if log.exists() or log.is_symlink() else b''
    markers={}
    for pos,text in enumerate(data.decode().splitlines()):
        if not text.startswith('TRANSPORT '):continue
        m=TRANSPORT.fullmatch(text)
        need(m,'invalid transport marker')
        key=(m[1],int(m[2]))
        need(key not in markers,'duplicate transport marker')
        markers[key]=(int(m[3]),pos)
    slots={(e['role'],e['n']):e for e in records}
    consumed=set();resolved=set()
    need(len(slots)==len(records),'duplicate continuation record')
    for key,row in slots.items():
        if not row['rc'] or key in consumed or key in resolved:continue
        role,start=key
        if key in markers and (group:=_retired_candidate(line,row,slots)):
            keys={(role,r['n']) for r in group}
            need(not keys.intersection(resolved|consumed),'overlapping retired history')
            consumed.update(_retired_group(line,group,slots,markers))
            resolved.update(keys)
            continue
        if key not in markers:
            if role=='author' and row['rc']==1:
                entries=resumed_author(line,start)['records']
                keys=[(role,start+i) for i in range(len(entries))]
                need([slots.get(k) for k in keys]==entries and
                     not (set(keys) & (resolved|set(markers))),'changed author chain')
                resolved.update(keys)
            else:
                need(role=='reviewer' and row['rc']==1,'missing continuation log')
                history=retired_review(line,start)
                if history.get('kind') in ('closed_disconnect','retired_disconnect','closed_gateway','closed_local_role'):
                    entries=history.get('segments',history['records'])
                    keys=[(role,start+i) for i in range(len(entries))]
                    need([slots.get(k)for k in keys]==entries and
                         not (set(keys)&(resolved|set(markers))),'changed reviewer disconnect chain')
                    resolved.update(keys)
            continue
        sid=raw(line/('session.'+role)).decode().strip()
        need(sid and role in ('author','reviewer'),'missing role session')
        seen=set();times=[];inputs=set();last_pos=-1
        for offset in range(3):
            part=(role,start+offset)
            need(part in slots,'unfinished role continuation')
            entry=slots[part]
            need(entry['rc'] in (0,1),'unexpected exit status')
            if entry['rc']:
                marker=markers.get(part)
                need(marker and marker[0]==offset+1 and marker[1]>last_pos,'wrong continuation order')
                last_pos=marker[1]
                consumed.add(part)
            else:
                need(part not in markers,'retry after success')
            bound,when=_transport_bound(line,entry,sid,seen)
            inputs.add(bound);times.extend(when)
            if not entry['rc']:break
        else:raise ValueError('unfinished transport sequence')
        need(len(inputs)==1 and times==sorted(times),'mixed inputs or overlapping continuation')
    need(set(markers)==consumed and (not data or data==raw(log)),'unmatched or changing transport log')
