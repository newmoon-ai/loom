from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from workspace.review_hints import required_empty_tree,hints

SPEC='No output store is required on failure.'


@pytest.mark.parametrize('test',[
    'tree is not None and not tree',
    'not files and files is not None',
    'a.output is not None and not any(a.output)',
    'status == 3 and c.get("out_tree") is not None and not any(True for _ in (c.get("out_tree") or {}))',
])
def test_presence_assumed_in_negative_path(test):
    assert required_empty_tree('def ok():\n    return '+test,SPEC)==[2]
    assert required_empty_tree(test,'Must not leave a successful output store.')==[1]
    assert required_empty_tree(test,'Output directory may be absent.')==[1]
    assert not required_empty_tree(test,'The directory must still exist and be empty.')


@pytest.mark.parametrize('test',[
    'tree is not None and not other_tree',
    'tree is None or not tree',
    'tree is not None or not tree',
    'tree and not tree',
    'flag is not None and not flag',
    's.get("tree") is not None and not t.get("tree")',
    'tree is not None and not any(True for n in tree if n)',
    'tree is not None and not any(n > 0 for n in tree)',
    'tree is not None and not any(True for n in tree for m in n)',
    'files is not None and not any(True for n in (files or {"required":1}))',
    'tree is not None and not fn(tree)',
    'load(tree) is not None and not load(tree)',
    'r.get(k) is not None and not r.get(k)',
])
def test_different_predicates_are_distinct(test):
    assert not required_empty_tree(test,SPEC)


def test_advisory_scoped_to_named_public_contract(tmp_path):
    p=tmp_path/'environment/workspace/docs'
    p.mkdir(parents=True)
    (p/'recovery.md').write_text(SPEC)
    f=tmp_path/'instruction.md'
    f.write_text('Call the program.')
    j=tmp_path/'tests/checks.py'
    j.parent.mkdir()
    j.write_text('rc=3\nresult = tree is not None and not tree')
    assert not any('空目录必须存在' in m for m in hints(tmp_path))
    f.write_text('See docs/recovery.md')
    warnings=[m for m in hints(tmp_path) if '空目录必须存在' in m]
    assert len(warnings)==1 and '第 2 行' in warnings[0] and '仅供复核' in warnings[0]
    assert '不存' in warnings[0] and '读取失败' in warnings[0]
    assert (p/'recovery.md').read_text()==SPEC
    j.write_text('def not_valid')
    assert not any('空目录必须存在' in m for m in hints(tmp_path))


@pytest.mark.parametrize('spec,point',[
    ('Insert the first '+'`len`'+' bytes of the slice.','内嵌零字节'),
    ('The array is not required to be NUL-terminated.','内嵌零字节'),
    ('An unrelated write leaves the channel open.','未命中'),
    ('The last column has trailing spaces significant for matching.','空格的位置'),
    ('Reject a malformed number.','小数点'),
    ('A static archive must be available outside the system roots.','全局配置'),
    ('Use the sysroot to find static libraries.','全局配置'),
])
def test_cross_condition_hints_in_explicit_readme(tmp_path,spec,point):
    p=tmp_path/'environment/workspace/README.md'
    p.parent.mkdir(parents=True)
    p.write_text(spec)
    f=tmp_path/'instruction.md'
    f.write_text('Look up the documentation.')
    assert not any(point in m for m in hints(tmp_path))
    f.write_text('Consult README.md.')
    assert any(point in m and 'workspace/README.md' in m for m in hints(tmp_path))
    p.unlink()
    p.symlink_to(f)
    assert not any(point in m for m in hints(tmp_path))


def test_non_contract_phrases(tmp_path):
    f=tmp_path/'instruction.md'
    f.write_text('An archive stores numbers. Invalid option. Static labels; watch this space.')
    assert not any(any(s in m for s in ('内嵌零字节','未命中','空格的位置','小数点','全局配置')) for m in hints(tmp_path))


@pytest.mark.parametrize('spec,point',[
    ('JSON followed by a\nnewline to stdout.','行结束符'),
    ('The file ends with exactly one LF.','行结束符'),
    ('Use one record terminated by a line feed.','行结束符'),
    ('Each iterator provides two directions.','迭代器家族'),
    ('Private streams are not shipped in the task\npackage.','归档中'),
])
def test_public_presentation(tmp_path,spec,point):
    (tmp_path/'instruction.md').write_text(spec)
    assert any(point in msg for msg in hints(tmp_path))


def test_initial_git_and_output_claims(tmp_path):
    p=tmp_path/'instruction.md'
    image=tmp_path/'environment/Dockerfile'
    image.parent.mkdir()
    p.write_text('The workspace must have no .git files.')
    assert not any('初始' in msg and '.git' in msg for msg in hints(tmp_path))
    image.write_text('RUN git init -q')
    assert any('顶层版本元数据' in msg for msg in hints(tmp_path))
    p.write_text('Git is installed. The collector excludes .git.')
    assert not any('顶层版本元数据' in msg for msg in hints(tmp_path))
    p.write_text('Hidden tests are not included in the solver workspace. End with a result.')
    assert not any('归档中' in msg or '行结束符' in msg for msg in hints(tmp_path))


@pytest.mark.parametrize('spec,topic',[
    ('A rejected attempt commits no data and increments attempts.','持久化副作用'),
    ('The list is a snapshot taken at startup or last reloaded.','不同刷新时机'),
    ('The logger returned by the hook is the object returned to the user.','钩子承诺'),
    ('Malformed batches produce a non-zero status.','单个 JSON 文档'),
    ('Timestamps use RFC3339Nano and are normalized to UTC.','本地时间按时区'),
    ('Numeric prerelease identifiers compare numerically.','按数值比较标识符'),
    ('Host and port echo the values received on the command line.','报告须回显'),
])
def test_contract_interactions_in_named_design(tmp_path,spec,topic):
    doc=tmp_path/'environment/workspace/dir/DESIGN.md'
    doc.parent.mkdir(parents=True)
    doc.write_text(spec)
    f=tmp_path/'instruction.md'
    f.write_text('The design is described in the workspace.')
    assert not any(topic in m for m in hints(tmp_path))
    f.write_text('Use /workspace/dir/DESIGN.md as the public contract.')
    assert sum(topic in m and 'dir/DESIGN.md' in m for m in hints(tmp_path))==1
    doc.write_text('Malformed exception. UTC reports. Query the command line.')
    assert not any(topic in m for m in hints(tmp_path))
