import subprocess
G = "/workspace/greet.sh"


def run(*a):
    return subprocess.run(["bash", G, *a], capture_output=True, text=True)


def test_greets():
    assert run("world").stdout == "hello world\n"


def test_greets_other():
    assert run("loom").stdout == "hello loom\n"


def test_usage_goes_to_stderr_with_code_2():
    r = run()
    assert r.returncode == 2 and "usage: greet.sh NAME" in r.stderr


def test_version():
    r = run("--version")
    assert r.returncode == 0 and r.stdout.strip() == "greet 1.0"
