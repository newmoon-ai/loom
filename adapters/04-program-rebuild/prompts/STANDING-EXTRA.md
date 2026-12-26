## 常设规则 · 本类附加（04-program-rebuild）

共用的那十条在上面，照常适用。这一类只有两处不一样：

1. **闸门走本类自己的那套**（这一类在收敛之前就已经在跑了，它的闸门是原生的，不是统一的那几个）。
   所以共用规则第 4 条里的命令，在本类换成：
   - 候选：`$ADAPTER/gate/check_candidate.py`
   - 实现：`$ADAPTER/gate/check_package.py`、`$ADAPTER/arms/arms.sh`、`$ADAPTER/env/leakscan.sh`
   - 交统一格式之前再跑一次：`python3 $ADAPTER/delivery/to_harbor.py …` 然后
     `python3 $CODE/tools/check_delivery.py <转换出来的包>` —— 原生包过了闸门**不等于**统一格式也过，
     实测漏掉过 `IMAGE.json.derived_from`（任务镜像没记自己是从哪个超集派生的），八个包全军覆没。
2. **交付物形状以 `$ADAPTER/docs/SUPERDOC.md` 为准**（共用规则第 3 条说的 `$DOCS/FORMAT.md` 是统一格式，
   本类的原生包形状在 SUPERDOC 里；两者冲突时，原生包按 SUPERDOC 做，再转成统一格式）。

> 这份文件存在的理由：之前本类**自己抄了一份完整的常设规则**，于是它漂了 ——
> 抄的那份还写着原生路径，而且少了共用的三条（没有外网；判据里会让分数变高的失败必须致命；
> 被会话压缩之后要重读输入原文）。规矩因此改成：共用的那份只有一处，**类别只许写自己的差异**。
