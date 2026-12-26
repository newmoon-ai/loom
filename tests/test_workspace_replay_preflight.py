"""An empty Docker preflight is distinct from a replay, a solver, or an unknown outcome."""
from pathlib import Path
import json
import subprocess
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import docker_admission, harbor, layer_replay, package, runner
from workspace import replay_preflight as start, regrade_recovery as recovery


@pytest.fixture
def case(tmp_path, monkeypatch):
    home = tmp_path/"session/eval"
    work = home.parent
    for d in (home/"task", home/"submitted", work/"solve/task", work/"captured"):
        d.mkdir(parents=True)
    (home/"offline.yaml").write_text("offline")
    (work/"solve/offline.yaml").write_text("offline")
    (home/"forge_task_agent.py").write_text(layer_replay.plugin())
    answer = work/"captured/submission.tar.gz"
    answer.write_bytes(b"answer")
    trace = answer.with_name("session.jsonl")
    trace.write_bytes(b"trace")
    archive = tmp_path/"task.tar"
    archive.write_bytes(b"task")
    binding = dict(archive_sha256=package.sha(archive), task_name="terminal-bench/p19-02-example")
    meta = dict(binding, trial="original", task_checksum="checksum",
                submission_sha256=package.sha(answer), session_sha256=package.sha(trace),
                workspace_sha256="workspace")
    (work/"solve.json").write_text(json.dumps(meta))
    def unpack(path,dest,allowed,task,digest):
        assert path==answer and allowed==runner.PERMITTED
        assert task==binding["task_name"] and digest==binding["archive_sha256"]
        dest.mkdir()
        return dict(trial="original", task_checksum="checksum"), {"/workspace":"workspace"}
    monkeypatch.setattr(runner, "unpack_workspace", unpack)
    monkeypatch.setattr(harbor, "engine_ready", lambda: None)
    monkeypatch.setattr(docker_admission, "before_trial", lambda: None)
    return home, answer, archive, binding


def exercise(case, monkeypatch, calls, *, repeat=False, mutate=None):
    home, answer, archive, binding = case
    command = start.command(home)
    def run(cmd, **kwargs):
        assert cmd == command and kwargs["check"] is True
        assert kwargs["cwd"] == home
        calls.append(tuple(cmd))
        if len(calls)==1 or repeat:
            kwargs["stdout"].write(start.DIAGNOSTIC)
            kwargs["stdout"].flush()
            if mutate is not None:
                mutate()
            raise subprocess.CalledProcessError(1,cmd)
        kwargs["stdout"].write(b"new launch")
    monkeypatch.setattr(start.sp, "run", run)
    start.run(command, {}, home, answer, archive, binding)


def test_one_confirmed_start_and_old_diagnostic(case,monkeypatch):
    calls=[]
    exercise(case,monkeypatch,calls)
    home=case[0]
    assert len(calls)==2 and calls[0]==calls[1]
    assert "forge_task_agent:Submission" in calls[0]
    assert (home/"harbor-preflight.log").read_bytes()==start.DIAGNOSTIC
    assert (home/"harbor.log").read_bytes()==b"new launch"


def test_second_failure_stops(case,monkeypatch):
    calls=[]
    with pytest.raises(subprocess.CalledProcessError):
        exercise(case,monkeypatch,calls,repeat=True)
    assert len(calls)==2
    assert not start.closed(case[0])


@pytest.mark.parametrize("kind",[
    "job","log","extra","trace","answer","task","config","plugin","recovery","hardlink",
    "symlink","submitted","unhealthy","space","late-job","archive",
])
def test_unconfirmed_or_changed_replay_never_starts(case,monkeypatch,kind):
    home,answer,archive,binding=case
    calls=[]
    def change():
        def fail():
            raise ValueError("unavailable")
        if kind=="job":(home/"job").mkdir()
        elif kind=="log":
            with (home/"harbor.log").open("ab") as out:out.write(b"more")
        elif kind=="extra":(home/"unexpected").touch()
        elif kind=="trace":answer.with_name("session.jsonl").write_text("new")
        elif kind=="answer":answer.write_text("changed")
        elif kind=="task":(home/"task/new").touch()
        elif kind=="config":(home/"offline.yaml").write_text("different")
        elif kind=="plugin":(home/"forge_task_agent.py").write_text("different")
        elif kind=="recovery":(home.parent.parent/"recovery").mkdir()
        elif kind=="hardlink":(home/"submitted/also").hardlink_to(answer)
        elif kind=="symlink":(home/"task/link").symlink_to(answer)
        elif kind=="submitted":(home/"submitted/a").touch()
        elif kind=="unhealthy":monkeypatch.setattr(harbor,"engine_ready",fail)
        elif kind=="space":monkeypatch.setattr(docker_admission,"before_trial",fail)
        elif kind=="late-job":monkeypatch.setattr(harbor,"engine_ready",lambda:(home/"job").mkdir())
        elif kind=="archive":archive.write_bytes(b"other")
        else:raise AssertionError(kind)
    with pytest.raises((ValueError,subprocess.CalledProcessError)):
        exercise(case,monkeypatch,calls,mutate=change)
    assert len(calls)==1
    assert (home/"harbor.log").is_file() and not (home/"harbor-preflight.log").exists()


