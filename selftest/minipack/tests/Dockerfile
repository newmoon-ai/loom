# 判据镜像 = 任务镜像 + 一层。这一层在断网机器上只做 COPY：pytest 已经在任务镜像里。
# 真题如果需要额外插件，把 wheel 随包放进 tests/wheels/ 再 --no-index 装，别指望评测现场有网。
ARG SOLVER_IMAGE
FROM ${SOLVER_IMAGE}
COPY . /tests
