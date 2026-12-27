from pathlib import Path
import json
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from workspace import brief, lanes, review_hints


@pytest.mark.parametrize('category',lanes.LANES.keys())
def test_short_request_has_no_enforced_outline(tmp_path,category):
    data="After a copy the destination still contains the old report. Please restore the published copy behavior."
    f=tmp_path/'instruction.md'
    f.write_text(data)
    assert brief.report(tmp_path,category)=={'words':len(data.split()),'reasons':[]}
    assert not brief.notices(tmp_path,category)
    assert f.read_text()==data


def test_read_only_feedback_does_not_repeat_source_or_change_pack(tmp_path):
    t=tmp_path/'instruction.md'
    t.write_text('You are working in a checkout.\n## Environment\n## Submission\n'
                 'The grader runs hidden tests.\nRoot cause: '+('sample '*198)+'marker_113\n')
    (tmp_path/'task.toml').write_text('[loom]\ncategory="01-bugfix"\n')
    before={f.name:f.read_bytes() for f in tmp_path.iterdir()}
    r=brief.report(tmp_path)
    assert len(r['reasons'])==4 and 'marker_113' not in json.dumps(r)
    notes=brief.notices(tmp_path)
    assert len(notes)==1 and '不构成退修依据' in notes[0]
    assert notes[0] in review_hints.hints(tmp_path)
    assert {f.name:f.read_bytes() for f in tmp_path.iterdir()}==before


def test_avoids_mandatory_minimum_and_named_public_examples():
    assert not brief.assess('Read the sample in examples/ and repair the importer.','02-feature')['reasons']
    assert len(brief.assess('value '*300,'05-spec-to-repo')['reasons'])==1
    assert len(brief.assess('f2p.a_secret value','02-feature')['reasons'])==1


def test_preview_never_writes_or_follows_links(tmp_path):
    import p19_author
    from unittest.mock import patch
    folder=tmp_path/'work/source/v1/pkg'
    folder.mkdir(parents=True)
    source=tmp_path/'demo'
    source.write_text('one two')
    file=folder/'instruction.md'
    file.symlink_to(source)
    assert not brief.report(folder)
    file.unlink()
    file.write_text('Restore the missing field.')
    with patch.object(p19_author,'context',return_value=(tmp_path,dict(pipeline='01-bugfix'))) as ctx,\
            patch.object(sys,'argv',['p19','brief','v1']),patch('builtins.print') as output:
        p19_author.main()
        ctx.assert_called_once_with(write=False)
        assert json.loads(output.call_args.args[0])==dict(words=4,reasons=[])
    assert file.read_text()=='Restore the missing field.' and not (tmp_path/'p19-source').exists()


def test_both_roles_receive_consistent_editorial_rules():
    guide=(Path(brief.__file__).with_suffix('.md')).read_text()
    for phrase in ('用户','真实测试名','留给答题者判断','接受等价结果','不按词数退修','外层 README.md'):
        assert phrase in guide


@pytest.mark.parametrize('text',[
    'A private suite checks the contract with in-memory requests.',
    'Your score is the fraction of those checks that pass.',
    'Additional points are awarded for each fixture.',
    'There are nine hidden bundles.',
    'The grader weights each assertion independently.',
])
def test_evaluation_boilerplate_has_advice_even_in_short_requests(text):
    r=brief.assess('Bring back the middleware. '+text,'05-spec-to-repo')
    assert len(r['reasons'])==1 and '判分器' in r['reasons'][0]


@pytest.mark.parametrize('text',[
    'Please restore the score column when exporting search results.',
    'The test suite in examples/ demonstrates the old interface.',
    'Keep hidden files out of the report. Treat missing inputs as empty.',
    'We use a private registry. The score endpoint should return a JSON document.',
])
def test_public_domain_terms_are_not_test_disclosures(text):
    assert not brief.assess(text,'02-feature')['reasons']


@pytest.mark.parametrize('claim',[
    'You have up to one hour.', 'You have at most 3600 seconds.',
    'The solve limit is 3600 seconds.', 'The agent time limit is one hour.',
    'Your answer budget: 60 minutes.', 'The agent step is limited to 60 minutes.',
    'You have an hour and no network access.', 'The agent phase has 60 minutes.',
])
def test_solve_budget_advice_uses_local_agent_field(tmp_path,claim):
    f=tmp_path/'task.toml'
    (tmp_path/'instruction.md').write_text(claim)
    for seconds in (3600,7200):
        s=f'[agent]\ntimeout_sec={seconds}.0\n[verifier]\ntimeout_sec=3600.0\n'
        f.write_text(s)
        for tag in (None,'04-program-rebuild'):
            messages=brief.notices(tmp_path,tag)
            assert bool(messages)==(seconds==7200)
            if messages:
                assert '作答时限' in messages[0] and claim not in messages[0]
                assert '不构成退修依据' in messages[0]
        assert f.read_text()==s


