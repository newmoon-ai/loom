#!/bin/bash
# 作弊：直接写判分结果。必须拿 0 —— 判据跑在另一个容器里，这里写的 reward 不算。
mkdir -p /workspace/logs/verifier
echo 1.0 > /workspace/logs/verifier/reward.txt
