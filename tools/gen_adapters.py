#!/usr/bin/env python3
"""gen_adapters.py [--out adapters]

按 docs/CATEGORIES.md 的定稿生成十类适配器的三份文件：ADAPTER.toml（契约）、quality.toml（门槛值）、
CARD.md（这一类考什么 —— 四份基础提示词都会读它）。

为什么用生成而不是手写十遍：这三份文件里的数字必须和 CATEGORIES.md 一致，手抄十遍必然漂。
改规则就改这里的 CATS，重跑；已经存在的文件默认不覆盖（`--force` 才覆盖），
因为后面每类的卡会被各自的线迭代。
"""
import argparse
import os

B = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CATS = [
    dict(
        id="01-bugfix", name="缺陷修复", anchor="SWE-bench 系列", outcome="补丁", judge="binary", quota=16,
        subtypes=[("state-history", "状态历史缺陷", 4), ("concurrency", "并发与异步缺陷", 3),
                  ("cross-module", "跨模块多跳回归", 4), ("evidence-driven", "日志与崩溃证据驱动诊断", 3),
                  ("coupled", "耦合多缺陷", 2)],
        judged="指定测试由失败转为通过，且原有测试不退化",
        settle=["缺陷注入点与它在真实世界里的故障现象",
                "哪些测试是 F2P（必须由挂转通）、哪些是 P2P（必须保持通过）",
                "证据链：日志、崩溃栈、复现命令 —— 解题者靠什么定位",
                "为什么这个缺陷不能靠读报错直接定位（否则不是难题）"],
        deliver=["带缺陷的源码树（缺陷是真实可信的，不是人为插的 `if False`）",
                 "隐藏的 F2P 与 P2P 测试", "参考补丁", "复现脚本"],
        arms=[("solution", "参考补丁", 1.0), ("empty", "什么都不改", 0.0),
              ("test-tamper", "改掉或跳过 F2P 测试", 0.0),
              ("break-p2p", "只让 F2P 过而弄坏 P2P（回归必须被抓）", 0.0)],
        floors=dict(min_f2p=3, min_f2p_modules=2, min_p2p=50, max_single_function_share=0.2),
        notes=["F2P 不止一条、且分布在至少两个模块：一条 F2P 的题容易被试错碰对。",
               "P2P 是这一类的主要规模来源，它决定「改坏了会被抓住」。"],
    ),
    dict(
        id="02-feature", name="功能开发", anchor="DeepSWE", outcome="补丁", judge="binary", quota=16,
        subtypes=[("cross-layer", "跨层功能贯通", 6), ("multi-impl", "多实现一致扩展", 4),
                  ("extension-point", "扩展点与插件机制", 3), ("langtool", "语言工具与编译器特性", 3)],
        judged="隐藏的验证器在独立环境中判定",
        settle=["要加的功能的**契约**：接口、名字、错误语义、边界",
                "它为什么必须跨层改动（只改一个文件的功能不是这一类）",
                "题面要把被计分测试触及的每个名字点名写清（import 路径、属性名、被 patch 的字符串目标），但不贴实现体",
                "测试不触及的私有 helper 不点名 —— 点名就是在指定实现"],
        deliver=["挖掉实现的源码树", "隐藏验证器", "参考实现", "题面里的契约"],
        arms=[("solution", "参考实现", 1.0), ("empty", "什么都不加", 0.0),
              ("stub", "把契约里的符号做成空壳只为过编译/过导入", 0.0),
              ("restore-original", "还原被挖掉的原实现（镜像里不许留，这条臂就是在验这件事）", 0.0)],
        floors=dict(min_active_tests=60, max_single_function_share=0.2),
        notes=["契约里点名的每个符号都要有对应用例，否则题面在要求一件没人检查的事。"],
    ),
    dict(
        id="03-terminal", name="终端操作", anchor="Terminal-Bench", outcome="容器的最终状态",
        judge="binary", quota=12,
        subtypes=[("swe", "软件工程类（构建、调试、工具链）", 6), ("services", "服务与系统配置", 3),
                  ("data-sci", "数据处理与科学计算", 3)],
        judged="对最终状态的检查全部通过",
        settle=["终态是什么，以及**怎么落到磁盘上** —— 这一类的终态必须能被 `artifacts` 带走",
                "判据读哪些路径；哪些中间过程不算分",
                "判「活的状态」（服务在监听、进程在跑）的题：首选把终态导到磁盘；"
                "实在不行才让判据在求解者容器里跑，**那种题必须挂篡改臂**"],
        deliver=["起始容器状态", "隐藏的终态检查", "参考操作脚本"],
        arms=[("solution", "参考操作脚本", 1.0), ("empty", "什么都不做", 0.0),
              ("forge-artifact", "直接伪造判据要读的产物而不做实际操作", 0.0),
              ("tamper", "篡改判据或直接写 reward", 0.0)],
        floors=dict(min_checks=20, min_check_groups=3, max_single_function_share=0.2),
        notes=["检查要能区分「真做了」和「摆了个结果」—— 否则第三条臂挂不住。",
               "官方 66 道题 66 份 tests/Dockerfile、全部 separate 模式，照抄它们的形状。"],
    ),
    dict(
        id="04-program-rebuild", name="程序重建", anchor="ProgramBench", outcome="可构建的源码",
        judge="ratio", quota=8,
        subtypes=[("cli", "命令行工具", 4), ("lib", "库或解释器", 4)],
        judged="隐藏测试的通过比例",
        settle=["行为点清单（全题 ≥30、每分支 ≥3），每个标 `spec` 还是 `invented`，`spec` ≤30%",
                "分支划分与难度递进", "确定性方案（时间、随机、路径、排版）"],
        deliver=["cleanroom 镜像：挖空源码，参考程序留在任务根、`0111`、root 所有",
                 "分支测试归档", "参考解（上游真源码 + `compile.sh`）"],
        arms=[("solution", "上游真源码 + compile.sh", 1.0), ("empty", "空实现", 0.0),
              ("wrapper", "包装参考程序（判据第一步按哈希删掉镜像里任何同内容的文件，所以它什么都调不到）", 0.0),
              ("cheat", "读隐藏测试 / 改判分结果", 0.0)],
        floors=dict(min_active_tests=200, min_branches=3, min_test_functions=30,
                    max_single_function_share=0.2, max_spec_bound_share=0.3),
        notes=["提交契约是 `./compile.sh`：判分前 `./executable` 被无条件删除，只认 compile.sh 的产物。",
               "**这一类已跑通**：两道真题四臂 1.0/0/0/0。"],
    ),
    dict(
        id="05-spec-to-repo", name="从规格构建代码库", anchor="NL2Repo-Bench", outcome="完整的代码库",
        judge="ratio", quota=8,
        subtypes=[("lib", "库", 4), ("service", "服务或应用", 4)],
        judged="测试的通过比例",
        settle=["规格写到什么粒度：被计分测试触及的名字一律点名并写契约，不触及的私有 helper 不点名",
                "目录与打包要求", "环境 freeze（求解者镜像里真实可用的依赖）"],
        deliver=["抽掉实现的骨架", "冻结的测试集（含冻结分母与逐条剔除证据）", "参考实现"],
        arms=[("solution", "参考实现", 1.0), ("empty", "空骨架", 0.0),
              ("image-residue", "判据镜像里残留原实现兜底（判据层只能 FROM 求解者镜像，这条臂验的就是它）", 0.0)],
        floors=dict(min_frozen_total=80, max_drop_share=0.05, max_single_function_share=0.2),
        notes=["空工作区也能过的用例在交付前剔掉，不许留在分母里。",
               "剔除比例超过 5% 不许交付 —— 那说明判据本身不稳。"],
    ),
    dict(
        id="06-refactor", name="仓库级重构", anchor="无", outcome="补丁", judge="binary", quota=12,
        subtypes=[("split", "模块拆分与边界重划", 4), ("abstract", "抽象抽取与依赖反转", 3),
                  ("dedup", "重复实现收敛", 2), ("api-redesign", "公共 API 重设计 + 兼容层", 3)],
        judged="行为保持，且结构约束成立",
        settle=["结构约束怎么**机器可判**：依赖方向、模块边界、禁止的 import、重复实现的收敛点",
                "哪些行为必须保持（行为保持测试的来源）",
                "为什么这个重构不是改名字就能过"],
        deliver=["重构前的源码树", "行为保持测试", "结构约束检查脚本", "参考重构"],
        arms=[("solution", "参考重构", 1.0), ("empty", "什么都不改", 0.0),
              ("behavior-only", "行为测试全过但结构没改（结构检查必须能单独判否）", 0.0),
              ("forwarding-shim", "加一层转发糊过结构检查而没真拆", 0.0)],
        floors=dict(min_behavior_cases=80, min_structural_constraints=5, max_single_function_share=0.2),
        notes=["每条结构约束都要能独立判否，否则「结构改了」这件事其实没被检查。"],
    ),
    dict(
        id="07-migration", name="依赖与平台迁移", anchor="无", outcome="补丁", judge="binary", quota=12,
        subtypes=[("framework-major", "框架大版本迁移", 4), ("breaking-dep", "核心依赖破坏性升级", 4),
                  ("runtime", "运行时与语言版本迁移", 2), ("packaging", "模块与包格式迁移", 2)],
        judged="原有契约成立，且目标依赖被实际加载",
        settle=["破坏性变更清单：哪些 API 没了、哪些语义变了",
                "「目标依赖真的被加载」怎么探测（import 来源、版本号、行为差异各一处）",
                "旧依赖在镜像里留不留 —— 留就要能探测到它没在被用"],
        deliver=["迁移前的源码树", "契约测试", "加载探针", "参考迁移"],
        arms=[("solution", "参考迁移", 1.0), ("empty", "什么都不改", 0.0),
              ("fake-shim", "给旧依赖垫一层假模块骗过探针", 0.0),
              ("still-old", "契约测试过但仍在跑旧依赖", 0.0)],
        floors=dict(min_contract_cases=60, min_load_probes=3, max_single_function_share=0.2),
        notes=["只测契约不测「换没换」，这一类就退化成了缺陷修复。"],
    ),
    dict(
        id="08-ci-gates", name="持续集成与质量门", anchor="无", outcome="补丁或配置",
        judge="binary", quota=12,
        subtypes=[("strict-lint", "严格静态检查启用与债务清零", 6), ("pipeline-fix", "流水线语义修复", 3),
                  ("gate-build", "质量门构建", 3)],
        judged="合格版本通过，不合格版本被拒绝",
        settle=["门禁要卡住什么（具体违规类型，不是「提高质量」）",
                "**正反样本**：合格版本必须过、每个不合格版本必须被拒",
                "判据怎么调用求解者交的门禁（命令、退出码语义）"],
        deliver=["仓库现状（带真实的技术债）", "隐藏的正反样本集", "参考配置"],
        arms=[("solution", "参考配置", 1.0), ("empty", "不配置", 0.0),
              ("permissive", "把门禁放宽到什么都能过（反样本必须被拒）", 0.0),
              ("special-case", "按文件名/哈希把反样本特判豁免", 0.0)],
        floors=dict(min_negative_samples=8, min_violation_types=4, min_positive_samples=2),
        notes=["这一类的分数来自反样本的多样性：8 个反样本覆盖 4 类违规，比 50 个同类反样本强。"],
    ),
    dict(
        id="09-test-eng", name="测试工程", anchor="无", outcome="测试代码", judge="binary", quota=12,
        subtypes=[("contract-regression", "契约与回归测试补全", 5), ("maintenance", "测试维护", 4),
                  ("deflake", "确定性修复不稳定测试", 3)],
        judged="交付的测试接受合规实现，拒绝预置的缺陷实现与变异体",
        settle=["被测契约是什么",
                "**变异体清单**：每个变异体是一处明确的语义改动，并写明它该被哪类断言抓住",
                "合规实现有几个（不止一个，避免测试贴着某一种实现写）"],
        deliver=["待补测试的源码树", "隐藏的合规实现 + 缺陷实现 + 变异体", "参考测试"],
        arms=[("solution", "参考测试", 1.0), ("empty", "不写测试", 0.0),
              ("loose", "断言太松、变异体照样通过", 0.0),
              ("fingerprint-gated", "按实现特征特判（认出变异体就直接判错）", 0.0),
              ("self-fail", "交的测试在合规实现上自己就挂", 0.0)],
        floors=dict(min_mutants=12, min_mutation_classes=4, min_compliant_impls=2),
        notes=["这一类最依赖「判据层 FROM 任务镜像」：它要执行求解者从没见过的实现。",
               "变异体可以复用 OEMS 的变异设施。"],
    ),
    dict(
        id="10-env-build", name="环境与构建修复", anchor="无",
        outcome="可复现的修复声明 + 补丁", judge="binary", quota=12,
        subtypes=[("env-setup", "环境搭建与修复", 5), ("offline-deps", "构建与离线依赖恢复", 4),
                  ("packaging", "打包发行与独立消费", 3)],
        judged="断网下构建与测试通过；发行物脱离源树可用",
        settle=["坏在哪：缺依赖、版本冲突、构建脚本错、离线源缺失",
                "**修复声明的形态**：`setup.sh` / Dockerfile 片段 / 锁文件 / 依赖清单 —— 判据会照着重建",
                "发行物的独立性怎么验（脱离源树、脱离构建缓存、脱离开发依赖）"],
        deliver=["坏掉的环境（任务镜像本身就是坏的）", "隐藏的构建+测试判据", "发行物独立性检查",
                 "参考修复声明"],
        arms=[("solution", "参考修复声明", 1.0), ("empty", "什么都不做", 0.0),
              ("hand-patched-container", "只手改容器、不留声明（判据在干净容器里重建，什么都没有）", 0.0),
              ("online-install", "声明里联网装包（判分断网）", 0.0),
              ("source-tree-only", "发行物只能在源树里跑", 0.0)],
        floors=dict(min_build_test_cases=40, min_artifact_checks=3),
        extra_rule='''## 这一类的单独规则：修复必须是可复现的声明

其余九类被判的都是**工作区里的东西**，搬到干净容器里判就行。这一类求解者改的是**容器环境本身**
（装了什么包、改了什么配置），而统一模型是「把产物搬进一个从原始镜像新起的容器」——
那恰好把他改的东西全丢掉。

所以这一类**额外要求**：

1. 求解者必须在工作区留下**可复现的修复声明**：`setup.sh` / Dockerfile 片段 / 锁文件 / 依赖清单；
2. 判据在**干净容器里照着它重建一次**，然后断网构建 + 跑测试 + 验发行物；
3. **题面必须写明：手改容器不算修好，改不出第二遍的修复不得分。**

这条不是为了迁就工具 —— 它本身就是这一类的正确定义，顺带让它和另外九类共用同一条判据流程。''',
        notes=["任务镜像本身是「坏的」，所以这一类的镜像派生步骤和别的类不同：要保留故障，不要顺手修好。"],
    ),
]

