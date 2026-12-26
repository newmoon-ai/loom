# 踩过的坑

按主题追加,写清现象、原因、做法。

## 网络与访问(11-21)

- **pod 网段和执行机网段互不通。** 合成机所在网段到执行机网段不通,反向也不通。两边都能到的只有对象存储桶。
- **Mac → 某台执行机报"主机密钥变了"、Mac → 另一台公钥被拒。** 没有接受新密钥;从第三台跳(`ssh -o BatchMode=yes <执行机>`)。
- **对象存储上 `rclone cat` 返回空、rc=0。** 下载一律 `rclone copy`,先 `unset` 所有代理变量。
- **堡垒机按每次新登录计数。** 连合成机只用一个 ControlMaster(`~/.ssh/sockets/<合成机>`),循环/守护进程里不要新开 ssh。

## 合成机 运行环境(11-21)

- **没有 ensurepip。** `python3 -m venv` 失败;用 `--without-pip` 建 venv,再用 wheelhouse 里的 pip wheel 装(`python pip-*.whl/pip install --no-index …`)。
- **没有外网。** 一切依赖都在别处打包、经桶带进来:评测器 wheel(`<桶前缀>/$LOOM_ORG/wheelhouse-py312/`)、测试运行器 wheel(`wheelhouse-testrunner/`)、CLI。
- **vfs 驱动会把节点 inode 用光(11-20 平台告警)。** overlay2 不能叠在 pod 的 overlay 根上,`/jobutils` 只读,所以 docker 数据放 tmpfs。
- **rollout 侧重启 docker 的脚本会 `pkill -x dockerd` / `pkill -9 -x containerd`,连我们的 daemon 一起杀。** 被杀后重开 tmux `pbloom-dockerd` 即可。
- **skopeo 的 `docker-daemon:` 传输报 "closed pipe"(某台执行机,skopeo 1.13)。** 先 `docker-archive:` 落成 tar 再 `docker load`。
- **`ps` 的 etime 在这台 pod 里偏小约 12 分钟**(lxcfs 伪造 `/proc/uptime`、`/proc/stat`,etime 是按容器 boot 时间算的)。
  判断一轮跑了多久要用 `ps -o lstart` 或 `.running` / `rounds/*.meta` 里记的时间,别用 etime——我差点据此误判成"轮次被重复启动"。
- **`pkill -f` 在 ssh 一行命令里会杀掉自己的会话(exit 255)**,哪怕用了 `[p]` 括号技巧:我那条命令后半段有
  `python3 code/tools/pbforged.py`,远端 `bash -c` 的命令行因此命中模式。只按显式 PID 杀。
- **合成机上还有别的会话在跑 rollout**(`docker exec -e HOME=/logs/home … /usr/local/bin/claude`)。我们的 agent 是
  `$P/bin/claude`,按这个区分;清理进程、容器、镜像前先确认是自己的。

## PB 格式(11-21)

- **测试名 = JUnit `classname.name`。** 在 `/workspace` 跑 `pytest eval/tests/` 得到 `eval.tests.<模块>[.<类>].<函数>[参数]`;`tests.json` 必须逐字一致,否则评测器记 `missing_from_junit_xml`。
- **镜像名必须全小写。** `P-H-C` 这种大写 owner 直接进 tag 会 `rc=125 repository name must be lowercase`(PB lane 11-13)。
- **官方 blob 里夹着整个仓库的文件**(cmatrix 的 blob 有 `cmatrix.c`)。测试时源码出现在 /workspace 无所谓(可执行文件已编好),但我们的 blob 只放 `eval/`。
- **官方 `run.sh` 可被提交改判——实测拿满分。** 它在 /workspace 下跑 pytest,提交里的 `conftest.py`、`eval/tests/conftest.py`、
  和测试 import 的同名模块都会被加载。合成任务上量到:官方朴素入口 cheat = **1.0**,我们的加固入口 cheat = **0**
  (`docs/EVIDENCE.md` §2)。见 D8。
- **11-07 交付的做法更稳:把套件搬出 /workspace 再跑。** 它 `rm -rf /workspace/eval` 后把 suite 拷到 `/tests`(root,0700),
  以 root 在那里跑,所以 /workspace 里的任何东西都够不到测试代码。我们的加固是在 /workspace 里打补丁,效果同样是 0 分,
  但那个结构更干净,新线可以考虑直接采用。
- **`compile.sh` 是 root 在编译容器里跑的,这个容器被 commit 成测试镜像。** 提交可以改写 pytest 本身,
  任务包堵不住。见 D10 和 `docs/EVIDENCE.md`(`tamper` 臂的实测)。
- **superset 镜像带 repo2env 的东西**:`/repo2env`(测试、wheelhouse、清单)、`/workspace/.repo2env`、构建中间产物(`*.gcda`、`target/`),做 cleanroom 时全删,并且拍平。
- **依赖缓存里可能有同一作者发布的核心库**(例如程序逻辑在作者另发的 crate 里),这等于泄漏实现,审计要查。
