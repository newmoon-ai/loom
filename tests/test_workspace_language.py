"""Verify the offline/online boundary and paired variation review."""
from pathlib import Path
import json
import sys
import tomllib

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import p19_emit
from workspace import harbor,package,toolchains,scaffold,prompt


@pytest.mark.parametrize('key',['go','rust','ruby','python'])
def test_public_recipe_and_private_cache(tmp_path,key,monkeypatch):
    pkg=tmp_path/'task/pkg'
    info=dict(pipeline='03-terminal',repo='one__demo',dockerfile_sha256='1'*64)
    scaffold.init(pkg,tmp_path/'p19-03-one__demo',info,'v1')
    f=pkg/'task.toml'
    f.write_text(f.read_text().replace('P19_REPLACE_ME','a').replace('[loom]',f'[loom]\ntoolchain = "{key}"'))
    for g in ('instruction.md','LICENSE.md','solution/solve.sh','tests/checks.py'):
        t=pkg/g
        t.write_text(t.read_text().replace('P19_REPLACE_ME','fixture'))
    ws=pkg/'environment/workspace'
    (ws/'source').write_text('editable starter')
    cfg=toolchains.settings(key)
    assert toolchains.selected(pkg)==key
    recipe=package.recipe(ws,'1'*64,key)
    assert cfg['pin'].startswith('docker.io/library/') and '@sha256:' in cfg['pin']
    assert cfg['pin'] in recipe and cfg['alias'] not in recipe
    assert 'FROM $'+cfg['arg']+' AS solver' in recipe and 'COPY workspace/ /workspace/' in recipe
    assert 'p19-public/' not in recipe and 'network=host' not in recipe
    (ws.parent/'Dockerfile').write_text(recipe)
    package.check(pkg)
    monkeypatch.setattr(package.sp,'check_output',lambda cmd,text: cfg['config'] if cmd[-1]==cfg['alias'] else '')
    assert package.cached(key)==cfg['config']
    opts=harbor.args(tmp_path)
    assert opts==['--extra-docker-compose',str(tmp_path/'offline.yaml')]
    svc=json.loads((tmp_path/'offline.yaml').read_text())['services']['main']
    assert svc==dict(network_mode='none',dns=['127.0.0.1'],build=dict(network='none',args={cfg['arg']:cfg['alias']}))
    monkeypatch.setattr(package.sp,'check_output',lambda cmd,text:'sha256:'+'1'*64)
    with pytest.raises(ValueError):package.cached(key)
    f.write_text(f.read_text().replace(f'toolchain = "{key}"','toolchain = "python"' if key!='python' else 'toolchain = "ruby"'))
    with pytest.raises(ValueError):package.check(pkg)


def test_refuse_arbitrary_parent(tmp_path):
    f=tmp_path/'task.toml'
    f.write_text('[loom]\ntoolchain="unverified"')
    with pytest.raises(ValueError):toolchains.selected(tmp_path)
    f.write_text('[loom]\n')
    assert toolchains.selected(tmp_path)=='go'


