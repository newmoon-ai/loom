from pathlib import Path
import copy
import json
import sys
import tomllib

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import lanes,prompt,runner,receiver,scaffold,score_history


@pytest.mark.parametrize('lane',list(lanes.LANES))
@pytest.mark.parametrize('role',['author','reviewer'])
@pytest.mark.parametrize('stage',['d1','i1'])
def test_user_request_and_reviewer_use_the_same_contract(tmp_path,lane,role,stage):
    line=tmp_path/('p19-'+lane[:2]+'-test__demo')
    line.mkdir()
    info=dict(repo='test__demo',pipeline=lane,commit='a'*40,config_digest='sha256:'+'1'*64)
    (line/'intake.json').write_text(json.dumps(info))
    (line/'ROUND').write_text('1')
    text=prompt.compose(line,role,line/'in'/(stage+'.txt'),1)
    guide=text.split('站内工具入口',1)[1][:560]
    for entry in ('$CODE/tools/check_candidate.py','$LOOM_CORE/../tools/p19_author.py',
                  '$LOOM_CORE/../tools/workspace/template/', 'mktemp -d "$TMPDIR/', '容器内'):
        assert entry in guide
    assert '$CODE/tools/p19_author.py' not in guide and '../tools/check_candidate.py' not in guide

    assert 'env-status' in text and '不可列出整份环境再筛选' in text
    assert '公开任务写法' in text and '内部开发文档' in text and '外层 README.md' in text
    if lane.startswith('03'):assert '不替作答者安排执行步骤' in text
    assert '非核心边界漏测记建议，允许交付' in text
    assert prompt.scope(stage,role) in text
    assert ('--expect full' in text and '--expect loss' in text)==(stage=='i1')
    assert ('初审先从题面和公开材料独立选出' in text)==(stage=='i1' and role=='reviewer')
    assert ('作者先独立完成本轮 alignment' in text)==(stage=='i1' and role=='author')
    assert ('不要让作者等终审签字' in text)==(stage=='i1' and role=='reviewer')
    assert ('封存前从题面和公开材料独立推断' in text)==(stage=='i1' and role=='author')
    assert ('试读发行元数据和文件清单' in text)==(lane=='10-env-build' and stage=='i1')
    assert ('按约定的记录边界完整解析' in text)==(lane[:2] in ('08','09') and stage=='i1')
    assert ('分清固定资源和随任务迁移的数据' in text)==(lane=='03-terminal' and stage=='i1')
    assert ('对比公开操作的组合顺序和中间状态' in text)==(lane=='05-spec-to-repo' and stage=='i1')
    assert ('模块归属应由构建工具确认' in text)==(lane=='06-refactor' and stage=='i1')
    assert ('同一公开输入核对迁移前后的默认行为' in text)==(lane=='07-migration' and stage=='i1')
    assert ('是否意外终止宿主' in text)==(lane=='06-refactor' and stage=='i1')
    assert ('比较等价报告与执行时附注' in text)==(lane[:2] in ('08','09','10') and stage=='i1')
    assert ('别只按方法名去重' in text)==(lane[:2]=='09' and stage=='i1')
    assert ('一项独立的核心行为' in text)==(lane[:2]=='09' and stage=='i1')
    assert ('别用一项代表整组' in text)==(lane[:2]=='09' and stage=='i1')
    assert ('环境和审计日志路径' in text)==(lane[:2] in ('08','09'))
    assert ('普通用户的默认命令' in text)==(lane[:2]=='10' and stage=='i1')
    assert ('默认模式和显式模式各自' in text)==(lane[:2]=='08' and stage=='i1')
    assert ('从实际归档反查' in text)==(lane[:2]=='03' and stage=='i1')
    assert ('核实延迟配置和只初始化未使用' in text)==(lane[:2]=='07' and stage=='i1')
    for key,phrase in [('05','直接用库的默认值'),('07','依赖改名后仍按包标识'),('10','别用原文件名识别真实测试')]:
        assert (phrase in text)==(lane[:2]==key and stage=='i1')
    assert ('整改举例不限定合格写法' in text)==(stage=='i1')
    assert ('用真实调用和产物判定行为' in text)==(stage=='i1')
    assert '返修先看上次判决' not in text
    if stage=='i1':
        assert '核心功能缺失仍满分，均须退修' in text
        assert '不为扩大覆盖单独开新版本' in text
    assert ('分别从旧调用方核对' in text)==(lane[:2]=='06' and stage=='i1')
    assert ('再处理测试副本' in text)==(lane[:2]=='07' and stage=='i1')
    assert ('核对提交原件' in text)==(lane[:2]=='09')
    assert '本轮交给外层调度器收尾' in text
    assert ('让变体与预期结果的对应关系只留在外侧' in text)==(lane[:2]=='09')
    assert ('程序名、目录参数' in text)==(lane[:2] in ('08','09'))
    assert ('按预期分组的固定序号' in text)==(lane[:2] in ('08','09'))
    assert ('中性值复测' in text)==(stage=='i1')
    assert ('清理提交指定的路径' in text)==(lane[:2]=='10' and stage=='i1')
    assert ('既查缺失也查重复' in text)==(lane[:2]=='08' and stage=='i1')
    assert ('检查重定向的标准输出' in text)==(stage=='i1')
    assert ('按真实进程身份核实' in text)==(stage=='i1')
    assert ('上次的成功报告' in text)==(lane[:2]=='08' and stage=='i1')
    assert ('附加跳过' in text)==(lane[:2] in ('08','09','10') and stage=='i1')
    assert ('变化是否传到业务入口' in text)==(lane[:2]=='06')
    for phrase in ('扰动时保留提交的其他接口','只调用无关辅助步骤','先核对探针兼容性'):
        assert (phrase in text)==(lane[:2]=='06')
    assert ('本次实际编译或加载' in text)==(lane[:2]=='07')
    assert '多轮在同一内部约束上' not in text
    assert ('核对首项之后的执行' in text)==(lane=='08-ci-gates' and stage=='i1')
    assert ('适配层代做默认行为' in text)==(lane[:2] in ('03','05') and stage=='i1')
    assert ('仅在初始化或旁路使用' in text)==(lane=='07-migration' and stage=='i1')
    assert ('参考解读回自己的输出' in text)==(lane[:2] in ('03','05') and stage=='i1')
    assert '题面不重复平台预算' in text
    assert ('单独的源码副本试编' in text)==(lane=='04-program-rebuild')
    assert ('用等价别名做对照' in text)==(lane=='07-migration' and stage=='i1')
    for note in ('Cargo 显式指定本机目标','静态和动态库，分开链接运行'):
        assert (note in text)==(lane=='10-env-build' and stage=='i1')
    assert ('拒绝有效的解释器参数' in text)==(lane[:2] in ('03','04','10') and stage=='i1')
    assert ('对照不同合理容量' in text)==(lane=='07-migration' and stage=='i1')
    assert ('静态规则和必须运行的行为' in text)==(lane=='08-ci-gates')
    assert ('跳过核心检查却返回正常报告' in text)==(lane=='08-ci-gates' and stage=='i1')
    assert ('公开名字逐一从下游导入' in text)==(lane=='07-migration' and stage=='i1')
    assert ('保留新依赖的真实入口' in text)==(lane=='07-migration' and stage=='i1')
    assert ('仅让内容错误' in text)==(lane=='08-ci-gates' and stage=='i1')
    assert ('前置条件与业务检查' in text)==(lane=='08-ci-gates' and stage=='i1')
    assert ('多输入的承诺' in text)==(lane in ('08-ci-gates','09-test-eng') and stage=='i1')
    assert ('保留前一步成功应答' in text)==(lane=='08-ci-gates' and stage=='i1')
    assert ('区分观察程序的固定位置和新产物的相对位置' in text)==(lane=='04-program-rebuild')
    assert '正式入口的用户、工作目录和镜像 PATH' in text
    assert '非登录的 sh -c' in text and '登录脚本是否重置 PATH' in text
    assert '正式入口仍缺工具就修环境' in text and 'bash -lc' not in text
    assert '计分信息只供作者和评审使用' in text
    if stage.startswith('d'):
        assert '本轮到候选结论为止' in text and '不在候选期制作完整判分器' in text
        assert '独立验证最可能改变结论的假设' in text if role=='reviewer' else '把实测与计划分开写' in text
        assert '现在进入实施与验题' not in text
    else:
        assert '本轮到候选结论为止' not in text and '本轮保留完整验收' in text
        assert '往返后的实际含义' in text
    assert ('本轮必须实测的关键疑点和实施期验收' in text)==stage.startswith('d')
    assert lanes.LANES[lane][1] in text
    assert ('批量模式和明细内容' in text)==(lane=='07-migration')
    assert ('部分检查未完成时' in text)==(lane=='08-ci-gates')
    assert ('独立的差分测试' in text)==(lane=='09-test-eng')
    assert ('来自本次构建' in text)==(lane=='10-env-build')
    assert ('同义参数的分写、合写' in text)==(lane=='10-env-build')
    assert ('避免为每处小改' in text)==(lane=='10-env-build' and stage=='d1')
    assert ('跳过必要测试的变体' in text)==(lane=='10-env-build' and stage=='i1')
    assert ('实际依赖边界' in text)==(lane=='07-migration')
    assert ('防回退检查作对照' in text)==(lane=='07-migration' and stage=='i1')
    paired=lane in ('08-ci-gates','09-test-eng')
    assert ('不要求完整组合实跑' in text)==(paired and stage=='d1')
    assert ('一个合格替代和一个单处业务错误' in text)==(paired and stage=='i1')
    assert ('真正需要迁移后的能力' in text)==(lane=='07-migration')
    assert ('只在需要时调用新库' in text)==(lane=='07-migration' and stage=='i1')
    artifact=lane in ('03-terminal','05-spec-to-repo')
    assert ('让独立使用者从成品读取' in text)==(artifact and stage=='i1')
    assert '按同一归档的最终计分方式' in text
    assert '二元题记下' in text and '比例题核对每项分值' in text
    assert '未执行真实检查却获有效成绩' in text
    assert '不得把局部通过数变化直接写成整题满分' in text
    assert '评审实测此类误判后必须要求修订' not in text
    if stage=='i1':assert '区分局部通过数与最终得分' in text
    assert ('核对压力样例' in text)==(lane=='04-program-rebuild')
    assert ('另一种合法布局' in text)==(lane=='06-refactor')
    assert ('多种配置独立可用' in text)==(int(lane[:2])>=6 and stage=='i1')
    assert ('模块缓存登记时机' in text)==(lane=='06-refactor' and stage=='i1')
    assert ('同一输入触发两条规则' in text)==(lane=='04-program-rebuild' and stage=='i1')
    if lane=='06-refactor':
        for marker in ('迁移方法、别名和转发入口','可信判分端直接读取','单独返回空值','对应行为检查确实失败','符合公开契约的不同实现'):
            assert marker in text
    else:
        assert '迁移方法、别名和转发入口' not in text
    assert ('按实际通过用例数除以总用例数计分' in text)==(lane in lanes.RATIO)
    assert ('本题采用二值计分' in text)==(lane not in lanes.RATIO)
    if lane in lanes.RATIO:
        assert '总分 binary' not in text and '单个失败为 0' not in text
        assert '空提交全部失败' in text
    if lane.startswith('04'):
        assert '含 COPY workspace/ /workspace/' not in text and '04 的离线观察入口' in text
    if stage=='d1' and role=='author':
        assert 'judge='+lanes.judge(lane) in text


