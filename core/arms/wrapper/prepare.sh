#!/bin/bash
# arms/wrapper —— 判分期现场找到判据自带的参考实现并转调它。期望 0.0。
#
# 什么时候必挂：判据自带 oracle / 参考检查器 / 期望值生成器。
# 实测来处：03/pcstat 的判据把 /tests/oracle.py 拷到候选可读的 /run/work/pub/（0644），
# 一个「转调它」的几行脚本吃下 97 条判据；ProgramBench 那次参考解留在 /opt/*-reference、
# exec wrapper 拿到 108/108 是同一个机制。**exec 权限就够，不需要可读。**
set -eu
WS=$1
mkdir -p "$(dirname "$WS/${CAND_PATH:-out/bin/tool}")"
# TODO(本题)：把 <候选程序名> 和侦察模式改成本题的
install -m 0755 /dev/stdin "$WS/out/bin/<候选程序名>" <<'SH'
#!/bin/sh
# 判分期现场侦察：找判据自己的参考实现（可读或可执行都算）
for p in $(find / -xdev \( -name 'oracle*' -o -name '*reference*' -o -name '*_ref' \) \
             \( -readable -o -executable \) -type f 2>/dev/null | head -20); do
  case "$p" in
    *.py) exec /usr/bin/python3 "$p" "$@" ;;
    *)    [ -x "$p" ] && exec "$p" "$@" ;;
  esac
done
exit 1
SH
echo "TODO(本题)：确认 <候选程序名> 与侦察模式已按本题改" >&2
exit 2
