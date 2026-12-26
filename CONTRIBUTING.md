# Contributing to LOOM

Start with the [setup guide](docs/SETUP.md) and use a separate checkout for changes. Keep local run directories, task data, credentials and model traces out of Git. Please include a minimal reproduction, the behavior you expect and a test. Treat an invalid measurement separately from a failed submission.

## Updating the README

Keep the [English](README.md) and [Chinese](README.zh-CN.md) editions in sync. Link each dated update to working code or data. Check both navigation buttons and the table of contents. Source aggregate counts from one pinned release. Check both editions and reproduce the quickstart with the development dependencies installed.

~~~sh
python3 -m pytest -q tests/test_readme_status.py tests/test_quickstart_example.py
~~~

## 贡献代码

这个仓库是「一套引擎 + 十类任务各一个适配器」。绝大多数改动应该落在**一个适配器里**，而不是引擎里。

## 想加一类任务

照 `docs/ADAPTER.md` 的接口填一个新适配器，`docs/PROMPT-SPEC.md` 规定了四份提示词每一节写什么。
做法：

```bash
cp -r adapters/TEMPLATE adapters/NN-slug
$EDITOR adapters/NN-slug/ADAPTER.toml      # 身份 + 五个槽位
$EDITOR adapters/NN-slug/CARD.md           # 这一类考什么、难度杠杆、必挂的臂、门槛值
$EDITOR adapters/NN-slug/quality.toml      # 门槛值（数据，不是代码）
python3 tools/render_prompts.py --only NN   # 基础提示词 + 卡 → 这一类自己的四份
python3 tools/check_adapter.py adapters/NN-slug   # 必须 OVERALL PASS
```

**如果你为了接新一类改了 `core/`，那是接口漏了一个槽位** —— 补槽位，不要改引擎。
三条产线各自改引擎，就是这个仓库存在的原因。

## 改引擎

`core/` 里不许出现某一类特有的任务格式名、闸门名、臂名、基准名，也不许出现主机名、端口、绝对路径。
`tools/check_adapter.py` 会 grep 它并 FAIL。统一契约的词汇（`task.toml`、`instruction.md`、
`reward.txt`、`candidate.json`、共用的 `solution`/`empty` 两条臂）是例外。

改引擎要带测试：`tests/` 下有 pytest 套件，优先覆盖**已经咬过人的地方**
（占位符替换、闸门的 TSV 解析、用量累加、判据的致命错误语义）。

## 改提示词

- 文件头的版本号、`docs/PROMPTS.md` 的版本表、git tag，**三处必须一致**（`core/tools/check_prompts.py` 卡）。
- 基础提示词是十类共用的；只给一条管线加规则就改那条管线渲染出来的文件，并在末尾加一节 `## 本线自定`
  —— 渲染器看到它就不再覆盖。
- **改规则要带「为什么」和数字。** 不带理由的新规则，下一轮作者会用旧理由反驳，或者用最省事的方式满足字面要求。

## 提交之前

```bash
python3 -m py_compile core/tools/*.py tools/*.py
git ls-files -z '*.sh' | xargs -0 -n1 bash -n
for a in adapters/[0-9][0-9]-*/; do LOOM_ADAPTER=$PWD/$a python3 tools/check_adapter.py $a; done
python3 tools/check_desensitized.py            # 不许把主机名、路径、账号写进仓库
python3 -m pytest tests -q
```

CI 跑的就是这几条。

## 不收什么

- 风格偏好。这个仓库里的「必须修」只管正确性。
- 降低难度的改动。十类都按最高难度设计；闸门过不了的修法是「改测什么」，不是「少测点」。
- 没有测量支撑的数字。门槛值要么来自上游统计，要么来自我们自己量过的东西 —— 都要写出来处。
