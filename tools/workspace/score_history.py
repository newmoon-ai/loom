"""Read-only, score-neutral history for a locked P19 admission list."""
from datetime import datetime
import os
import re
from .package import need, read, sha
from . import lanes


def stamp(value):
    dt = datetime.fromisoformat(value)
    need(dt.tzinfo is not None, 'expected a timestamp with offset')
    return dt


def previous_export(home, record, task, archive):
    # Older withdrawals predate the exported field. Reconstruct only from retained delivery evidence.
    marker, receipt, tree = home/'DELIVERED', home/'receipt.json', home/'delivery'
    existed = any(os.path.lexists(p) for p in (marker,receipt,tree))
    if 'exported' in record:
        need(record['exported'] is existed, 'withdrawal and retained files disagree')
    else:
        need(existed, 'ambiguous historical withdrawal')
    if existed:
        from p19_emit import file_set
        sha(marker)
        report = read(receipt)
        need(report['task']==task and report['archive']==archive and
             marker.read_text().split()[-1]==archive and
             record['prior']['files']==report['files']==file_set(tree) and
             report['files']['task.tar']==archive, 'historical delivery not bound to withdrawal')
    return existed


def disposition(root, line, grant, delivered, superseded):
    """Project evidence hashes only. Review comments can contain private material."""
    key = grant['archive_sha256']
    finding = root/'acceptance/qa'/line.name/(key+'.json')
    withdrawn = root/'acceptance/withdrawn'/line.name/key/'withdrawal.json'
    tag = 'i'+str(grant['round']+1)
    review = line/'review'
    response, marker = review/(tag+'-request.md'), review/(tag+'-REVISE')
    has = os.path.lexists
    if delivered:
        need(not superseded and not has(finding) and not has(withdrawn), 'delivery has conflicting disposition')
        return dict(disposition='delivered')
    if has(finding):
        q = read(finding)
        need(q['task']==line.name and q['archive']==key and q['version']==grant['version'] and
             type(q['issue']) is int and q['issue']>0, 'incorrect QA finding')
        result = dict(disposition='review_hold', finding_sha256=sha(finding), issue=q['issue'])
        if has(withdrawn):
            v = read(withdrawn)
            need(v['task']==line.name and v['archive']==key and v['version']==grant['version'] and
                 v['finding']==result['finding_sha256'] and v['issue']==q['issue'], 'unbound withdrawal')
            result.update(disposition='withdrawn', formerly_exported=previous_export(withdrawn.parent,v,line.name,key),
                          withdrawal_sha256=sha(withdrawn))
        return result
    need(not has(withdrawn), 'withdrawal without original review')
    if has(marker) and has(response):
        marker_digest, response_digest = sha(marker), sha(response)
        if key in response.read_text():
            return dict(disposition='reviewer_revision', marker_sha256=marker_digest,
                        request_sha256=response_digest)
    return dict(disposition='superseded_without_reason' if superseded else 'not_delivered')


def interruption(root,line,folder,start,binding,event):
    """Distinguish a recorded review stop from a correlation in an older log."""
    from . import trial
    exact=event.get('exception')=='PreSolveReviewHold'
    phase=event.get('phase')
    grant=start['permit']
    key=grant['archive_sha256']
    finding=root/'acceptance/qa'/line.name/(key+'.json')
    marker=dict(interruption_phase=phase)
    if (phase!='pre-solve' or event.get('exception') not in ('ValueError','PreSolveReviewHold')
        or event.get('first_failure') or event.get('failures') or not os.path.lexists(finding)
        or any(os.path.lexists(folder/n) for n in ('session','feedback.json','finished.json'))
        or not os.path.lexists(folder/'controls.json')):
        need(not exact,'unbound pre-solve review stop')
        return marker
    note=disposition(root,line,grant,False,False)
    need(note['disposition']=='review_hold','invalid disposition before solve')
    if not exact:
        # Legacy ValueError has no explicit causal attribution. Retain the original label.
        lo,hi=stamp(start['at']).timestamp(),stamp(event['at']).timestamp()+1
        if not (lo<=finding.stat().st_mtime<hi and lo<=(folder/'controls.json').stat().st_mtime<hi):
            return marker
    need(read(folder/'controls.json')==trial.controls(folder,binding,start['harbor']),
         'pre-solve control evidence changed')
    return dict(marker,**note,controls_sha256=sha(folder/'controls.json'),
                pre_solve_review='confirmed' if exact else 'associated')


