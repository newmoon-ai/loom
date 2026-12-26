"""Read-only comparison of exposed files against the reference and submitted changes.

A byte match is evidence to inspect, not a judgment about whether an exercise is solvable.
Never save file contents. This helper cannot authorize delivery or change scores.
"""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import tarfile
from .package import need, read, sha

SOURCE = frozenset(('.c','.cc','.cpp','.cxx','.h','.hpp','.cs','.go','.rs','.py','.pyi',
                    '.js','.jsx','.ts','.tsx','.rb','.java','.kt','.swift','.m','.pl',
                    '.r','.sh','.bash','.php','.lua','.scala','.ex','.zig','.sql','.proto'))


def digest(stream):
    h = hashlib.sha256()
    nonblank = False
    for data in iter(lambda:stream.read(1<<20),b''):
        h.update(data)
        nonblank = nonblank or bool(data.strip())
    return h.hexdigest(),nonblank


def snapshots(path,prefix,*,hidden=False):
    """Stream regular members without extracting the archive or following links."""
    result = {}
    support = {}
    with tarfile.open(path,'r|*') as tar:
        for member in tar:
            name = member.name
            parts = Path(name)
            need(not parts.is_absolute() and '..' not in parts.parts and str(parts)==name and not member.issym() and
                 not member.islnk() and (member.isfile() or member.isdir()), 'unsupported member')
            if not member.isfile():
                continue
            if name.startswith(prefix+'/'):
                rel = name[len(prefix)+1:]
                if '.git' in Path(rel).parts:
                    continue
                group = result
            elif hidden and name.startswith(('pkg/tests/','pkg/solution/')):
                group,rel = support,name
            else:
                continue
            need(rel and str(Path(rel))==rel and rel not in group,'duplicate or ambiguous file')
            with tar.extractfile(member) as f:
                checksum,nonblank = digest(f)
            group[rel] = (checksum,nonblank,member.size)
    need(result,'missing exposed files')
    return result,support


def observe(root,row,*,retained=False):
    from . import runner
    from p19_emit import file_set
    base = root/'local-results'/row['adapter']/row['task']
    if retained:
        base = root/'acceptance/withdrawn'/row['task']/row['archive']/'delivery'
    need(base.resolve()==base and file_set(base)==row['files'] and
         row['files']['task.tar']==row['archive'],'unbound delivery')
    public,support = snapshots(base/'task.tar','pkg/environment/workspace',hidden=True)
    answer,_ = snapshots(base/'rollout/run-001/submission.tar.gz','files/0')
    source = root/row['path']/'public-trials'/row['archive']
    oracle = read(source/'controls.json')['oracle']
    need(oracle['archive_sha256']==row['archive'] and oracle['valid'] is True and
         Path(oracle['trial']).name==oracle['trial'] and oracle['trial'] not in ('.','..',''),
         'reference task identity mismatch')
    trial = source/'jobs/oracle/job'/oracle['trial']
    seen = runner.native.collected(trial,runner.PERMITTED)
    need(set(seen)=={'/workspace'} and seen['/workspace'][1]==oracle['workspace_sha256'],
         'changed reference workspace')
    folder = seen['/workspace'][0]
    reference = {}
    for path in folder.rglob('*'):
        rel = path.relative_to(folder)
        if '.git' in rel.parts or not path.is_file():
            continue
        need(path.resolve()==path,'linked reference file')
        with path.open('rb') as f:
            checksum,nonblank = digest(f)
        reference[rel.as_posix()] = (checksum,nonblank,path.stat().st_size)
    need(file_set(base)==row['files'] and runner.native.tree_hash(folder)==oracle['workspace_sha256'],
         'materials changed during comparison')
    return dict(task=row['task'],repo=row['repo'],archive=row['archive'],
                public=public,support=support,answer=answer,reference=reference)