@pytest.mark.parametrize("wave",["wave2","wave3"])
def test_sibling_needs_matching_review_of_both_packages(tmp_path,wave):
    peer=tmp_path/'local/lanes/01/lines/p19-01-a__b'
    line=tmp_path/'local'/wave/'lanes/01/lines/p19-01-a__b-q02'
    line.mkdir(parents=True)
    (peer/'gates').mkdir(parents=True)
    assert p19_emit.root_for(peer)==p19_emit.root_for(line)==tmp_path
    info=dict(variant='-q02',pipeline='01-bugfix')
    dest=tmp_path/'local-results'/info['pipeline']/peer.name
    (dest/p19_emit.D).mkdir(parents=True)
    (dest/'task.tar').write_text('primary')
    def results(subject,archive,focal):
        home=subject/'p19-source/v2/payload'/p19_emit.D
        home.mkdir(parents=True)
        verify=home/'verify.json'
        package.save(verify,dict(task_name='terminal-bench/'+subject.name,valid=True,archive_sha256=archive,
                     test_results=[dict(name=focal),dict(name='common.build')]))
        return dict(task=subject.name,adapter=info['pipeline'],round=3,archive=archive,
                    verify=package.sha(verify),version='v2',tests=2)
    record=results(line,'b'*64,'merge.reports')
    primary=results(peer,package.sha(dest/'task.tar'),'config.options')
    (dest/p19_emit.D/'verify.json').write_bytes((peer/'p19-source/v2/payload'/p19_emit.D/'verify.json').read_bytes())
    package.save(peer/'gates/accepted.json',primary)
    assert not p19_emit.distinct(line,info,record)
    note=tmp_path/'acceptance/dedup'/(line.name+'.json')
    note.parent.mkdir(parents=True)
    data=dict(task=line.name,peer=peer.name,archive=record['archive'],peer_archive=primary['archive'],
              decision='independent',scenario='separate purpose',behavior='distinct API',tests='different effects',
              reviewer='test',peer_cases=['config.options'],variant_cases=['merge.reports'])
    note.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='primary'):
        p19_emit.distinct(line,info,record)
    (peer/'DELIVERED').write_text(f'i3 {dest} {primary["archive"]}')
    assert p19_emit.distinct(line,info,record)
    for k in data:
        note.write_text(json.dumps(dict(data,**{k:''})))
        with pytest.raises(ValueError):p19_emit.distinct(line,info,record)
    for key in ('peer_cases','variant_cases'):
        for fake in ([],['does.not.exist'],['merge.reports','config.options']):
            note.write_text(json.dumps(dict(data,**{key:fake})))
            with pytest.raises(ValueError,match='cite observed'):p19_emit.distinct(line,info,record)
    note.write_text(json.dumps(data))
    qa=tmp_path/'acceptance/qa'/peer.name/(primary['archive']+'.json')
    qa.parent.mkdir(parents=True)
    qa.write_text('review pending')
    with pytest.raises(ValueError,match='退修'):p19_emit.distinct(line,info,record)
    qa.unlink()
    assert p19_emit.distinct(line,info,record)
    (dest/p19_emit.D/'verify.json').write_text('changed')
    with pytest.raises(ValueError,match='unchanged'):p19_emit.distinct(line,info,record)


@pytest.mark.parametrize('lane',['01-bugfix','02-feature','03-terminal'])
def test_design_message_offers_subtypes_and_toolchains(tmp_path,lane):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline=lane,repo='one__demo',config_digest='c',commit='a')))
    (tmp_path/'in/COORD-FEEDBACK.md').write_text('independent observable focus')
    s=prompt.compose(tmp_path,'author',tmp_path/'in/d1.txt',1)
    cfg=tomllib.loads((ROOT/'adapters'/lane/'ADAPTER.toml').read_text())
    assert all(t['id'] in s for t in cfg['subtypes'])
    assert 'independent observable focus' in s and 'evaluate(run, check)' in s
    assert all(x in s for x in ('Go 1.25.14','Rust 1.100.1','Ruby 3.3.14','Python 3.13.18'))


@pytest.mark.parametrize('lane',['01-bugfix','02-feature','03-terminal'])
@pytest.mark.parametrize('role,stage',[('author','d1'),('reviewer','i1')])
def test_fault_probes_avoid_toolchain_copy_up(tmp_path,lane,role,stage):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline=lane,repo='one__demo',config_digest='c',commit='a')))
    s=prompt.compose(tmp_path,role,tmp_path/'in'/(stage+'.txt'),1)
    assert '--tmpfs /usr/local/go/bin:ro' in s
    assert '正式对照与作答不使用这种故障挂载' in s
    assert '无有效分' in s and '限制探针运行时间' in s
    assert '完整集合' in s and '多目标' in s and '保留符合契约的替代实现' in s