def measure(root, line, info, item, folder):
    from . import trial, package, evidence
    from p19_author import paths
    key = folder.name
    need(re.fullmatch('[a-f0-9]{64}', key), 'invalid historical archive')
    start = read(folder/'started.json')
    g = start['permit']
    n, version = g['round'], g['version']
    need(type(n) is int and n>0 and start['harbor']=='0.23.0' and
         key==g['archive_sha256'] and line.name==g['task'], 'unbound historical attempt')
    pkg, dest = paths(line,version)
    binding = package.verify(pkg,dest,info,line.name)
    need(binding['archive_sha256']==key and trial.permit(line,version,binding)==g,
         'wrong historical package or permit')
    home = line/'author-trials'
    retired = home/('i'+str(n)+'.superseded.json')
    superseded = os.path.lexists(retired)
    permit = retired if superseded else home/'permit.json'
    need(read(permit)==g, 'missing original authorization')
    if superseded:
        active = read(home/'permit.json')
        need(active['round']>n and active['task']==line.name and active['archive_sha256']!=key and
             re.fullmatch('[a-f0-9]{64}',active['archive_sha256']) and
             read(home/(active['archive_sha256']+'.permit.json'))==active, 'broken authorization chain')
    delivered = item['accepted'] and item.get('archive')==key
    result = dict(task=line.name,adapter=item['adapter'],archive=key,version=version,
                  round=n,started_at=start['at'],state='running',delivered=delivered,
                  superseded=superseded,permit_sha256=sha(permit),start_sha256=sha(folder/'started.json'))
    stamp(start['at'])
    done, incident = folder/'finished.json', folder/'interruption.json'
    need(not (os.path.lexists(done) and os.path.lexists(incident)), 'conflicting terminal states')
    if os.path.lexists(done):
        # Reconstruct the controls, raw answer, regrade and immutable score, including retired packages.
        observed = trial.audit(line,version,binding)
        evidence.recovery_proof(line,version,key)
        result.update(state='measured',ended_at=read(done)['at'],terminal_sha256=sha(done),
                      passed=observed['passed'],tests=observed['tests'],reward=observed['reward'],
                      trial=observed['trial'],replay=observed['replay'],feedback_sha256=sha(folder/'feedback.json'))
        if delivered:
            need((result['passed'],result['tests'],result['reward'],result['trial'],result['replay'])==
                 (item['passed'],item['cases'],item['reward'],item['trial'],item['replay']), 'different delivered score')
        result.update(disposition(root,line,g,delivered,superseded))
    elif os.path.lexists(incident):
        event = read(incident)
        result.update(interruption(root,line,folder,start,binding,event))
        result.update(state='interrupted',ended_at=event['at'],terminal_sha256=sha(incident))
    if result['state']!='measured':
        need(not delivered, 'unmeasured delivery')
    if 'ended_at' in result:
        need(stamp(result['ended_at'])>=stamp(start['at']), 'reversed measurement times')
    return result


def line_history(root, item):
    import p19_input
    line = root/item['path']
    info = p19_input.check(line)
    need(info['pipeline']==item['adapter'] and line.name==item['task'], 'incorrect line')
    dirs = [f.parent for f in line.glob('public-trials/*/started.json')]
    need(len(dirs)==item['attempts'], 'started attempts changed during audit')
    records = sorted((measure(root,line,info,item,p) for p in dirs),key=lambda r:r['round'])
    need(all(a['round']<b['round'] and a['superseded'] and
             stamp(a['started_at'])<=stamp(b['started_at']) for a,b in zip(records,records[1:])),
         'ambiguous permit chronology')
    need(sum(r['delivered'] for r in records)==int(item['accepted']), 'missing delivery measurement')
    return records


def summarize(attempts, admissions):
    archives, trials, firsts, first_valid, delivered = set(), set(), set(), set(), set()
    for a in attempts:
        task = a['task']
        need(a['archive'] not in archives and a['state'] in ('measured','interrupted','running'),
             'duplicate or invalid attempt')
        archives.add(a['archive'])
        a['first_started'] = task not in firsts
        firsts.add(task)
        valid = a['state']=='measured'
        a['first_measured'] = valid and task not in first_valid
        if valid:
            need(type(a['passed']) is int and type(a['tests']) is int and
                 0<=a['passed']<=a['tests'] and a['tests']>0 and type(a['reward']) in (int,float) and
                 a['reward']==lanes.expected(lanes.by_name(task),a['passed'],a['tests']), 'invalid measured score')
            for key in ('trial','replay'):
                need(a[key] and a[key] not in trials, 'duplicate solver or regrade trial')
                trials.add(a[key])
            first_valid.add(task)
        else:
            need(not any(k in a for k in ('reward','tests','passed','replay','trial')) and
                 not a['delivered'], 'unmeasured attempts must have no score')
        if a['delivered']:
            need(task not in delivered, 'multiple delivered versions')
            delivered.add(task)
    def group(part):
        valid = [r for r in part if r['state']=='measured']
        counts=dict(started=len(part),measured=len(valid),full=sum(r['reward']==1 for r in valid),
                    zero=sum(r['reward']==0 for r in valid),delivered=sum(r['delivered'] for r in part))
        if any(lanes.by_name(a['task'])=='ratio' for a in part):
            counts['partial']=sum(0<r['reward']<1 for r in valid)
        return counts
    return dict(admissions=admissions,first_started=group([r for r in attempts if r['first_started']]),
                first_measured=group([r for r in attempts if r['first_measured']]),
                all_attempts=group(attempts),superseded=group([r for r in attempts if r['superseded']]),
                delivered=group([r for r in attempts if r['delivered']]),
                interrupted=sum(r['state']=='interrupted' for r in attempts),
                pre_solve_review=sum(r.get('pre_solve_review')=='confirmed' for r in attempts),
                related_review=sum(r.get('pre_solve_review')=='associated' for r in attempts),
                running=sum(r['state']=='running' for r in attempts),
                unexplained=sum(r.get('disposition')=='superseded_without_reason' for r in attempts))


def build(root, rows, workers=1):
    need(type(workers) is int and 1<=workers<=8, 'invalid audit worker count')
    if workers==1:
        by_line = [line_history(root,r) for r in rows]
    else:
        from concurrent.futures import ProcessPoolExecutor
        from itertools import repeat
        with ProcessPoolExecutor(max_workers=workers) as pool:
            by_line = list(pool.map(line_history,repeat(root),rows))
    attempts = [a for series in by_line for a in series]
    totals = {'total':summarize(attempts,len(rows))}
    for lane in sorted({i['adapter'] for i in rows}):
        totals[lane] = summarize([a for a in attempts if a['adapter']==lane],
                                 sum(r['adapter']==lane for r in rows))
    return dict(attempts=attempts,totals=totals)
