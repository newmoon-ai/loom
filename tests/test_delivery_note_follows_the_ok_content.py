# -*- coding: utf-8 -*-
"""交付记录里那句「过」要跟着 `harbor/OK` 的内容走（issue #153 的残留）。

V54（#119）之后 `harbor/OK` 的首行会点名每一步测到了什么，例如

    fp=2607559065 up=measured rollout=ROLLOUT-NOT-MEASURED verify=measured

而 `deliver.sh` 原先一律把它包成 `HARBOR_NOTE="过（<首行>）"` —— 于是验收记录上
是「过（… rollout=ROLLOUT-NOT-MEASURED …）」，一个自相矛盾的短语。

实测后果（07 类）：唯一交付的那道题就是在 `blind=skipped` 下冻结的
（`lines/07/round.log` 交付段：`交付前盲解（一次，不设门槛）…… blind=skipped`），
而验收记录里写着「过」。

这一组把 `deliver.sh` 里那段 `case` 抽出来按两种真实的 OK 内容跑 —— 夹具的
两种首行都照抄自实测形状。
"""

import os
import re
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DELIVER = os.path.join(REPO, "core", "tools", "deliver.sh")


def _note_for(ok_first_line, tmp_path):
    """抽出 deliver.sh 里真正那段 case，喂一行 OK 内容进去，取回 HARBOR_NOTE。

    不复述那段逻辑 —— 从源码里把它切出来跑，这样它一变测试就知道。
    """
    src = open(DELIVER, encoding="utf-8").read()
    m = re.search(r'(  _okhead=\$\(head -1 "\$_L/harbor/OK"\)\n'
                  r'  case "\$_okhead" in\n'
                  r'(?:.*\n)*?  esac\n)', src)
    assert m, "deliver.sh 里找不到那段 case —— 形状变了"
    seg = m.group(1)

    L = tmp_path / "line"
    (L / "harbor").mkdir(parents=True)
    (L / "harbor" / "OK").write_text(ok_first_line + "\n", encoding="utf-8")

    script = tmp_path / "probe.sh"
    script.write_text(
        '_L="%s"\n' % str(L)
        + seg
        + 'printf "%s\\n" "$HARBOR_NOTE"\n', encoding="utf-8")
    out = subprocess.run(["bash", str(script)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_a_measured_rollout_is_plainly_passed(tmp_path):
    note = _note_for("fp=2607559065 up=measured rollout=measured verify=measured", tmp_path)
    assert note.startswith("过（"), note
    assert "没量到" not in note


def test_an_unmeasured_rollout_says_so_in_the_note(tmp_path):
    """这是 #153 的核心：内容说「没量到」，前缀就不许只写「过」。"""
    note = _note_for(
        "fp=2607559065 up=measured rollout=ROLLOUT-NOT-MEASURED verify=measured", tmp_path)
    assert "rollout 没量到" in note, (
        "交付记录仍把没量到的 rollout 写成「过」：%s" % note)
    assert "ROLLOUT-NOT-MEASURED" in note, "原始内容要留在记录里，不能只剩一句话"


def test_the_note_never_drops_the_fingerprint(tmp_path):
    """两种情形都要把 fp 留在记录里 —— 它是「包还是那个包」的唯一凭据。"""
    for head in ("fp=111 up=measured rollout=measured verify=measured",
                 "fp=222 up=measured rollout=ROLLOUT-NOT-MEASURED verify=measured"):
        note = _note_for(head, tmp_path / head[:6])
        assert re.search(r"fp=\d+", note), note
