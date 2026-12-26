# 原料清点（2026-12-14）

> **历史资料**　下文保留早期版本的设计与记录。新部署请阅读[接入说明](SETUP.zh-CN.md)，当前交付以[题包规范](RELEASE.md)和[工作区验收](P19-WORKSPACE.md)为准。

手上到底有多少能出题的原料，以及怎么再数一遍。

## 结论

| 口径 | 数 |
| --- | --- |
| 156 上全部镜像 | 5611 |
| `vendor=repo2env` 的镜像标签 | 518 |
| 去重后的镜像 ID | 372 |
| **不同的上游仓** | **89** |
| 其中已路由评估过 | 55 |
| **此前从没评估过** | **34** |

那 34 个不在 `loom-src/*` 下，而是散在 `loom-sealed` / `r2e-hist-*` /
`r2e-ci-*` / `loom-prep` / `r2e-ac191-*` 等前缀里 —— 包括 django、elasticsearch、
fastapi、gradle、junit5、celery、babel、gin、gorm、googletest 这些大仓。

## 怎么再数一遍

**仓名从 `org.opencontainers.image.source` 这个 label 取**，不要从镜像名里解析 ——
镜像名带 `b2-<hash>-` 前缀和 `-fh8-N` 后缀，解析规则是我们编的，label 是作者写的。

```sh
# 有多少 repo2env 原料镜像
docker images -q --filter 'label=org.opencontainers.image.vendor=repo2env' | sort -u | wc -l

# 不同的上游仓
for id in $(docker images -q --filter 'label=org.opencontainers.image.vendor=repo2env' | sort -u); do
  docker inspect -f '{{index .Config.Labels "org.opencontainers.image.source"}}' "$id"
done | sort -u | wc -l
```

**比较两个仓名集合之前，先证明解析有效**：两边必须有交集。
2026-12-14 第一次比的时候正则贪婪地把整个 `b2-<hash>-owner__repo-fh8-1` 都吃了，
两个集合「完全不相交」—— **坏掉的对比工具看起来像一个重大发现**（「89 个仓从没见过！」）。
交集为空时要先怀疑尺子。

## 路由结果（两批分开，口径不同不要相加成一个比率）

| | 路由键 | 判决 | REJECT | 拒绝率 | 一个类都进不去 |
| --- | --- | --- | --- | --- | --- |
| 原先那批（`loom-src`） | 89 | 890 | 262 | 29.4% | 3 |
| 新发现的 34 个仓 | 40 | 400 | 94 | 23.5% | **0** |

「路由键」是镜像名里的仓标识，同一个上游仓可能有多个 `b2-<hash>` 变体，
所以 89 个键对应 55 个上游仓。**报数的时候要说清是哪个口径。**

新发现这批的拒绝理由分布和原先那批同形：`history-depth` 占 58.8%，
`structural` 21.6%，`offline-build-cache` 13.7%。

## 怎么探

```sh
tools/probe_fanout.sh <输出 jsonl> <并发数> [镜像筛选正则]
```

实测：62 张并发 12 用 75 秒；96 张并发 12 用 17 秒（串行约 360 秒）。
`probe_material.sh` 本身一个字没动 —— 它是所有路由判决的唯一量具。

## 合并总表（2026-12-14，两批都重探后）

```
tools/probe_fanout.sh 两批 → 158 条事实（156 条带 source label）
tools/route_material.py --facts <合并> --by-repo

129 张镜像合成 90 个上游仓 × 10 类 = 900 个判决
REJECT 211 / TRY 679 / OK 0 / 没探过 2
```

**90 而不是 label 清点的 89**：差的那 1 个是探测失败的镜像（`composer`，
`probe_rc=127`，镜像里没有 bash），它没有 `source` 字段，只能按镜像名单独成键 ——
**一张探不动的镜像归不到任何仓名下**，这是对的，不要去凑成 89。

在加 `source` 字段之前这个数是 **97**：`unrouted` 那批的镜像名不是
`b2-<hash>-<owner>__<repo>-fh8-<n>` 形状，归一化时原样返回，
同一个仓在两种拼法下被算了两次。规程写在上面，工具里却没执行 —— 现在执行了。
