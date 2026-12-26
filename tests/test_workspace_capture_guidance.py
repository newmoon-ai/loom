"""Build output in a public checkout must be capturable as a normal submission."""
from pathlib import Path
import json
import sys
import os
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import examples,package,prompt,trial


@pytest.mark.parametrize('language',['c','cpp'])
def test_private_reminder_uses_intake_only(tmp_path,language):
    line=tmp_path/'p19-09-native'
    (line/'in').mkdir(parents=True)
    spec=line/'in/dataset-review.json'
    spec.write_text(json.dumps(dict(task=line.name,upstream_language=language)))
    assert not prompt.local_build_focus(line,'d1')
    text=prompt.local_build_focus(line,'i2')
    assert '.libs' in text and '工作区外' in text and '题面' in text
    spec.write_text(json.dumps(dict(task='elsewhere',upstream_language=language)))
    assert not prompt.local_build_focus(line,'i1')


@pytest.mark.parametrize('kind',['file','symlink','fifo','hardlink'])
def test_example_keeps_original_contract_and_files(tmp_path,kind,capsys):
    tree=tmp_path/'project'
    lib=tree/'.libs'
    lib.mkdir(parents=True)
    (tree/'source.c').write_text('int foo(void) { return 7; }\n')
    sample=lib/'private-data'
    target=tmp_path/'outside'
    target.write_text('outside')
    if kind=='file':
        sample.write_text('ordinary')
        assert examples.example_inventory(tree)==package.inventory(tree)
        assert not capsys.readouterr().err
        return
    if kind=='symlink':sample.symlink_to(target)
    if kind=='fifo':os.mkfifo(sample)
    if kind=='hardlink':sample.hardlink_to(target)
    before=sample.lstat()
    with pytest.raises(ValueError,match='linked or special member'):
        examples.example_inventory(tree)
    hint=capsys.readouterr().err
    assert '工作区外' in hint and sample.name not in hint and str(target) not in hint
    assert sample.lstat()==before and target.read_text()=='outside'


@pytest.mark.parametrize('stage',['oracle','nop','solver-or-regrade','postcheck'])
def test_only_exact_capture_error_gets_new_version_guidance(stage):
    msg='unsupported link or special artifact'
    hint=trial.capture_guidance(stage,ValueError(msg))
    if stage=='solver-or-regrade':
        assert '新版本' in hint and '不签收或重跑本版' in hint
    else:
        assert hint==''
    for exc in (RuntimeError(msg),ValueError(msg+' secret'),ValueError(msg,'arg'),ValueError()):
        assert trial.capture_guidance(stage,exc)==''


def test_captured_links_are_still_rejected(tmp_path):
    (tmp_path/'target').write_text('unchanged')
    (tmp_path/'link').symlink_to('target')
    with pytest.raises(ValueError) as err:
        trial.runner.tree_hash(tmp_path)
    assert '工作区外' in trial.capture_guidance('solver-or-regrade',err.value)
    assert (tmp_path/'link').is_symlink()
