"""Probe untagged, verified material without enumerating other projects' images."""
import json
import os
from pathlib import Path
import subprocess as sp
import pytest


PROBE=Path(__file__).resolve().parents[1]/'tools'/'probe_material.sh'
PIN='sha256:'+'1'*64


def probe(tmp_path,*args):
    dock=tmp_path/'docker'
    dock.write_text("""#!/bin/bash
case "$1" in
 images) echo 'superset/example__src:local'; echo list >> "$EVENTS";;
 image) echo '{}';;
 run)
   echo run >> "$EVENTS"
   printf '%s\n' "$@" > "$ARGV"
   echo 'WS=/workspace'
   echo 'EXT php 3'
   echo 'TOOL php /usr/local/bin/php'
   echo 'LOCK composer.lock'
   echo 'DUPSRC files 3'
   echo 'DUPSRC groups 1'
   ;;
 *) exit 20;;
esac
""")
    dock.chmod(0o700)
    env=dict(os.environ,PATH=str(tmp_path)+':'+os.environ['PATH'],
             EVENTS=str(tmp_path/'events'),ARGV=str(tmp_path/'argv'))
    return sp.run(['bash',PROBE,tmp_path/'out',*args],capture_output=True,env=env,timeout=20)


def test_pinned_input(tmp_path):
    p=probe(tmp_path,'--image',PIN,'owner__name.git')
    assert p.returncode==0
    assert (tmp_path/'events').read_text()=='run\n'
    argv=(tmp_path/'argv').read_text()
    assert '--pull=never' in argv and '--network\nnone\n' in argv
    assert argv.count(PIN)==1
    row=json.loads((tmp_path/'out').read_text())
    assert row['repo']=='owner__name.git' and row['image']==PIN
    assert row['ext']=={'php':3} and 'php' in row['tools'] and 'composer.lock' in row['locks']
    assert row['dupsrc']['files']==3 and row['dupsrc']['groups']==1


def test_tag_filter_keeps_working(tmp_path):
    assert probe(tmp_path,'^superset/').returncode==0
    assert (tmp_path/'events').read_text()=='list\nrun\n'
    assert json.loads((tmp_path/'out').read_text())['repo']=='example__src'


@pytest.mark.parametrize('bad',[(),(PIN,),('latest','a__b'),(PIN,'a/b'),(PIN,'a__b','extra'),
                                 (PIN[:-1],'a__b'),(PIN,'--bad')])
def test_bad_identity_does_not_fall_back_to_discovery(tmp_path,bad):
    (tmp_path/'out').write_text('untouched')
    assert probe(tmp_path,'--image',*bad).returncode==2
    assert not (tmp_path/'events').exists() and (tmp_path/'out').read_text()=='untouched'


def test_probe_covers_cross_language_duplicates(tmp_path):
    assert probe(tmp_path,'--image',PIN,'org__name').returncode==0
    argv=(tmp_path/'argv').read_text()
    tools=argv.split('for t in gcc ',1)[1].split('; do',1)[0].split()
    assert {'ruby','java','php','composer','node','dotnet'} <= set(tools)
    scan=argv.split('DUPLIST=$(find',1)[1].split('DUPMAX=',1)[0]
    for ext in ('java','kt','rb','php','cs','mjs','cjs','tsx','jsx'):
        assert '-name "*.'+ext+'"' in scan


def test_empty_tag_filter_is_a_noop(tmp_path):
    assert probe(tmp_path,'^none/').returncode==0
    assert (tmp_path/'events').read_text()=='list\n'
    assert (tmp_path/'out').read_text()==''