@pytest.mark.parametrize("kind",["solver","wrong-cmd","wrong-plugin","different-code","no-answer","invalid-log"])
def test_restart_is_for_regrade_only(case,kind):
    home,answer,_,_=case
    cmd=start.command(home)
    bad=list(cmd)
    if kind=="solver":home=home.rename(home.parent/"solve2")
    if kind=="wrong-cmd":bad.append("--other")
    if kind=="wrong-plugin":cmd[cmd.index("forge_task_agent:Submission")]="forge_task_agent:RecordedClaude"
    if kind=="no-answer":answer=None
    (home/"harbor.log").write_bytes(start.DIAGNOSTIC+(b"extra" if kind=="invalid-log" else b""))
    assert not start.may_restart(home,cmd,subprocess.CalledProcessError(2 if kind=="different-code" else 1,bad),answer)


@pytest.mark.parametrize("kind",["ok","different","duplicate","solver","wrong-role","success","mixed","new-version"])
def test_operator_binds_author_call_and_exact_result(case,kind):
    home,_,_,_=case
    command=start.command(home)
    if kind=="different":command.append("--something")
    if kind=="solver":command[5]="forge_task_agent:RecordedClaude"
    info=f"Exit code 1\nCalledProcessError: Command '{command}' returned non-zero exit status 1."
    if kind=="mixed":info+="\nmore"
    req=dict(type="tool_use",name="Bash",id="call",input={"command":recovery._COMMAND+"v2"})
    result=dict(type="tool_result",tool_use_id="call",content=info,is_error=kind!="success")
    rows=[dict(type="assistant",session_id="s",timestamp="2026-01-02T03:04:05Z",message=dict(content=[req])),
          dict(type="user",session_id="s",timestamp="2026-01-02T03:08:05Z",message=dict(content=[result]),
               tool_use_result="Error: "+info)]
    if kind=="duplicate":rows*=2
    if kind=="wrong-role":rows[-1]["session_id"]="other"
    path=home.parent/"author.jsonl"
    path.write_text("".join(json.dumps(r)+"\n" for r in rows))
    def perform():
        return recovery.timeout_pair(path,"s","v3" if kind=="new-version" else "v2",prestart=home)
    if kind=="ok":assert len(perform())==2
    else:
        with pytest.raises(ValueError):perform()


@pytest.mark.parametrize('fault',['ok','other','timeout','session','different','no-home','duplicate'])
def test_prelaunch_needs_exact_interruption_result(case,fault):
    home,_,_,_=case
    path=home.parent/'author.jsonl'
    command=recovery._COMMAND+'v2'
    req=dict(type='tool_use',name='Bash',id='call',input={'command':command})
    if fault=='timeout':req['input']['timeout']=5000
    if fault=='different':req['input']['command']+=' --retry'
    info='Exit code 1\ntrace\nValueError: expected one completed trial'
    if fault=='other':info+='\nRuntimeError'
    result=dict(type='tool_result',tool_use_id='call',content=info,is_error=True)
    rows=[dict(type='assistant',session_id='s',timestamp='2026-01-02T03:04:05Z',message=dict(content=[req])),
          dict(type='user',session_id='s',timestamp='2026-01-02T03:08:05Z',message=dict(content=[result]),
               tool_use_result='Error: '+info)]
    if fault=='session':rows[-1]['session_id']='another'
    if fault=='duplicate':rows*=2
    path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    def perform():
        return recovery.timeout_pair(path,'s','v2',prestart=None if fault=='no-home' else home,buildkit=True)
    if fault=='ok':assert len(perform())==2
    else:
        with pytest.raises(ValueError):perform()


