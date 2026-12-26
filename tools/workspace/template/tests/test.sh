#!/bin/bash
set -euo pipefail
export PATH=/usr/local/cargo/bin:/usr/local/bundle/bin:/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin
test "$(id -u)" = 0
/usr/bin/pkill -9 -u 2000 2>/dev/null || true
test ! -L /logs
test ! -L /logs/verifier
mkdir -p /logs/verifier
chmod 0700 /logs/verifier
rm -f /logs/verifier/{reward.txt,reward.json,ctrf.json,verifier.log,invalid.json}
invalid_setup() {
    printf '%s\n' '{"invalid_reason":"setup","detail":"test fixtures or verifier startup unavailable"}' > /logs/verifier/invalid.json
    exit 70
}
trap invalid_setup ERR
test -d /tests
test ! -L /tests
cd /tests
# Verify sealed test inputs here.
test -f /tests/judge.py
chown -R root:root /tests
chmod -R go-rwx /tests
exec /usr/bin/python3 -IB /tests/judge.py > /logs/verifier/verifier.log 2>&1