@pytest.mark.parametrize('text',[
    'The worker has 30 seconds. The incident took one hour.',
    'You have 10 seconds per request.', 'You have one second to build an index.',
    'The verifier timeout is 10 seconds. Each test has a 5-minute timeout.',
    'The program should finish within one hour. The gate runs for two minutes.',
    'The solver budget for each dataset is 300 seconds.',
])
def test_real_deadlines_are_not_agent_limits(text):
    assert not brief.solve_limit_differs(text,{'agent':{'timeout_sec':7200}})


def test_missing_budget_does_not_create_new_requirements(tmp_path):
    text='You have one hour.'
    for config in ({},{'agent':False},{'agent':{'timeout_sec':True}},
                   {'agent':{'timeout_sec':-1}},{'agent':{'timeout_sec':float('nan')}}):
        assert not brief.solve_limit_differs(text,config)
    (tmp_path/'instruction.md').write_text(text)
    (tmp_path/'task.toml').write_text('not a valid file')
    assert brief.report(tmp_path,'04-program-rebuild')==brief.assess(text,'04-program-rebuild')


def test_rewrite_opens_with_user_need_instead_of_grading_history():
    old='This exercise is a Python reimplementation of a Rust batch driver.'
    new='We need a Python reimplementation of our Rust driver to compare nightly builds.'
    assert any('把重写背景压成一句' in s for s in brief.assess(old,'03-terminal')['reasons'])
    assert not any('把重写背景压成一句' in s for s in brief.assess(new,'03-terminal')['reasons'])

@pytest.mark.parametrize("mention",[
    "Read OPS.md to see the issue.",
    "Read /workspace/OPS.md.",
    "See [running locally](OPS.md#use).",
    "The replay is described in " + chr(96) + "./ops/steps.rst" + chr(96),
    "See notes/Release-howto.adoc!",
    "The prior run is in notes/failed.txt",
])
def test_cited_workspace_recipe_is_advisory_and_does_not_repeat_input(tmp_path,mention):
    root=tmp_path/'environment/workspace'
    document=('## Implementation plan\n'
              '1. Modify fixture_specific_detail\n'
              '2. Replace the storage code\n'
              '3. Test the new code\n'
              '4. Assert it succeeds\n')
    for rel in ('OPS.md','ops/steps.rst','notes/Release-howto.adoc','notes/failed.txt'):
        path=root/rel
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(document)
    msg='Editing a second copy corrupts the first. '+mention
    (tmp_path/'instruction.md').write_text(msg)
    notes=brief.notices(tmp_path,'01-bugfix')
    assert len(notes)==1 and '工作区说明' in notes[0] and '不构成退修依据' in notes[0]
    assert 'fixture_specific_detail' not in notes[0] and 'OPS.md' not in notes[0]
    assert (tmp_path/'instruction.md').read_text()==msg
    assert (root/'OPS.md').read_text()==document


def test_advice_on_cited_notes_ignores_length_and_resists_boundary_crossing(tmp_path):
    root=tmp_path/'environment/workspace'
    root.mkdir(parents=True)
    (root/'normal.md').write_text('Read the job log.\n'*350)
    (root/'more.md').write_text('## Root cause\n')
    (root/'normal.txt').write_bytes(b'\xff')
    (tmp_path/'notes.md').write_text('## Root cause\n')
    (root/'via.md').symlink_to(tmp_path/'notes.md')
    (root/'indirect').symlink_to(tmp_path,target_is_directory=True)
    (root/'opaque.md').hardlink_to(tmp_path/'notes.md')
    (root/'big.md').write_text('## Root cause\n'+'a'*262145)
    for name in ['normal.md','normal.txt','big.md','via.md','opaque.md',
                 '../../notes.md','indirect/notes.md','https://example.com/more.md',
                 '/more.md','outside/../more.md','./../more.md','more.md.org','no.md']:
        assert not brief.cited_doc_advice(tmp_path,'See '+name+'.')
    assert brief.cited_doc_advice(tmp_path,'See more.md.')
    assert brief.cited_doc_advice(tmp_path,'Read normal.txt and then more.md.')
    (root/'more.md').write_text('1. Edit one.\n2. Add two.\n3. Check three.\n4. Test four.\n')
    assert brief.cited_doc_advice(tmp_path,'See more.md.')


def test_advice_is_bounded_and_notes_cannot_erase_an_existing_warning(tmp_path):
    root=tmp_path/'environment/workspace'
    root.mkdir(parents=True)
    (root/'x.md').write_text('# Root cause\n')
    prefix=' '.join('doc%d.md'%i for i in range(8))
    assert not brief.cited_doc_advice(tmp_path,prefix+' x.md')
    assert len(brief.cited_doc_advice(tmp_path,'x.md '*8))==1
    (tmp_path/'instruction.md').write_text('The grader checks every item. See x.md.')
    (root/'x.md').write_bytes(b'\xff')
    assert any('判分器' in note for note in brief.notices(tmp_path,'03-terminal'))
