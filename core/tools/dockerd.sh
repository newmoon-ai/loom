#!/bin/bash
# Loom private dockerd on 合成机 (tmux loom-dockerd): own 300G tmpfs, own socket, exec-root, cgroup parent.
# Never touches the rollout daemon (/var/run/docker.sock, /docker-ovl). NOTE: the rollout side's restart script runs
# `pkill -x dockerd` and `pkill -9 -x containerd`, which would kill this daemon too; just start it again.
set -u
SIZE=${PB_TMPFS_SIZE:-300G}
MNT=/docker-pb
mkdir -p $MNT
mountpoint -q $MNT || mount -t tmpfs -o size=$SIZE,mode=0711 tmpfs $MNT
mkdir -p $MNT/data /var/run/docker-pb
exec dockerd --data-root=$MNT/data --exec-root=/var/run/docker-pb --pidfile=/var/run/docker-pb.pid \
  -H unix:///var/run/docker-loom.sock --storage-driver=overlay2 --iptables=false --ip6tables=false \
  --bridge=none --exec-opt native.cgroupdriver=cgroupfs --cgroup-parent=/Loom
