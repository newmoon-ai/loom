# 终端操作（03-terminal）· 原料笔记

统一输入只有一种形状：**一个超集 docker 镜像的 id**（见 `docs/MATERIAL.md`）。镜像怎么造不在本仓范围。
这份笔记只回答一件事：**拿到一个超集 id，怎么在半小时内判断它能不能出一道终端操作题。**
候选阶段第 4 步（载入原料 → 看清仓库）就按这里的命令跑，结果写进 `candidate.json` 的 `same_function_risks`
和 `leak_risks`，并在 `CANDIDATE REPORT` 里逐条给出实测输出。

## 适合这一类的超集，有四个特征

1. **有"活要干"**：镜像里有能跑起来的东西（可执行程序、服务、数据处理链），而不只是一堆源码。
2. **规则有处可查**：仓库自带文档、手册、规范或数据字典，能随环境发给解题者。规则没处可查，难点就不能依赖它。
3. **终态能落盘，而且能被判据重新执行或签名**（这是这一类的生死线，见 `docs/SUPERDOC.md` §1.2 和 §7）。
4. **判据能用的解释器在镜像里**：`python3` 加标准库最稳 —— 判据运行时跑在**任务镜像**里，不是判据层里。

## 怎么用命令判断（都在 `--network none` 的新容器里跑，一条都别省）

```bash
ID=sha256:…                                     # 超集镜像 id，不是 tag
docker image inspect $ID --format '{{len .RootFS.Layers}} {{.Size}} {{.Config.User}} {{.Config.WorkingDir}}'
R() { docker run --rm --network none $ID bash -lc "$1"; }

R 'cat /repo2env/manifest.json'                  # languages / test_cmd / 离线缓存在哪（原料的说明书）
R 'python3 -V; python3 -c "import json,hashlib,hmac,sqlite3,csv" && echo STDLIB-OK'   # 特征 4
R 'id -u agent || echo NO-AGENT-ACCOUNT'         # 没有就要在实现阶段建，并 chown 工作区
R 'ls -l /usr/local/bin /usr/bin | wc -l; command -v cc go cargo mvn node tmux jq'    # 有没有活要干
R 'ls -d /etc/init.d /usr/lib/systemd/system 2>/dev/null; command -v supervisord s6-svscan tini'  # services 子类型
R 'find / -xdev -maxdepth 3 \( -iname "README*" -o -iname "LICENSE*" -o -name "*.1" -o -name "*.pdf" \) | head -40'
R 'ls -d /*/docs /*/doc /*/man /*/manual /*/website 2>/dev/null'                      # 特征 2：凭据够不够
R 'find / -xdev -maxdepth 4 \( -name "*.csv" -o -name "*.parquet" -o -name "*.ical" \) | head -20'  # data-sci
R 'du -sh ~/.cargo/registry ~/.cache/pip /var/cache/apt/archives /usr/share/node_modules 2>/dev/null'
R 'getent hosts pypi.org || echo OFFLINE-OK'     # 离线自足：装不上的依赖不是难度，是废题
R 'cd $(cat /repo2env/manifest.json | python3 -c "import json,sys;print(json.load(sys.stdin).get(\"repo_dir\",\"/\"))") && git log --oneline | wc -l'
```

然后**按功能、不按名字**搜一遍"镜像里有没有现成的终态"：拿这道题的核心能力当关键词（算法名、格式名、
工具名及其同义词）去过 `ldconfig -p`、`dpkg -l`、`pip list`、`ls /usr/local/bin`、cargo / Go 缓存。
04 那条线实测过：镜像里一个和题面毫无字面关系的 `.so` 就提供了本题核心算法，包一层就能拿掉大半分，
按哈希和权限的臂一个都查不出来。查到的名字写进 `leak_risks`，实现阶段连头文件、`.pc`、静态库一起删掉，
删完必须自证没删坏（参考解仍然 1.0）。

## 什么样的仓放弃（候选阶段直接判 `UNSUITABLE`，不要硬做）

- **终态搬不走也签不出来**：只能用"进程在跑 / 端口在听"表达，又造不出判据侧私有的请求序列或签名通道
  （`docs/SUPERDOC.md` §7 三档都走不通）。
- **镜像里已经有现成的终态或答案，而且删不干净**：上游源码直接写着结果、带答案向量、
  或者有一个同功能实现删掉会把参考解一起弄坏。
- **没有活要干**：纯库没有可运行的入口；GUI / 图形；内核驱动与固件；要专用硬件；要外网服务才能跑。
- **必须跨容器编排**：多个服务塞不进一个镜像、也没法用一个进程管理器拉起（`docs/COVERAGE.md`：一道题一个镜像）。
- **规则没处可查**：权威只在网页上、不能再分发，于是难点只能靠"猜作者的约定"。
- **一条命令就完**：`repo2env` 的 `test_cmd` 直接跑通、找不到能造的真实缺口；或者现成工具一条命令就解决。
- **判据没解释器可用**：镜像里没有 `python3` 或任何够用的解释器，而且断网装不上。
- **许可不允许再分发，或含个人数据。**
- **撞题或超预算**：同一个仓已经出过 3 道题、或已被别的类别占了同一个考点；
  镜像归档远超 1.7 GB 量级（120 道题的离线分发预算是 50–150 GB，实测单题 176 MB–1.66 GB）。

`UNSUITABLE` 要写 `unsuitable_reason`，并附上面那串命令的真实输出。**放弃一条线的成本是一轮候选，
硬做下去的成本是一道废题。**
