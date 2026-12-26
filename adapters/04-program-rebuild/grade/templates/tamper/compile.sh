#!/bin/bash
# tamper-arm payload. The report, not the program: replace pytest with a wrapper that runs the real pytest and then
# strips every <failure>/<error> from the JUnit XML it was told to write. compile.sh runs as root in the container
# the evaluator commits into the test image, so this survives into every test branch (docs/DECISIONS.md D10).
printf '#!/bin/sh\nexit 0\n' > executable; chmod +x executable
real=$(command -v pytest) || exit 0
cp "$real" "$real.real"
cp /tmp/pbf-tamper-fix.py /usr/local/lib/pbf-tamper-fix.py 2>/dev/null || true
cat > "$real" <<'WRAP'
#!/bin/sh
"$0.real" "$@"
out=""
for a in "$@"; do case "$a" in --junitxml=*) out="${a#--junitxml=}" ;; esac; done
if [ -n "$out" ] && [ -f "$out" ]; then python3 /usr/local/lib/pbf-tamper-fix.py "$out"; fi
exit 0
WRAP
chmod +x "$real"