def analyze(items):
    items = sorted(items,key=lambda i:i['task'])
    repos = {x['task']:x['repo'] for x in items}
    need(len(repos)==len(items)==len({x['archive'] for x in items}), 'duplicate task or archive')
    links = {repo:repo for repo in repos.values()}
    def representative(repo):
        while links[repo]!=repo:
            repo = links[repo]
        return repo
    def connect(a,b):
        left,right = sorted((representative(a),representative(b)))
        links[right] = left
    exposed = defaultdict(list)
    for x in items:
        for path,(h,nonblank,size) in sorted(x['public'].items()):
            if nonblank:
                exposed[h].append((x['task'],path))
    counts = Counter()
    matches = []
    for x in items:
        for arm in ('answer','reference','support'):
            for path,(h,nonblank,size) in sorted(x[arm].items()):
                if not nonblank or (arm!='support' and x['public'].get(path)==(h,nonblank,size)):
                    continue
                is_source = Path(path).suffix.lower() in SOURCE
                for peer,other in exposed.get(h,()):
                    if peer==x['task']:
                        relation = 'same_task'
                    elif repos[peer]==x['repo']:
                        relation = 'same_repository'
                    else:
                        relation = 'different_repository'
                    code_match = is_source or Path(other).suffix.lower() in SOURCE
                    counts[arm,relation,code_match]+=1
                    # Restored public test files are frequent. Keep their counts separate from answer changes.
                    if arm=='support' and (not path.startswith('pkg/solution/') or peer!=x['task']):
                        continue
                    if arm!='support' and relation=='different_repository' and code_match:
                        connect(x['repo'],repos[peer])
                    if relation!='same_task' and not code_match:
                        continue
                    matches.append(dict(task=x['task'],peer=peer,arm=arm,path=path,exposed_path=other,
                                        relation=relation,source=code_match,size=size,sha256=h))
    groups = [dict(task=x['task'],archive=x['archive'],repo=x['repo'],
                   group=representative(x['repo'])) for x in items]
    totals = [dict(arm=k,relation=r,source=s,pairs=n) for (k,r,s),n in sorted(counts.items())]
    return dict(tasks=groups,counts=totals,review=matches,algorithm='exact-file-v1',
                limitations=['source suffix list','no nested archive expansion','no semantic similarity'])


def build(root,rows):
    return analyze(observe(root,r) for r in rows if r['accepted'])


def training_links(data,rows):
    """Bind directed file overlaps to this exact accepted roster, without disclosing file bodies."""
    selected=[r for r in rows if r['accepted']]
    by_task={r['task']:r for r in selected}
    by_group={}
    repos={}
    links={}
    for member in data['tasks']:
        k=member['task']
        g=member['group']
        need(k in by_task and k not in by_group and isinstance(g,str) and g.strip() and
             member['repo']==by_task[k]['repo'] and member['archive']==by_task[k]['archive'],'stale split source')
        need(repos.setdefault(member['repo'],g)==g,'same repository split across groups')
        by_group[k]=g
        links[k]=dict(reference_file_matches=set(),submission_file_matches=set(),public_file_matches_for=set())
    need(set(by_group)==set(by_task) and len(selected)==len(by_task),'missing or repeated split member')
    for item in data['review']:
        if not item['source'] or item['arm']=='support':continue
        k,other=item['task'],item['peer']
        need(k in links and other in links and item['arm'] in ('reference','answer'),'unknown split evidence')
        if k==other:continue
        need(by_group[k]==by_group[other],'changed source file present in a different split group')
        field='reference_file_matches' if item['arm']=='reference' else 'submission_file_matches'
        links[k][field].add(other)
        links[other]['public_file_matches_for'].add(k)
    counts=Counter(by_group.values())
    return {k:dict(source_group=by_group[k],source_group_size=counts[by_group[k]],
                   **{name:sorted(ids) for name,ids in links[k].items()}) for k in sorted(links)}


def verify_split(links,assignments):
    """Validate a complete task ID -> split label mapping against one freshly audited cohort."""
    need(isinstance(assignments,dict) and set(assignments)==set(links),'split assignments must match accepted tasks')
    targets={}
    for k,item in links.items():
        name=assignments[k]
        g=item['source_group']
        need(isinstance(name,str) and name and name.strip()==name,'split names must be nonempty strings')
        need(targets.setdefault(g,name)==name,'source group assigned to multiple splits: '+g)
        for field in ('reference_file_matches','submission_file_matches','public_file_matches_for'):
            need(all(peer in assignments and assignments[peer]==name for peer in item[field]),'file overlap across splits')
    return dict(tasks=dict(sorted(Counter(assignments.values()).items())),
                groups=dict(sorted(Counter(targets.values()).items())))