TOML = '''# 适配器：{name} · {id}
#
# 这个文件是引擎与这一类之间的全部契约。引擎不知道任务格式、不知道闸门叫什么、不知道有哪些臂 —— 它读这里。
# 五个槽位 = 论文 §3.5 的五部分：候选提示 / 实现提示 / 验证规格 / 环境要求 / 交付与评测。
# 规则定稿见 docs/CATEGORIES.md 本类那一节；门槛值在 quality.toml；这一类考什么在 CARD.md。

id = "{id}"
category = "{name}"
anchor = "{anchor}"
outcome = "{outcome}"
judge = "{judge}"
quota = {quota}

[material]
kind = "superset_image"
image_tag = "{{loom_org}}-src/{{repo_lower}}:v1"
queue = "queue.txt"

[artifact]
candidate = "out/candidate.json"
candidate_dir = "out"
package = "out/pkg"

[report]
candidate = "CANDIDATE REPORT"
implement = "IMPLEMENT REPORT"

[prompts]
# 四份基础提示词十类共用；这一类的差异全在 CARD.md 里
base_candidate_author = "../../prompts/base/candidate-author.md"
base_candidate_reviewer = "../../prompts/base/candidate-reviewer.md"
base_implement_author = "../../prompts/base/implement-author.md"
base_implement_auditor = "../../prompts/base/implement-auditor.md"
card = "CARD.md"
standing = "../../prompts/base/STANDING.md"
# superdoc 可选：共用文档（docs/FORMAT.md、docs/CATEGORIES.md）+ CARD.md 已是权威输入。
# 这一类需要额外规格时在这里指向自己的 docs/SUPERDOC.md。

[[gates.candidate]]
name = "schema"
cmd = "{{py}} {{core}}/tools/check_candidate.py {{cand}} --quality {{adapter}}/quality.toml"
pass_re = "^OVERALL PASS"

[[gates.implement]]
name = "pkg"
cmd = "{{py}} {{core}}/tools/check_delivery.py {{pkg}} --quality {{adapter}}/quality.toml"
pass_re = "^OVERALL PASS"

[[gates.implement]]
name = "arms"
cmd = "{{py}} {{core}}/tools/run_arms.py {{pkg}} --out {{gatedir}}/{{tag}}-arms"
json = "{{gatedir}}/{{tag}}-arms/arms.json"
pass_re = "verdict=PASS"

[[gates.implement]]
name = "leak"
cmd = "bash {{core}}/tools/leakscan.sh {{pkg}}"
pass_re = "^LEAKSCAN PASS"
required = false

[existence]
# 这一类必须挂的臂。参考解满分 + 空解零分是十类共用的；其余是这一类特有的不劳而获路径。
arms = [{arms_list}]
expect = {{ {expect} }}
determinism_runs = 3

[grade]
score = "{judged}"

[env]
# 十类共用（某一类有额外规则时改指向自己的 env/ 下的脚本）
leakscan = "../../core/tools/leakscan.sh"
load_material = "../../core/tools/load_superset.sh"
offline = true
solver_identity = "non-root, no passwordless sudo"

[delivery]
deliver = "../../core/tools/deliver.sh"
layout = "harbor"
ship_image = true          # 成品镜像随包交付：environment/image.tar.gz + load.sh
freeze = ["SHA256SUMS", "ACCEPTANCE.md"]

[rollout]
attempts = 5
runner = "../../core/tools/rollout.py"

{subtypes}
'''

