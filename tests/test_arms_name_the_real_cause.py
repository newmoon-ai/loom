# -*- coding: utf-8 -*-
"""臂没跑起来时，记下来的必须是**真因**，不是一个盖住真因的标签。

2026-12-05 实测，代价 80 个空转轮：
04 的臂运行器只 grep `ERROR: [A-Za-z_.]+`，于是日志里这一行 ——

    RuntimeError: Failed to start container: Unable to find image '<任务镜像>' locally

被记成 `error_code=evaluator_error, error_details=RuntimeError`。
真因（image_missing）被标签盖住，而且违反常设规则 30（判 0 必须说出是哪一条检查判的）。

后果是一条完整的空转链：
  标签说「评测器自己报错」⇒ 审计方按规则 29 判「不是作者的缺陷」⇒ 作者必修 0 条
  ⇒ 引擎照旧派下一轮作者轮 ⇒ 作者无事可做 ⇒ 下一轮一模一样。
04 这一类 findings 里 `evaluator_error` 出现 328 次；我自己查了三轮才翻到那句话。

而且镜像不在时原先会**跑满 17 条臂**（一轮实测 80 分钟）全部得 0，
再被标成「不算证据」—— 该做的是一分钟内停下来说不可判定。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SH = os.path.join(ROOT, "adapters", "04-program-rebuild", "arms", "arms.sh")
SRC = open(SH, encoding="utf-8").read()


def code_only(text):
    """剥掉注释：上面那段说明里就有 evaluator_error / image_missing 的字样。"""
    return "\n".join(l.split("  # ")[0] for l in text.split("\n")
                     if not l.strip().startswith("#"))


CODE = code_only(SRC)


def test_a_missing_image_is_called_a_missing_image():
    assert "Unable to find image" in CODE, "没有去认那句 'Unable to find image'"
    assert "image_missing" in CODE, "认出来了却没有 image_missing 这个 code"
    i = CODE.index("Unable to find image")
    assert "_code=image_missing" in CODE[i:i + 400], "认出来之后没有把 code 设成 image_missing"


def test_a_timeout_is_not_called_an_error():
    """超时和报错是两回事：超时可能是题重，报错是坏了。"""
    assert "evaluator_timeout" in CODE, "超时还是被归进 evaluator_error"


def test_the_message_is_kept_not_just_the_exception_class():
    """只留异常类名等于把真因丢掉 —— 这就是那 80 轮的起点。"""
    assert "error_details" in CODE
    m = re.search(r'error_details[^\n]*', CODE)
    assert m, "没有写 error_details"
    assert '"$_code" "$_msg"' in CODE, "没有把那句话本身写进 error_details"
    # 那句话里可能有引号/反斜杠，进 JSON 之前要剔掉（否则写出来的是坏 JSON）
    assert "tr -d" in CODE, "消息没有做 JSON 转义处理"


def test_never_ran_covers_the_new_codes():
    """新分出来的 code 也必须算「这一臂根本没跑起来」，否则 0 分会被当成证据。"""
    i = CODE.index("never_ran.append")
    seg = CODE[max(0, i - 400):i]
    for c in ("evaluator_error", "image_missing", "evaluator_timeout"):
        assert c in seg, "never_ran 的判断里漏了 %s" % c


def test_it_checks_the_image_before_running_any_arm():
    """镜像不在就别跑 17 条臂。"""
    assert "ensure_image.sh" in CODE, "开跑前没有装一次镜像"
    pre = CODE.index("docker image inspect")
    loop = CODE.index("case $arm in oracle|solution) _one_arm")
    assert CODE.index("ensure_image.sh") < loop, "ensure_image 排在臂循环之后"
    assert pre < loop, "镜像检查排在臂循环之后"


def test_the_preflight_says_undecidable_not_fail():
    """常设规则 29：量不到就说量不到，不许用被测对象的失败判语表示「我没量到」。"""
    i = CODE.index("ARMS 不可判定")
    seg = CODE[i:i + 900]
    assert "UNDECIDABLE" in seg, "arms.json 里没有写 UNDECIDABLE"
    assert "exit 9" in seg, "没有以独立退出码退出 —— 调用方分不出「挂了」和「没量到」"
    assert "COORD-NEEDED" in seg, "没有说谁能补这件事"
    assert "FAIL" not in seg.replace("PREPARE_FAILED", ""), \
        "预检里出现了 FAIL 字样 —— 不可判定不是 FAIL"


def test_the_preflight_prints_which_daemon():
    """同一个毛病踩了三次，三次都是「镜像装在另一个 daemon 上」。
    不打印 DOCKER_HOST，下一次还要从头查。"""
    i = CODE.index("ARMS 不可判定")
    assert "DOCKER_HOST" in CODE[i:i + 500], "不可判定的时候没说是哪个 daemon"
