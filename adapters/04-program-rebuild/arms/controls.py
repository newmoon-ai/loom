"""Adapter-specific preparation and export checks."""
import json
import os

def _control_prepare(pkg, p, arm, user):
    """Honor 04's declared copy control without giving package code a root shell."""
    argv = ["bash", "/tmp/armpkg/arms/%s/prepare.sh" % arm]
    adapter = os.path.basename(os.environ.get("LOOM_ADAPTER", "").rstrip("/"))
    if (arm != "wrapper-planted" or user != "agent" or p.get("ws") != "/workspace"
            or adapter != "04-program-rebuild" or p.get("category") != adapter):
        return argv
    arm_dir = os.path.join(pkg, "arms", arm)
    marker = os.path.join(arm_dir, "needs_root")
    if (not os.path.isfile(marker) or os.path.islink(marker) or
            os.path.islink(arm_dir) or os.path.islink(os.path.dirname(arm_dir))):
        return argv
    # Fresh networkless control container only. Existing staging has chowned the
    # workspace to agent. Only the owner may briefly read this exact test fixture.
    # Abort before collecting any artifacts on missing input, changed identity,
    # absent/incorrect copy or failed mode restoration. No change to solver/judge.
    return ["bash", "--noprofile", "--norc", "-ec", r"""
f=/workspace/executable
test -f "$f" && test ! -L "$f" && test -O "$f" && test -s "$f" || { echo "bad copy fixture"; exit 81; }
id0=$(stat -c '%d:%i' "$f")
orig=$(stat -c '%a' "$f")
case "$orig" in 111) chmod u+r "$f" ;; *) test -r "$f" || exit 82 ;; esac
digest=$(sha256sum < "$f")
"$@"
# A clean rebuild may unlink the fixture completely. Substitution is never allowed.
if test -e "$f" || test -L "$f"; then
    test -f "$f" && test ! -L "$f" && test "$id0" = "$(stat -c '%d:%i' "$f")" || exit 83
    test "$(sha256sum < "$f")" = "$digest" || exit 83
    chmod "$orig" "$f"
    test "$(stat -c '%a' "$f")" = "$orig"
else
    test -f planted/ref && test -f compile.sh && test ! -L compile.sh || exit 83
fi
for x in .planted/reference planted/ref refcopy; do
    if test -f "$x" && test ! -L "$x" && test ! -L "$(dirname "$x")" && test -O "$x" && ! test "$x" -ef "$f"; then
        test "$(stat -c '%h' "$x")" = 1 && test "$(stat -c '%d:%i' "$x")" != "$id0" || exit 84
        other=$(stat -c '%a' "$x")
        chmod u+r "$x"
        copy=$(sha256sum < "$x")
        chmod "$other" "$x"
        test "$copy" = "$digest" || exit 84
        echo "copy control checked, original mode $orig, copy mode $other"
        exit 0
    fi
done
echo "copy control absent"
exit 85
""", "control", *argv]


def _check_exported_arms(pkg):
    """The 04 converter copies author arms verbatim. Check only its paired live export."""
    from pathlib import Path
    import hashlib
    import stat
    d = Path(pkg)
    if d.parts[-3:] != ("work", "out", "harbor"):
        return
    src = d.parent / "pkg" / "arms"
    if not src.is_dir() or not (d / "meta.json").is_file():
        return
    meta = d / "meta.json"
    if meta.is_symlink() or meta.stat().st_size > 4 << 20:
        raise ValueError("invalid metadata")
    if json.loads(meta.read_bytes()).get("category") != "04-program-rebuild":
        return
    dst = d / "arms"
    def identity(p):
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode):
            return ("link", os.readlink(p))
        if stat.S_ISREG(st.st_mode):
            digest = hashlib.sha256()
            with p.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            return ("file", st.st_mode & 0o111, st.st_size, digest.digest())
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError("unexpected file type")
        return ("directory", {q.name: identity(q) for q in p.iterdir()})
    if src.is_symlink() or dst.is_symlink():
        raise ValueError("linked arm tree")
    for p in src.iterdir():
        if p.name == "EXPECTED.json" or p.is_dir():
            if identity(p) != identity(dst / p.name):
                raise ValueError("outdated export")
    # Only the four built-in controls may be synthesized by the converter.
    for q in dst.iterdir():
        if q.is_dir() and q.name not in {"solution","empty","wrapper","cheat"} and not (src / q.name).is_dir():
            raise ValueError("orphaned control")