@pytest.mark.parametrize('bad',['ok','other','timeout','session','different','no-home','duplicate','build',
                                'late','early','retry','combined','missing','unbound'])
def test_exact_runtime_context_exit_is_distinct_from_a_build_or_timeout(case,bad):
    home,_,_,_=case
    path=home.parent/'author.jsonl'
    call=dict(type='tool_use',name='Bash',id='call',input={'command':recovery._COMMAND+'v2'})
    if bad=='timeout':call['input']['timeout']=5000
    if bad=='different':call['input']['command']+=' --retry'
    info='Exit code 1\nsetup\nValueError: replay requires matching isolated solver context'
    if bad=='other':info+='\nRuntimeError'
    if bad=='build':info='Exit code 1\nValueError: expected one completed trial'
    if bad=='retry':info=info+'\n'+info
    answer=dict(type='tool_result',tool_use_id='call',content=info,is_error=True)
    rows=[dict(type='assistant',session_id='s',timestamp='2026-01-02T03:04:05.123Z',message=dict(content=[call])),
          dict(type='user',session_id='s',timestamp='2026-01-02T03:08:05.234Z',message=dict(content=[answer]),
               tool_use_result='Error: '+info)]
    if bad=='session':rows[-1]['session_id']='another'
    if bad=='duplicate':rows*=2
    if bad=='missing':rows.pop()
    stamp={'late':'03:08:06Z','early':'03:04:04Z','unbound':'03:08:05'}.get(bad,'03:08:05Z')
    path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    def perform():
        return recovery.timeout_pair(path,'s','v2',prestart=None if bad=='no-home' else home,
                                     buildkit=bad=='combined',runtime_at='2026-01-02T'+stamp)
    if bad=='ok':assert len(perform())==2
    else:
        with pytest.raises(ValueError):perform()


@pytest.mark.parametrize('bad',['ok','job','log','layer','plugin','offline','link','network','dns',
                                'task','manifest','base','runtime','extra','tag','single','foreign','replay',
                                'different-answer','build','submission','solver'])
def test_interrupted_runtime_setup_proves_both_bases_and_no_replay(tmp_path,monkeypatch,bad):
    from workspace import toolchains, station_image
    task='p19-01-example__app'
    archive='4'*64
    session=tmp_path/task/'public-trials'/archive/'session'
    solve=session/'solve'
    home=session/'eval'
    key='python' if bad=='single' else 'php'
    for folder in (home,solve):
        pkg=folder/'task/pkg'
        (pkg/'environment/workspace').mkdir(parents=True)
        (pkg/'environment/Dockerfile').write_text('FROM example\n')
        (pkg/'task.toml').write_text('[loom]\ntoolchain="'+key+'"\n')
    setting=toolchains.settings(key)
    path=solve/'offline.yaml'
    args=toolchains.build_args(setting)
    main=dict(network_mode='none',dns=['127.0.0.1'],image=station_image.tag(solve,'solve',setting),
              build=dict(args=args,network='none'))
    if bad=='network':main['build']['network']='default'
    if bad=='dns':main['dns']=[]
    if bad=='base':args['TOOLCHAIN_BASE']='other'
    if bad=='runtime':args.pop('RUNTIME_BASE')
    if bad=='extra':args['EXTRA']='1'
    if bad=='tag':main['image']='other'
    package.save(path,{'services':{'main':main}})
    if bad=='job':(home/'job').mkdir()
    for label,name in [('log','harbor.log'),('layer','layer-ready.json'),('plugin','forge_task_agent.py'),
                       ('offline','offline.yaml')]:
        if bad==label:(home/name).write_text('unexpected')
    if bad=='task':(home/'task/pkg/environment/workspace/extra').touch()
    if bad=='link':(home/'task/pkg/environment/extra').symlink_to(path)
    answer=session/'captured/submission.tar.gz'
    answer.parent.mkdir()
    answer.write_bytes(b'original')
    (home/'submitted').mkdir()
    meta=dict(trial='solver',task_name='terminal-bench/'+task,archive_sha256=archive,
              submission_sha256=package.sha(answer),workspace_sha256='workspace',task_checksum='checksum')
    package.save(session/'solve.json',meta)
    if bad=='foreign':meta['task_name']+='-wrong'
    if bad=='solver':meta['trial']='other'
    if bad=='submission':answer.write_bytes(b'changed')
    if bad=='different-answer':(home/'submitted/other').touch()
    def unpack(path,dest,allowed,name,digest):
        assert path==answer and allowed==runner.PERMITTED
        dest.mkdir()
        return dict(trial='other' if bad=='replay' else 'solver',
                    task_checksum='different' if bad=='manifest' else 'checksum'),{'/workspace':'workspace'}
    monkeypatch.setattr(runner,'unpack_workspace',unpack)
    def inspect(folder):
        return start.original(folder,solve,meta,answer,runtime=True,build_failure=path if bad=='build' else None)
    if bad=='ok':
        before=runner.native.tree_hash(home)
        report=inspect(home)
        assert report['trial'] is None and report['tree']==before and report['diagnostic']==package.sha(path)
        retained=tmp_path/'interrupted-eval'
        home.rename(retained)
        assert inspect(retained)==report
    else:
        with pytest.raises(ValueError):inspect(home)