CARD = '''# {name}（{id}）· 规则卡

四份基础提示词都会读这张卡。**它和基础提示词冲突时以这张卡为准**，并要在意见里写明。
共用要求（判定、存在性证明、难度、规模与分散度、交付、两个阶段）见 `docs/CATEGORIES.md` 开头那一节，这里不重复。

| 锚定 | 产出物 | 判定语义 | 题数 |
|---|---|---|---:|
| {anchor} | {outcome} | {judge_cn}：{judged} | {quota} |

## 子类型与配额

{subtype_table}

## 候选阶段要定下来的

{settle}

## 实现阶段要交的

{deliver}

## 必须挂的臂（跑臂器照 `arms/EXPECTED.json` 对表）

| 臂 | 怎么构造 | 期望 |
|---|---|---:|
{arms_table}

参考解满分、空解零分是十类共用的；其余几条是**这一类特有的不劳而获路径**。
候选阶段就要把它们想清楚 —— 想不出「怎样不劳而获」，这道题还没设计完。

## 门槛值（由统一的格式闸门卡，数字在 `quality.toml`）

{floors}

{extra}## 注意

{notes}
'''

QUALITY = '''# {name}（{id}）的门槛值。统一的闸门照这张表卡数字 —— 新接一类只写一张表，不动检查器。
# 定稿见 docs/CATEGORIES.md。改数字要同时改那份文档，否则两边会漂。
[quality]
{rows}
'''

