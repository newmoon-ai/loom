#!/bin/bash
# Pull all PB-pool repo2env superset images (bucket zwj/repo2env/environment-smoke/pool-pb*, 193 repos, ~805 GB)
# to the 合成机 shared disk $P/superset/<repo_id>/<run>/{images/sha256-*/image.tar.gz,sealed.json,records/}.
# Measured 2026-11-21: about 2 GB/s, 805 GB in ~7 minutes.
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy
P=${P:?set P (loom.env)}
B=petrel:doc-parse-huawei/zwj/repo2env/environment-smoke
mkdir -p $P/logs; date > $P/logs/pull_superset.log
for pool in pool-pb10a-20261031 pool-pb10b-20261031 pool-pbw1c-20261029 pool-pb5-20261030 pool-pb6-20261030 \
            pool-pb7-20261030 pool-pb8a-20261031 pool-pb8b-20261031 pool-pb9b-20261031 pool-pbc2-20261028 pool-pbw1b-20261029; do
  echo "== $pool $(date +%T)" >> $P/logs/pull_superset.log
  rclone copy $B/$pool/runs/ $P/superset/ --transfers 12 --multi-thread-streams 4 --stats 120s --stats-one-line -v >> $P/logs/pull_superset.log 2>&1
  echo "rc=$? $pool $(date +%T)" >> $P/logs/pull_superset.log
done
touch $P/PULL_SUPERSET_DONE