@pytest.mark.parametrize("change",[
    "none","repeat","network","build","base","dns","extra","image","target","copy","solve-volume",
    "wrong-flag","wrong-loader","retained-loader","task-change","modified","linked","duplicate","started",
])
def test_preflight_on_anonymous_workspace_replay(case,monkeypatch,change):
    from workspace import toolchains
    home,answer,archive,binding=case
    solve=home.parent/"solve"
    args=dict(TOOLCHAIN_BASE="p19-public/local:sha-abcdef")
    monkeypatch.setattr(toolchains,"selected",lambda _: "local")
    monkeypatch.setattr(toolchains,"settings",lambda _: {})
    monkeypatch.setattr(toolchains,"build_args",lambda _: dict(args))
    base=dict(network_mode="none",dns=["127.0.0.1"],build=dict(args=dict(args),network="none"))
    (solve/"offline.yaml").write_text(json.dumps(dict(services=dict(main=base))))
    main=dict(base,volumes=[dict(type="volume",target="/workspace",volume=dict(nocopy=True))])
    data=dict(services=dict(main=main))
    cmd=start.command(home,retained=change=="wrong-flag")
    if change=="network":main["network_mode"]="host"
    if change=="build":main["build"]["network"]="host"
    if change=="base":main["build"]["args"]["TOOLCHAIN_BASE"]="other"
    if change=="dns":main["dns"]=[]
    if change=="extra":data["services"]["other"]={}
    if change=="image":main["image"]="other"
    if change=="target":main["volumes"][0]["target"]="/tmp"
    if change=="copy":main["volumes"][0]["volume"]["nocopy"]=False
    if change=="solve-volume":(solve/"offline.yaml").write_text(json.dumps(data))
    if change=="task-change":(home/"task/new").touch()
    if change=="modified":answer.write_bytes(b"changed")
    if change=="linked":(solve/"other").hardlink_to(solve/"offline.yaml")
    config=json.dumps(data)
    if change=="duplicate":config=config.replace('{"services":','{"services": {}, "services":')
    (home/"offline.yaml").write_text(config)
    if change!="retained-loader":
        (home/"forge_task_agent.py").write_text("different" if change=="wrong-loader" else runner.PLUGIN)
    calls=[]
    def run(argv,**kwargs):
        calls.append(tuple(argv))
        assert argv==cmd and kwargs["cwd"]==home and kwargs["check"] is True
        if change=="started":(home/"job").mkdir()
        if len(calls)==1 or change=="repeat":
            kwargs["stdout"].write(start.DIAGNOSTIC)
            raise subprocess.CalledProcessError(1,argv)
        kwargs["stdout"].write(b"new launch")
    monkeypatch.setattr(start.sp,"run",run)
    if change=="none":
        start.run(cmd,{},home,answer,archive,binding)
    else:
        with pytest.raises((ValueError,subprocess.CalledProcessError)):
            start.run(cmd,{},home,answer,archive,binding)
    if change in ("none","repeat"):
        assert calls==[tuple(cmd)]*2 and "--no-delete" not in cmd
        assert (home/"harbor-preflight.log").read_bytes()==start.DIAGNOSTIC
    else:
        assert len(calls)==1 and not (home/"harbor-preflight.log").exists()
