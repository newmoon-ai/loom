# 什么样的超集镜像能出缺陷修复题

统一输入只有一个超集镜像的 id（`docs/MATERIAL.md`）。这份笔记只回答一件事：
**拿到一个超集 id，怎么在半小时内判断它能不能出这一类题。** 全部探查都在
**断网的新容器**里做（`docker run --rm --network none <超集 id> bash -lc '…'`），不要弄脏镜像。

## 这一类对仓库的要求（缺一条就要想清楚怎么补，补不上就 `UNSUITABLE`）

1. **有自己的测试套件，并且在镜像里离线全绿。** 这是 P2P 的唯一来源，也是「注入后仍然全绿」的基线。
2. **具名测试够多。** P2P ≥ 50 是门槛，但 `max_single_function_share ≤ 0.2` 会把实际需要顶上去：
   上游有 30 条参数化的测试函数时，冻结集合要做到 ≥150 条。所以**收集得到的具名测试 ≥ 150** 才算宽裕。
3. **有可复现的故障面。** 有 CLI 或 API 入口能跑出用户看得见的现象（输出、报错、落盘文件），
   这样题面才有真实的日志/崩溃转储可给。
4. **有两跳以上的内部数据路径。** 入口 → 变换 → 落地/渲染分在不同模块，病灶才藏得住（`cross-module` 的前提）。
5. **断网能从源码重建。** 编译型语言和带 C 扩展的 Python 尤其要先验：判据会删掉提交里的构建产物重建。
6. **确定性。** 同一套测试两次运行逐条一致；没有随机顺序插件、没有联网测试、没有时钟敏感测试，或者能稳定剔除。
7. **（`concurrency` 子类型）有线程/异步/进程池代码，且有可插桩的同步点**，能不靠 sleep 固定时序。

## 探查命令（按顺序，前一步不过就不用做后一步）

```bash
# 0. 原料自述。repo2env 产的超集在这里写了 languages / test_cmd / 离线缓存位置
cat /repo2env/manifest.json 2>/dev/null || ls /workspace /src /repo 2>/dev/null
# 1. 历史在不在（决定能不能走「真实历史缺陷」那条路，见 SUPERDOC §2）
git -C <repo> log --oneline 2>/dev/null | wc -l
# 2. 基线：整套测试离线跑一遍，记通过/失败/跳过与耗时
time <test_cmd>                      # 失败集合要稳定，剔除比例 ≤5%
# 3. 规模：收集得到多少具名测试
python3 -m pytest --collect-only -q | tail -3        # Python
go test -list '.*' ./... | grep -c '^Test'           # Go
cargo test -- --list | grep -c ': test$'             # Rust
# 4. 模块结构与调用深度（找两跳以上的数据路径）
find <repo> -name '*.py' -not -path '*/test*' | sed 's|/[^/]*$||' | sort -u | head -40
# 5. 第二份干净副本在哪（SUPERDOC 红线 1，这一类最容易死在这里）
pip list 2>/dev/null | grep -i <包名>; python3 -c 'import <包名> as m; print(m.__file__)'
find / -xdev -name '<包名>*' \( -name '*.whl' -o -name '*.tar.gz' -o -name '*.egg-info' \) 2>/dev/null
ls -d <repo>/target <repo>/build <repo>/dist 2>/dev/null; find / -xdev -name '*.so' -newer /etc/hostname | head
# 6. 确定性：第 2 步连跑两次，逐条 diff
# 7. 并发面（只有 concurrency 子类型要）
grep -rln 'threading\|asyncio\|sync.Mutex\|tokio::spawn' <repo> | head
```

第 5 步的结论要原样写进 `candidate.json` 的 `leak_risks`：**每一份副本要么一起注入同样的缺陷、要么删掉。**

## 直接放弃

- 测试套件跑不起来、大面积失败、或两次运行结果不一致（剔除 > 5%）—— P2P 无从冻结。
- 具名测试 < 60：凑不出 P2P ≥ 50 还留余量。
- 单模块小工具、纯配置仓、纯文档仓：没有可藏病灶的深度。
- 测试需要网络、外部服务、数据库、GPU、硬件、真实时钟。
- 提交的源码在断网下重建不出来（依赖缓存不全、构建要拉东西）。
- 已装的那份干净副本删不掉，且测试硬依赖它、无法改成从工作区导入。
- 仓库的核心就是实现一个有名字的算法/协议，而唯一合理的注入点落在公开规范上 ——
  模型背得出规范，这是在考记忆；除非能把病灶放在仓库自定的行为上（04 的 argon2 实测就是这个教训）。
- 整个仓的行为面都是「跑一次就看到」的直白输出：找不到难度杠杆里任何一条的落点。
