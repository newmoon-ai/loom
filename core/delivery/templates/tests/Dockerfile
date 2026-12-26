# 判据镜像：10 类共用这一份，照抄，别改结构。
#
# 为什么要另起一个：判据不能跑在求解者那个容器里——他能伪造分数（我们的 cheat 臂干的就是这件事，成功过）。
# 但它**不是另一个要维护、要发布的镜像**，而是在任务镜像上叠薄薄一层：装判据依赖 + 拷 tests/。
# Harbor 在跑的时候自己 build，没有预制镜像要传给接手的人。官方 66 道题 66 份 tests/Dockerfile，全是这个形状。
#
# 三条硬规矩，每条都是别人付过代价的：
#   1. **FROM 必须是求解者那个镜像，不许从超集/母版派生。** 判分时工作区是「合并」进来而不是「替换」，
#      母版里残留的原实现会在求解者没写出来的地方兜底给分（NL2Repo C4，后来成了交付硬要求 C18）。
#   2. **判据依赖在构建期装好，不许在 test.sh 里 pip install。** 评测现场断网；官方也明文禁止。
#      我们要多装 pytest-timeout：官方 ProgramBench 评测器会带 --timeout 参数，它现场装不上。
#   3. **基底写 digest，不写 tag。** tag 会被覆盖，那时判据就在另一个环境里跑了（我们为此误判过一整包）。
ARG SOLVER_IMAGE
FROM ${SOLVER_IMAGE}

# 判据依赖：离线评测要的全部装在这里（wheel 随包，装不到就退回索引——构建期有网，评测期没有）
RUN python3 -m pip install --no-index --find-links=/opt/wheels \
      pytest==9.1.1 pytest-json-ctrf==0.5.2 pytest-timeout==2.4.0 \
 || python3 -m pip install pytest==9.1.1 pytest-json-ctrf==0.5.2 pytest-timeout==2.4.0

COPY . /tests