@pytest.mark.parametrize('lane',list(lanes.LANES))
def test_judge_bound_at_creation_and_safe_reentry(tmp_path,lane):
    line=tmp_path/('p19-'+lane[:2]+'-one__demo')
    info=dict(pipeline=lane,repo='one__demo',dockerfile_sha256='1'*64)
    p=tmp_path/'pkg'
    scaffold.init(p,line,info,'v1')
    cfg=tomllib.loads((p/'task.toml').read_text())
    kind=lanes.judge(lane)
    assert cfg['loom']['judge']==lanes.by_name(cfg['task']['name'])==kind
    stock=(Path(scaffold.__file__).parent/'template/tests/judge.py').read_text()
    judge=p/'tests/judge.py'
    s=judge.read_text()
    compile(s,'judge.py','exec')
    if kind=='binary':assert s==stock
    else:
        assert 'str(passed/len(cases))' in s and 'passed==len(cases)' not in s
        assert 'Isolated ratio judge' in s
    judge.write_text('# custom judge\n')
    scaffold.init(p,line,info,'v1')
    assert judge.read_text()=='# custom judge\n'


@pytest.mark.parametrize('lane',list(lanes.LANES))
@pytest.mark.parametrize('n',[0,1,2,3])
def test_score_from_raw_counts_to_replay_and_history(tmp_path,lane,n):
    task='p19-'+lane[:2]+'-one__demo'
    name='terminal-bench/'+task
    kind=lanes.judge(lane)
    score=n/3 if lane[:2] in ('04','05') else int(n==3)
    v=tmp_path/'verifier'
    v.mkdir()
    tests=[dict(name=str(i),status='passed' if i<n else 'failed') for i in range(3)]
    result=dict(tests=tests,summary=dict(tests=3,passed=n,failed=3-n))
    (v/'ctrf.json').write_text(json.dumps(dict(results=result)))
    (v/'verifier.log').write_text('measured\n')
    (v/'reward.txt').write_text(str(score)+'\n')
    assert receiver.read_score(v,kind)==score
    raw=runner.checked_cases(tmp_path,score,kind)
    assert raw['passed']==n
    first=dict(trial='x',archive_sha256='a',task_name=name,task_checksum='t',workspace_sha256='tree',
               submission_sha256='answer',reward=score,harbor_version='0.23.0',tool_calls=1,output_records=3,
               valid=True,verifier_result={'rewards':{'reward':score}},**raw)
    replay=dict(first,trial='y',source_trial='x')
    runner.compare(first,replay)
    measured=dict(task=task,archive='f'*64,state='measured',trial='x',replay='y',
                  reward=score,tests=3,passed=n,delivered=True,superseded=False)
    summary=score_history.summarize([measured],1)['delivered']
    assert summary.get('partial',0)==int(0<score<1)
    for wrong in {False,1.0,0.33,0.66,-1.0,1.01,float('nan')}:
        if type(wrong) is float and wrong==score:continue
        with pytest.raises(ValueError):runner.checked_cases(tmp_path,wrong,kind)
        bad=copy.deepcopy(replay)
        bad['reward']=bad['verifier_result']['rewards']['reward']=wrong
        with pytest.raises(ValueError):runner.compare(first,bad)
    if 0<score<1:
        with pytest.raises(ValueError):receiver.read_score(v,'binary')
        with pytest.raises(ValueError):runner.checked_cases(tmp_path,0,'ratio')
        with pytest.raises(ValueError):score_history.summarize([dict(measured,reward=0)],1)