def test_station_paths_are_independent_of_host():
    assert package.BANNED.search(b'/storage/team/forge-infra/runs/one')
    assert package.BANNED.search(b'/data/local/name/forge-infra/runs/other')
    assert package.BANNED.search(b'unix:///run/forge-test/docker.sock')
    assert not package.BANNED.search(b'library example in /workspace/src and /tmp/results')


@pytest.mark.parametrize('key',['go','ruby','rust','python'])
def test_workspace_derive_obeys_toolchain(tmp_path,key):
    import public_task
    template=tmp_path/'recipe'
    source=tmp_path/'upstream'
    source.write_text('standalone provenance check')
    expected=package.sha(source)
    template.write_text('# LOOM_WORKSPACE\n# upstream-sha256 '+expected)
    task=tmp_path/'pkg'
    base=task/'environment'
    ws=base/'workspace'
    ws.mkdir(parents=True)
    (ws/'source.md').write_text('one')
    spec=task/'task.toml'
    spec.write_text('[loom]\ntoolchain="'+key+'"\nupstream_dockerfile_sha256="'+expected+'"')
    path=base/'Dockerfile'
    public_task.derive(source,expected,template,ws,path)
    assert path.read_text()==package.recipe(ws,expected,key)
    spec.write_text(spec.read_text().replace(expected,'d'*64))
    with pytest.raises(ValueError,match="task source differs"):public_task.derive(source,expected,template,ws,tmp_path/'alt')
    assert not (tmp_path/'alt').exists()


@pytest.mark.parametrize('role,stage',[('author','d5'),('reviewer','d6'),('author','i2'),('reviewer','i3')])
def test_regression_evidence_scoped_to_version(tmp_path,role,stage):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline='03-terminal',repo='one__demo',config_digest='c',commit='a')))
    s=prompt.compose(tmp_path,role,tmp_path/'in'/(stage+'.txt'),5)
    assert '跨版本不要求空提交' in s and '同版复判必须对应同一份归档与答卷' in s
    assert '按完整耗时分批' in s and '中断后先查进程' in s and '只补缺失证据' in s
    assert '每次都核实承诺的真实行为' in s and '新增单项对照先单跑' in s
    assert '参考解仍须全过' in s and '正式对照、作答和复判仍须绑定最终版本' in s


@pytest.mark.parametrize('lane',['01-bugfix','02-feature','03-terminal'])
@pytest.mark.parametrize('role',['author','reviewer'])
def test_observable_redesign_precedes_approval(tmp_path,lane,role):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline=lane,repo='one__demo',config_digest='c',commit='a')))
    s=prompt.compose(tmp_path,role,tmp_path/'in/d7.txt',7)
    assert 'how_observed' in s and '判据独立调用公开入口' in s and '同步题面、正反例与判据' in s
    assert '保留真实业务问题' in s and '不依赖答卷自报' in s and '禁止攻击性测试' in s
    if role=='reviewer':
        assert '独立实测关键假设' in s and 'd7-REVISE' in s