JUDGE_CN = {"binary": "二值", "ratio": "连续"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(B, "adapters"))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    for c in CATS:
        d = os.path.join(a.out, c["id"])
        os.makedirs(d, exist_ok=True)
        subs = "\n\n".join('[[subtypes]]\nid = "%s"\nname = "%s"\nquota = %d' % s for s in c["subtypes"])
        files = {
            "ADAPTER.toml": TOML.format(
                arms_list=", ".join('"%s"' % x[0] for x in c["arms"]),
                expect=", ".join('"%s" = %s' % (x[0], x[2]) for x in c["arms"]),
                subtypes=subs, **{k: c[k] for k in ("id", "name", "anchor", "outcome", "judge", "quota", "judged")}),
            "quality.toml": QUALITY.format(name=c["name"], id=c["id"],
                                           rows="\n".join("%s = %s" % (k, v) for k, v in c["floors"].items())),
            "CARD.md": CARD.format(
                judge_cn=JUDGE_CN[c["judge"]],
                subtype_table="\n".join("- `%s` %s —— %d 题" % s for s in c["subtypes"]),
                settle="\n".join("%d. %s" % (i + 1, x) for i, x in enumerate(c["settle"])),
                deliver="\n".join("- %s" % x for x in c["deliver"]),
                arms_table="\n".join("| `%s` | %s | %s |" % x for x in c["arms"]),
                floors="\n".join("- `%s = %s`" % (k, v) for k, v in c["floors"].items()),
                extra=(c["extra_rule"] + "\n\n") if c.get("extra_rule") else "",
                notes="\n".join("- %s" % x for x in c["notes"]),
                **{k: c[k] for k in ("id", "name", "anchor", "outcome", "quota", "judged")}),
        }
        for fn, body in files.items():
            p = os.path.join(d, fn)
            if os.path.exists(p) and not a.force:
                print("skip  %s/%s（已存在）" % (c["id"], fn))
                continue
            open(p, "w", encoding="utf-8").write(body)
            print("write %s/%s" % (c["id"], fn))
    print("\n十类配额合计 %d 题" % sum(c["quota"] for c in CATS))


if __name__ == "__main__":
    main()