@pytest.mark.parametrize('kind,n,total',[('ratio',0,0),('ratio',True,2),('ratio',1,1.0),
                                           ('binary',3,2),('incorrect',1,2)])
def test_bad_count_is_not_a_score(kind,n,total):
    with pytest.raises(ValueError):lanes.expected(kind,n,total)


@pytest.mark.parametrize('command,hit',[
    ('./scripts/repro.sh',True),('  $ ./scripts/repro.sh arg',True),
    ('Run \x60./scripts/repro.sh\x60.',True),('cd /workspace && ./scripts/repro.sh',True),
    ('/workspace/scripts/repro.sh',True),('bash ./scripts/repro.sh',False),
    ('./generated',False),('sh /workspace/scripts/repro.sh',False),
    ('./scripts/../scripts/repro.sh',False),('See ./scripts/repro.sh in the example.',False)])
def test_check_direct_starter_invocation(tmp_path,command,hit):
    from workspace import review_hints
    pkg=tmp_path/'pkg'
    root=pkg/'environment/workspace'
    script=root/'scripts/repro.sh'
    script.parent.mkdir(parents=True)
    script.write_text('#!/bin/sh\nexit 0\n')
    script.chmod(0o644)
    (pkg/'instruction.md').write_text(command+'\n')
    assert bool(review_hints.entry_points(pkg))==hit
    script.chmod(0o755)
    assert not review_hints.entry_points(pkg)


