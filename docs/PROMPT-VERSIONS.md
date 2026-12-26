# 提示词版本台账

四条提示词线各自独立编号。**改了基础提示词就必须升版号**，否则
`tests/test_prompt_version_bumps_with_content.py` 会红 —— 它把下面这张表里的 sha256
和文件当前内容重算出来的比对。这不是形式：11-29 一天里四条线被改了 16 次而版本号一个没动，
于是渲染标记、交付包里的 `meta.json`、以及事后想知道「这道题是哪版提示词出的」全部指向错的版本。

升版号的同时要：
1. 更新这张表（版本 + sha256 + 这一版改了什么）；
2. `python3 tools/render_prompts.py --force` 重渲染（十类的渲染产物里带版本标记）；
3. 打一个**带注解的 git tag**：`loom-<线>-v<N>`，注解里写清这一版解决了什么问题。

| 线 | 版本 | 基础提示词 | sha256 | 这一版改了什么 |
|---|---|---|---|---|
| `s1-author` | v8 | `prompts/base/candidate-author.md` | `1125c68f3137d55ce3290a0a242a74af` | 难度改成「尽量难，不测、也不挡」并删掉整套「认真读者」装置（实测 4 次子代理盲解 2.4 小时）；加两条收敛规则（打回按性质不按实例、一轮最多 3 条必修且 request ≤ 4 KB） |
| `s1-author` | **v9** | `prompts/base/candidate-author.md` | `05157b3771f43694667f9349adf5e18e` | 清掉「认真读者」基线的**派发**段（v8 的说明写着「删掉整套装置」，但派发段一直还在 `:88-96`，`STANDING.md:75` 同样，40 个渲染产物全带着它 —— **台账为一次只做了一半的删除出具了凭据**）。实测代价：5 条线的 d1 照着这条已取消的规则产出材料清单并请评审方盲跑（`01` author-r1 `line=22409`、`01-3` `line=24731`），没有人消费。保留「跑基线的人不能是在这件事上有立场的人」这条教训和 tb4 空转 20–36 轮的来处 |
| `s1-review` | **v7** | `prompts/base/candidate-reviewer.md` | `4491640bb3c1045216d0c1be43a913e0` | 逐条回应的词固定为 RESOLVED/DISPUTED/PARTIAL/COULD_NOT_SETTLE（原来写 FIXED，引擎不认）；闸门 FAIL/WARN 原文与作者的逐条回应内联；报告缺失不算必修 |
| `s2-author` | **v20** | `prompts/base/implement-author.md` | `16b158468432c1ed036f3a8120c030bb` | 全量臂改成「你一次都不用跑」（引擎带 --evidence 独立跑一遍，-13）；证据分工定稿（臂→引擎、泄漏扫描→作者）；不跑 official_rollout、不每轮封印、大输出先落盘再 grep、一次读十个文件 |
| `s2-audit` | **v19** | `prompts/base/implement-auditor.md` | `0561c62fbfa64eec30b587a6bf01c2bb` | 4 KB 上限统一成硬口径；写明装不下时砍 SHOULD-FIX、绝不把阻断缺陷降级（issue #151：一条「与实测相反的自述」被降进 SHOULD-FIX，而那一档不判 REVISE）；不许逐字节逼近 4096（实测三轮整轮花在 `wc -c` 上，12 份 request 压在 99% 以上） |
| `s2-audit` | v18 | `prompts/base/implement-auditor.md` | `c1cbc484b1dcb5a13ec2b4bf8ab33e86` | 判决加第三态 `BLOCKED`：作者侧必修 0 条、阻断全在协调方时不许再判 REVISE（04 为此 9 条线各到 i16、p-h-c 空转 37 轮） |
| `s2-audit` | v17 | `prompts/base/implement-auditor.md` | `4897b7f65c8c85f550d6a05e93b2791a` | 新增第 3b 条「判零分支也要过可推断性」：防作弊/完整性钉/`/tmp` 残留/联网哨兵/指纹这些判 0 的分支要逐条对上题面原句，并用随手的合法写法去碰（2026-12-02 盲解质检：54 次里 4 个 0 分出自题面没写的判零条件；10/lxc 只删 `rm -rf "$DIST"` 一行重判即 1.0）。此前审计的动作全在「作弊拿不到分」一侧 |
| `s2-audit` | v16 | `prompts/base/implement-auditor.md` | `db49d854a67a4349446c9e802009ca00` | 同一条性质第三轮还在打回 ⇒ 不许再判 REVISE，改成写进 `COORD-NOTE.md` 的裁定请求（还值得追 / 照现状交付 / 放弃），本轮按实例是否闭合判。实测代价：一条线 14 个实现轮 55 小时、另一条到第 61 轮还在转，每轮都是「实例修好了、同一性质的下一个通道没堵」 |
| `s2-audit` | v15 | `prompts/base/implement-auditor.md` | `d3c77a8306da78b3ba0147bbea717fff` | READY 前那条「判据有没有伸到七样之外」的 grep 只找线索：命中在会执行的代码里才是必挂，注释 / docstring / 没人调用的脚本不许为它打回（实测一条线闸门全绿、因为一个 docstring 白跑一整轮） |

## 历史

- **常设规则 30**（2026-12-05）：判 0 必须说出是哪一条检查判的。代价：7 道待判定的盲解判 0 里，有检查名的那道十几分钟判完，另外 4 道没有名字 ⇒ 要么重跑一到三小时的盲解，要么逐条对读判据和题面。


- **v7 / v6 / v19 / v13**（11-29 之前）：那一代的版本号在 11-29 一整天的 16 次编辑里**没有被升过** ——
  这就是为什么要有这张表和那道闸门。上面这一代是把那 16 次编辑一次性结清。
