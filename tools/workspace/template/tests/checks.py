"""Replace this example with behavioral checks derived from instruction.md.

run(argv, *, cwd='/workspace', input=None, timeout=60, env=None, text=False)
executes as uid 2000, returns subprocess.CompletedProcess with exit code,
stdout and stderr (bytes, or str for text=True). Each invocation has a time
limit and no persistent child processes. Write builds to the agent TMPDIR or
a temporary directory owned by uid 2000. Keep /workspace unchanged.
check(unique_test_id, observed_bool, detail='') records one actual test.
Check missing answer files before calling run. A missing required answer
is a measured failure. Missing tools, harness faults or timeouts invalidate
the entire measurement even if a check catches an exception from run.
For in-process test drivers, verify that all expected checks finished.
The trusted checker must retain the expected results and compare observations.
A driver that imports the submission cannot attest its own success by printing
PASS, emitting a count or exiting zero. Exercise a no-op, an early normal exit,
a constant success marker and a wrong value against the real checker.
For JSON protocols use a consumer to collect actual return values or state
changes. Compare them here, outside of the submitted process. Never include
expected results in a request sent to the submission.
Raise on invalid measurements. Invalid tests never produce a zero reward.
Never execute submitted code as root, import from /workspace as root, or
accept a submission's own pass count or assertions as the verdict.
"""
def same_typed_json(actual, expected):
    """Example for a closed JSON schema with exact scalar types and ordered lists.

    Use field-specific checks if the public contract permits numeric equivalents,
    alternate representations, tolerances, additional keys, or different order.
    """
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            same_typed_json(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            same_typed_json(a, b) for a, b in zip(actual, expected))
    return actual == expected


def observed_bytes(result, expected, *, status=0, stderr=None):
    """Match the entire response only for a public byte-preservation contract.

    Keep run(..., text=False). Freeze complete expected bytes independently.
    Check stderr only if the contract specifies it. An incorrectly configured
    reader or fixture is a harness error, not a failed answer.
    """
    if type(status) is not int or not 0 <= status <= 255:
        raise ValueError('expected exit status must be between 0 and 255')
    if type(expected) is not bytes or type(result.stdout) is not bytes:
        raise TypeError('exact comparisons require a byte fixture and binary stdout')
    if stderr is not None and (type(stderr) is not bytes or type(result.stderr) is not bytes):
        raise TypeError('exact diagnostic comparisons require bytes')
    return (result.returncode == status and result.stdout == expected and
            (stderr is None or result.stderr == stderr))


def observed_json(result, expected):
    """Exact JSON protocol example. A transport success is not a behavioral result.

    Build expected independently before calling run. It must describe actual
    business data, including request IDs for a batch, not a pass/fail report.
    For other public formats use an equivalent comparison in this process.
    """
    import json
    import math
    def pairs(items):
        data=dict(items)
        if len(data)!=len(items):
            raise ValueError('duplicate key')
        return data
    def number(token):
        value=float(token)
        if not math.isfinite(value):
            raise ValueError('nonfinite number')
        return value
    if result.returncode!=0:
        return False
    try:
        actual=json.loads(result.stdout,object_pairs_hook=pairs,parse_float=number,parse_constant=number)
        return same_typed_json(actual,expected)
    except (ValueError,TypeError,OverflowError,RecursionError):
        return False


def evaluate(run, check):
    raise NotImplementedError('P19_REPLACE_ME')
    # A missing interpreter, timeout or harness error invalidates the run.
    # A program returning the wrong answer is a measured failure.
    interpreter = run(['python3', '-c', 'print(42)'], text=True)
    if interpreter.returncode or interpreter.stdout != '42\n':
        raise RuntimeError('interpreter preflight failed')
    result = run(['python3', 'example.py'],input='example\n',text=True)
    check('example.output', result.returncode==0 and result.stdout=='answer\n', result.stderr)