@pytest.mark.parametrize('lane',['01-bugfix','02-feature','03-terminal'])
@pytest.mark.parametrize('role,stage',[('author','d1'),('reviewer','d2'),('author','i2'),('reviewer','i3')])
def test_independent_error_conditions(tmp_path,lane,role,stage):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline=lane,repo='one__demo',config_digest='c',commit='a')))
    s=prompt.compose(tmp_path,role,tmp_path/'in'/(stage+'.txt'),3)
    assert '从单份报告到汇总清单' in s and '失败条目' in s
    assert '可选字段缺省和显式 null' in s and '合法文案和违规内容' in s
    if stage.startswith('i'):
        assert '把同类问题合并在一轮复核' in s and '优先复用已有实测' in s
    assert '操作已登记但仍有残留' in s and '是否追加记录' in s and '收录条件' in s
    assert '同一已登记状态也要检查失败分支' in s and '失败时写出成功报告' in s
    assert '分清内容不变和禁止写入' in s and '允许部分成功的任务保留其约定' in s
    if stage.startswith('i'):assert '勿为补齐签字强行归因' in s
    assert '保留仍适用的旧回归输入' in s and '无需凑测试条数' in s
    if stage.startswith('i'):assert 'compare-examples v2 --against v1 --samples' in s
    assert '确认采集正常结束' in s and '正常结束且没有事件' in s and '标为无效测量' in s
    assert '分别核对公开起点和判分环境' in s and '私有参考件及其中间产物也要与答卷隔离' in s
    assert '题面给出的具体示例也是公开约定' in s and '恢复正常解析' in s
    assert '先查相同输入的公开示例' in s
    assert '不要让适配层直接代答' in s and '判据明确观察到错误业务结果' in s
    if stage.startswith('i'):assert 'compare-examples v1 --samples' in s
    assert '保留最终接收方实际看到的序列' in s and '允许任意顺序' in s
    assert '从公开编号独立列出一组完整参数' in s and '按类别分组和逐对象交错' in s
    assert '没有发生比较' in s and '对象、空值或省略' in s
    assert '依次只改变一个条件' in s and '公开说明唯一判定优先顺序' in s
    assert '明确先后和比较基准' in s and '保留原始观测及退修原因' in s
    assert '答卷确实出错时照实计分' in s

@pytest.mark.parametrize('bad',[0,1,2])
def test_review_message_preserves_actual_results_without_assuming_model_error(bad):
    import p19_author
    tests=[dict(name='case-'+str(i),status='failed' if i<bad else 'passed') for i in range(3)]
    result=dict(version='v2',test_results=tests)
    snapshot=json.dumps(result)
    note=p19_author.review_note(result)
    assert '3 项' in note and 'p19 check-review v2' in note
    assert ('从公开约定独立推导预期' in note)==bool(bad)
    if bad:
        assert f'{bad} 项未通过' in note
        assert '保留原分' in note and '退修并保留旧证据' in note
        assert '保留重复次数' in note and '仅顺序不同' in note
    assert json.dumps(result)==snapshot and 'case-' not in note


@pytest.mark.parametrize('role,stage',[('author','d1'),('reviewer','review-d1'),
                                        ('author','i1'),('reviewer','audit-i1')])
def test_role_guidance_separates_draft_edits_from_one_time_submissions(tmp_path,role,stage):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline='02-feature',repo='one__demo',
                                                       config_digest='c',commit='a')))
    src=tmp_path/'in'/(stage+'.txt')
    src.write_text('frozen instructions')
    before={f:f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}
    msg=prompt.compose(tmp_path,role,src,1)
    assert msg.count('可编辑的草稿')==1 and '分段写入' in msg
    assert '先看实测结果' in msg and '一次性提交' in msg and '不写入题面' in msg
    assert {f:f.read_bytes() for f in tmp_path.rglob('*') if f.is_file()}==before


@pytest.mark.parametrize('role,stage',[('author','i1'),('reviewer','audit-i1')])
@pytest.mark.parametrize('category',['10-env-build','02-feature'])
def test_build_scratch_advice_is_for_the_build_team_only(tmp_path,role,stage,category):
    (tmp_path/'in').mkdir()
    (tmp_path/'intake.json').write_text(json.dumps(dict(pipeline=category,repo='one__demo',
                                                       config_digest='c',commit='a')))
    src=tmp_path/'in'/(stage+'.txt')
    src.write_text('frozen instructions')
    msg=prompt.compose(tmp_path,role,src,1)
    assert ('首次判分仍能看到' in msg)==(category=='10-env-build')
    if category=='10-env-build':
        assert '预置' in msg and '逐项' in msg and '不得' in msg
    assert src.read_text()=='frozen instructions'
