"""Run one process per input. The grader alone knows the expected results."""

CASES = (
    ("empty", "", "identity"),
    ("ordinary", "gzip", "gzip"),
    ("unsupported", "br, deflate", "deflate"),
    ("order", "deflate;q=0.8, gzip;q=0.5", "deflate"),
    ("refusal", "gzip;q=0", "identity"),
    ("other-coding", "deflate;q=0", "identity"),
    ("fallback", "gzip;q=0, deflate", "deflate"),
    ("spelling", "GZip ; Q = 0.000, DEFLATE", "deflate"),
)


def evaluate(run, check):
    for name, header, expected in CASES:
        reply = run(["python3", "-IB", "choose.py", header], text=True, timeout=5)
        check(name, reply.returncode == 0 and reply.stdout == expected + "\n")
