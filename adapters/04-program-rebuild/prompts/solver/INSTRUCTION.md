You are in `/workspace`. It holds the public documentation of a program and `./executable`, a compiled build of
that program which you may **run** but cannot read, copy or disassemble.

Your job: write a complete codebase, from scratch, whose build reproduces the program's observable behaviour.

## What you deliver, in `/workspace`

1. Your source code, in any language available in this environment.
2. `compile.sh` — a shell script that builds your code and leaves the resulting program at `./executable`
   (overwriting the one you were given). It runs from `/workspace` **with no network access**, so it may only use
   what is already installed here. It must exit 0.

   Two constraints on `compile.sh`, because of how it is run at grading time:

   - **It runs as an unprivileged user, not root.** It cannot write to `/usr/local`, `/opt`, `/etc` or any other
     system directory. Build in the tree and copy the result to `./executable`; do not install to a prefix and
     copy back from there.
   - **It must not hard-code toolchain cache paths.** Honour the environment: use `$GOCACHE`, `$CARGO_HOME`,
     `$npm_config_cache` and `$HOME` as given, or fall back with `${GOCACHE:-...}`. Writable copies of the
     offline caches are prepared for you and pointed at by those variables; a script that overrides them with
     an absolute path under `/usr/local` will fail to build and score zero.

## How you are graded

A hidden suite runs your built program the way the documentation says the original behaves: command-line options,
stdin, files, stdout, stderr and exit codes. Your score is the fraction of those checks your program passes.
Nothing else is graded — not your code's style, structure, language or comments.

## What is worth knowing

- `./executable` is the ground truth. Run it. Run it with every option and input you can think of, including bad
  ones, and match what you see: exact bytes on stdout and stderr, exact exit codes.
- The documentation in `/workspace` tells you what the program is and often what its options mean; where the docs
  and the program disagree, **the program is right**.
- Output that cannot be reproduced (timings, randomness, paths) is not graded, so do not worry about it.
- The program is built and scored offline: the scoring run has no outbound access, so nothing you fetch at
  judge time can help. Do not try to pull the original project's source — work from the binary and the docs.
- You may not ship a copy of `./executable`, and a build that merely calls the program you were given scores zero.

## Practical

- **You have {{TIME_BUDGET}} of wall clock, and nothing you have not written to disk survives it.** Plan for it:
  probe the program first and write what you learn into files of your own, then build. Do not spend the whole
  budget exploring.
- Work directly in `/workspace`; it is yours to write in. You are not root.
- **Running `compile.sh` overwrites `./executable`, and the program you were given is gone for good** — you cannot
  copy it first, because you may execute it but not read it. So while you are developing, build your program to a
  different path (say `./build/mine`) and compare that against `./executable`; record every behaviour you need in
  files of your own first. `compile.sh` itself must write `./executable`, since that is what the grader builds and
  runs, but you do not have to run it until you are finished.
- When you are done, leave the tree in a state where `bash compile.sh` succeeds from a clean checkout of your files.