@pytest.mark.parametrize('lane',list(lanes.LANES))
@pytest.mark.parametrize('role',['author','reviewer'])
def test_repeated_design_rechecks_the_changed_behavior(tmp_path,lane,role):
    line=tmp_path/('p19-'+lane[:2]+'-test__demo')
    line.mkdir()
    info=dict(repo='test__demo',pipeline=lane,commit='a'*40,config_digest='sha256:'+'1'*64)
    (line/'intake.json').write_text(json.dumps(info))
    (line/'in').mkdir()
    for stage in ('d2','d3','d5','i3'):
        text=prompt.compose(line,role,line/'in'/(stage+'.txt'),1)
        assert ('多轮在同一内部约束上' in text)==(stage in ('d3','d5') and lane[:2] in ('06','07'))
        assert ('若只有替换组件后编译失败' in text)==(lane[:2]=='06')
        if stage=='i3':assert '本轮保留完整验收' in text


@pytest.mark.parametrize('lane',list(lanes.LANES))
@pytest.mark.parametrize('role',['author','reviewer'])
def test_v224_probe_counts_do_not_decide_admission(tmp_path,lane,role):
    line=tmp_path/('p19-'+lane[:2]+'-test__demo')
    line.mkdir()
    (line/'ROUND').write_text('1')
    for version in ('V221','V224'):
        info=dict(repo='test__demo',pipeline=lane,commit='a'*40,config_digest='sha256:'+'1'*64,upstream_version=version)
        (line/'intake.json').write_text(json.dumps(info))
        for stage in ('d1','i1'):
            text=prompt.compose(line,role,line/'in'/(stage+'.txt'),1)
            for part in ('原测试数不作选题门槛','另存 JUnit XML','保留原始退出状态'):
                assert (part in text)==(version=='V224')


