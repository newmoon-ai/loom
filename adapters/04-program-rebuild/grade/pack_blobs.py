#!/usr/bin/env python3
"""pack_blobs.py <pkg_dir>: for every tasks/<iid>/tests/<branch>/, write eval/MANIFEST (the files this blob
ships; run.sh deletes anything else under eval/) and a deterministic blobs/<iid>/tests/<branch>.tar.gz whose
root holds eval/ -- byte-for-byte what the evaluator streams into /workspace."""
import gzip
import io
import os
import sys
import tarfile

pkg = sys.argv[1]
for iid in sorted(os.listdir(os.path.join(pkg, "tasks"))):
    troot = os.path.join(pkg, "tasks", iid, "tests")
    for b in sorted(os.listdir(troot)):
        src = os.path.join(troot, b)
        files = []
        for d, dirs, fs in os.walk(src):
            dirs[:] = sorted(x for x in dirs if x != "__pycache__")
            for f in sorted(fs):
                rel = os.path.relpath(os.path.join(d, f), src)
                if rel in ("eval/results.xml", "eval/MANIFEST") or f.endswith(".pyc"):
                    continue
                files.append(rel)
        files.append("eval/MANIFEST")
        open(os.path.join(src, "eval", "MANIFEST"), "w").write("\n".join(sorted(files)) + "\n")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as t:
            dirs_added = set()
            for rel in sorted(files):
                parts = rel.split("/")[:-1]
                for i in range(1, len(parts) + 1):
                    dd = "/".join(parts[:i])
                    if dd not in dirs_added:
                        ti = tarfile.TarInfo(dd); ti.type = tarfile.DIRTYPE; ti.mode = 0o755; ti.mtime = 0
                        t.addfile(ti); dirs_added.add(dd)
                full = os.path.join(src, rel)
                ti = tarfile.TarInfo(rel); ti.size = os.path.getsize(full); ti.mtime = 0
                ti.mode = 0o755 if (rel.endswith(".sh") or os.access(full, os.X_OK)) else 0o644
                with open(full, "rb") as fh:
                    t.addfile(ti, fh)
        dst = os.path.join(pkg, "blobs", iid, "tests", b + ".tar.gz")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as fo:
            with gzip.GzipFile(fileobj=fo, mode="wb", mtime=0) as gz:
                gz.write(buf.getvalue())
        print("%s %d files" % (dst, len(files)))