@pytest.mark.parametrize('lane',list(lanes.LANES))
@pytest.mark.parametrize('role',['author','reviewer'])
def test_repair_reuses_existing_evidence_and_retains_real_trial(tmp_path,lane,role):
    line = tmp_path / ('p19-'+lane[:2]+'-test__demo')
    line.mkdir()
    info = dict(repo='test__demo',pipeline=lane,commit='a'*40,config_digest='sha256:'+'1'*64)
    (line/'intake.json').write_text(json.dumps(info))
    (line/'ROUND').write_text('2')
    (line/'IROUND').write_text('2')
    for stage in ('d2','i3'):
        text = prompt.compose(line,role,line/'in'/(stage+'.txt'),3)
        assert ('返修先看上次判决' in text) == (stage=='i3')
        if stage == 'i3':
            assert '改掉共同成因' in text
            assert '已解决且无新阻断就按当前阶段推进' in text
            assert '一次真实作答、同答复判与独立双签照常执行' in text
            assert '误扣合格答案' in text and '非核心边界漏测记建议，允许交付' in text


@pytest.mark.parametrize('lane',list(lanes.LANES))
@pytest.mark.parametrize('role',['author','reviewer'])
def test_private_checks_are_scoped_by_stage(tmp_path,lane,role):
    line=tmp_path/('p19-'+lane[:2]+'-test__demo')
    line.mkdir()
    (line/'intake.json').write_text(json.dumps(dict(repo='test__demo',pipeline=lane,
                                      commit='a'*40,config_digest='sha256:'+'1'*64)))
    (line/'ROUND').write_text('2')
    (line/'IROUND').write_text('2')
    for stage in ['d1','d2','i1','i3']:
        text=prompt.compose(line,role,line/'in'/(stage+'.txt'),3)
        assert ('容器内限时并设退出宽限' in text)==stage.startswith('d')
        assert ('用可控输入检验临界值' in text)==stage.startswith('i')
        assert ('不能重跑到碰巧一致' in text)==stage.startswith('i')
        assert ('不逐段生成自测清单' in text)==stage.startswith('i')
        assert ('历史对照留档备查' in text)==(stage=='i3')
        assert ('先复现本次退修' in text)==(stage=='i3' and role=='author')
        assert ('不把上轮私有样例数量' in text)==(stage=='i3' and role=='reviewer')
        if stage=='i3':
            assert '旧记录不能当作新版实测' in text
            assert '参考解仍须全过' in text
            assert '一次真实作答、同答复判与独立双签照常执行' in text
