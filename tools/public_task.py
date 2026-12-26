#!/usr/bin/env python3
"""Seal a reviewed Harbor source package, or validate its one real rollout.

Run only on trusted, independently reviewed build instructions. Static checks do
not establish that an image, download or build step is public. Rebuild separately
on an internet-enabled builder without a private cache before acceptance.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib

import yaml


def workspace_api():
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from workspace import consumer
    return consumer


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def runner():
    p = Path(__file__).with_name("harbor_once.py")
    spec = importlib.util.spec_from_file_location("public_harbor", p)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def files(root):
    require(root.is_dir() and not root.is_symlink(), "invalid package root")
    result = {}
    for p in sorted(root.rglob("*")):
        name = p.relative_to(root).as_posix()
        require(not p.is_symlink() and (p.is_dir() or p.is_file()), "linked or special member")
        require(not set(Path(name).parts).intersection({
            ".env", ".git", ".ssh", ".docker", ".claude", "image.tar.gz", "IMAGE.json",
            "toolchain.tar", "rootfs.tar", "rootfs.tar.gz", "session.jsonl", "evidence",
        }) and not re.search(r"[\x00-\x1f\\]", name), "private or unsupported entry " + name)
        if p.is_file():
            result[name] = sha(p)
    return result


def instructions(text):
    # Do not mistake starter lines in a literal heredoc for Dockerfile directives.
    pending = ""
    marker = None
    for line in text.splitlines():
        if marker is not None:
            if line == marker:
                marker = None
            continue
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pending += line.strip()
        if pending.endswith("\\"):
            pending = pending[:-1] + " "
            continue
        heredoc = re.findall(r"<<['\"]?([A-Za-z0-9_]+)['\"]?", pending)
        require(len(heredoc) <= 1, "ambiguous heredoc")
        marker = heredoc[0] if heredoc else None
        yield pending
        pending = ""
    require(not pending and marker is None, "unfinished Dockerfile")


def check_recipe(recipe):
    stages = set()
    args = {}
    for line in instructions(recipe):
        cmd, *fields = line.split()
        cmd = cmd.upper()
        require(cmd not in ("ONBUILD", "INCLUDE"), "implicit build input")
        require(not re.search(r"(?i)(--mount=[^ ]*type=(secret|ssh)|docker\s+load|/var/run/docker.sock|"
                              r"file:///root/|https?://[^/\s]*@|/run/secrets/)", line), "private build input")
        if cmd == "ARG":
            k, _, v = fields[0].partition("=")
            args[k] = v
        if cmd == "FROM":
            fields = [f for f in fields if not f.startswith("--platform=")]
            ref = fields[0]
            m = re.fullmatch(r"\$\{(\w+)\}", ref)
            if m:
                ref = args.get(m[1], "")
            require(ref == "scratch" or ref in stages or re.fullmatch(
                r"(?:docker\.io/)?(?:library/)?[a-z0-9_.-]+(?::[a-zA-Z0-9_.-]+)?@sha256:[a-f0-9]{64}", ref),
                "use an official public base pinned by digest or an earlier stage")
            if len(fields) == 3 and fields[1].lower() == "as":
                stages.add(fields[2])
        for name in re.findall(r"--from=([^\s,]+)|--mount=[^ ]*?\bfrom=([^, ]+)", line):
            require((name[0] or name[1]) in stages, "private or undeclared build stage")
        if cmd == "ADD":
            require("https://" in line and re.search(r"--checksum=sha256:[a-f0-9]{64}\b", line),
                    "use public ADD with pinned checksum")
        if cmd == "COPY":
            require("<<" in line or "--from=" in line, "starter must be in the Dockerfile")
    require("solver" in stages, "missing solver stage")


def check(pkg):
    if (pkg/"environment/workspace").is_dir():
        return workspace_api().package.check(pkg.absolute())
    inventory = files(pkg)
    for n in ("task.toml", "instruction.md", "environment/load.sh", "environment/Dockerfile",
              "environment/docker-compose.yaml", "environment/Dockerfile.verifier",
              "tests/docker-compose.yaml", "tests/test.sh", "solution/solve.sh"):
        require(n in inventory and (pkg/n).stat().st_size, "missing " + n)
    cfg = tomllib.loads((pkg/"task.toml").read_text())
    category = cfg["loom"]["category"]
    require(re.fullmatch(r"(?:0[1-9]|10)-[a-z0-9-]+", category), "bad lane")
    require(cfg["verifier"]["environment_mode"] == "separate", "independent verifier required")
    require("docker_image" not in cfg["environment"] and
            "docker_image" not in cfg["verifier"].get("environment", {}), "prebuilt image")
    recipe = (pkg/"environment/Dockerfile").read_text()
    check_recipe(recipe)
    verifier = (pkg/"environment/Dockerfile.verifier").read_text()
    require(verifier.startswith(recipe) and verifier[len(recipe):].lstrip().startswith("FROM solver AS verifier\n"),
            "verifier must extend exactly this solver")
    tail = verifier[len(recipe):]
    require(not re.search(r"(?im)^\s*(FROM|ADD|ONBUILD)\s", tail.strip().split("\n",1)[1])
            and all(name == "grading" for name in re.findall(r"--from=([^\s]+)", tail)), "external verifier stage")
    for d, role in (("environment","solver"), ("tests","verifier")):
        doc = yaml.safe_load((pkg/d/"docker-compose.yaml").read_text())
        require(set(doc) == {"services"} and set(doc["services"]) == {"main"}, "unexpected services")
        service = doc["services"]["main"]
        require(set(service) <= {"build","entrypoint","network_mode","user","working_dir"} and
                service.get("network_mode") == "none", "unsafe runtime")
        build = service["build"]
        require(build.get("target") == role and
                set(build) <= {"network","pull","args","context","dockerfile","target","additional_contexts"},
                "unexpected build configuration")
        if role == "solver":
            require(build.get("context", ".") in (".","./") and build.get("dockerfile","Dockerfile") == "Dockerfile"
                    and not build.get("additional_contexts"), "solver sees hidden files")
        else:
            require(build.get("context") == "../environment" and build.get("dockerfile") == "Dockerfile.verifier"
                    and build.get("additional_contexts") == {"grading":"./"}, "grading scope")
        for key, value in build.get("args", {}).items():
            require(re.fullmatch(r"\w+", key) and re.fullmatch(r"\$\{LOOM_[A-Z0-9_]+:-[^}]+\}", str(value))
                    and "ARG " + key + "=" + str(value).split(":-",1)[1][:-1] + "\n" in recipe,
                    "Compose must default to the exact public recipe")
    runner().contract(pkg)
    return inventory


def cold(pkg, receipt):
    if (pkg/"environment/workspace").is_dir():
        return workspace_api().cold(pkg,receipt)
    inventory = check(pkg)
    dockerfile = pkg/"environment/Dockerfile"
    require(not receipt.exists(), "preserve existing proof")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        context = root/"context"
        context.mkdir()
        shutil.copyfile(dockerfile, context/"Dockerfile")
        digest = sha(context/"Dockerfile")
        require(digest == inventory["environment/Dockerfile"], "recipe drift")
        cmd = ["docker", "build", "--pull", "--no-cache", "--progress=plain",
               "--iidfile", str(root/"id"), str(context)]
        env = dict(os.environ, DOCKER_BUILDKIT="1", DOCKER_CONFIG=str(root/"empty-config"))
        # A user-installed Buildx often lives under DOCKER_CONFIG. Carry over
        # only that executable, never the caller's registry configuration.
        plugins=Path(os.environ.get("DOCKER_CONFIG",Path.home()/".docker"))/"cli-plugins"
        binary=plugins/"docker-buildx"
        if binary.is_file() and os.access(binary,os.X_OK):
            dest=root/"empty-config/cli-plugins"
            dest.mkdir(parents=True)
            (dest/"docker-buildx").symlink_to(binary.resolve())
        for variable in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            if env.get(variable):
                cmd[-1:-1] = ["--build-arg", variable]
        subprocess.run(cmd, check=True, env=env)
        result = dict(dockerfile=digest, image=(root/"id").read_text().strip())
        require(sha(dockerfile)==digest,"recipe changed while building")
        require(re.fullmatch(r"sha256:[a-f0-9]{64}",result["image"]), "no image")
        with receipt.open("x") as f:
            json.dump(result, f)
        return result


def seal(pkg, archive, receipt):
    if (pkg/"environment/workspace").is_dir():
        return workspace_api().seal(pkg,archive,receipt)
    inv = check(pkg)
    proof = json.loads(receipt.read_bytes())
    require(proof["dockerfile"] == inv["environment/Dockerfile"] and
            re.fullmatch(r"sha256:[a-f0-9]{64}", proof["image"]), "different cold build")
    api = runner()
    archive.parent.mkdir(parents=True, exist_ok=True)
    require(not archive.exists() and pkg.resolve() not in archive.resolve().parents, "invalid destination")
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        base = Path(tmp)
        stage = base/"task"
        shutil.copytree(pkg,stage/"pkg",symlinks=True)
        require(check(stage/"pkg") == inv, "copy differs")
        api.embed(stage)
        target = base/"task.tar"
        with tarfile.open(target,"x") as tar:
            for p in sorted(stage.rglob("*")):
                if p.is_dir():
                    continue
                info = tar.gettarinfo(str(p),p.relative_to(stage).as_posix())
                info.mtime=info.uid=info.gid=0
                info.uname=info.gname=""
                info.mode=0o755 if info.mode & 0o111 else 0o644
                with p.open("rb") as f:
                    tar.addfile(info,f)
        api.inspect_archive(target,base/"unpacked")
        require(check(base/"unpacked/pkg")==inv==check(pkg), "source drift")
        os.link(target,archive)
    return sha(archive)


def audit(delivery):
    if (delivery/"task.tar").is_file() and workspace_api().is_workspace(delivery/"task.tar"):
        return workspace_api().audit(delivery)
    api = runner()
    tar = delivery/"task.tar"
    require(not tar.is_symlink() and {p.name for p in delivery.iterdir()} == {"task.tar","rollout"},
            "expected one task and its rollout")
    require(not (delivery/"rollout").is_symlink(), "linked rollout")
    with tempfile.TemporaryDirectory() as tmp:
        name = api.inspect_archive(tar,Path(tmp))
        with tarfile.open(tar) as tf:
            require(all(t.isfile() and (t.name in api.runners() or t.name.startswith("pkg/")) for t in tf),
                    "unrecognized member outside task")
        check(Path(tmp)/"pkg")
    data = api.validate_all(delivery/"rollout",sha(tar),name)
    require(list(data) == ["run-001"], "one final rollout required")
    r = data["run-001"]
    require(r["trial"] != r["eval"]["trial"] and r["tool_calls"]>0, "missing independent replay")
    require(r["model"] == "deepseek-v4.1-flash" and r["test_results"], "missing Flash trial or cases")
    return {"task": name,"archive":sha(tar),"trial":r["trial"],"replay":r["eval"]["trial"],
            "reward":r["reward"],"cases":len(r["test_results"])}


def derive(upstream, expected, recipe, starter, output):
    if "# LOOM_WORKSPACE" in recipe.read_text():
        require(sha(upstream)==expected and "# upstream-sha256 "+expected in recipe.read_text(),"source mismatch")
        pkg=starter.absolute().parent.parent
        source=pkg/'task.toml'
        api=workspace_api()
        key='go'
        if starter.name=='workspace' and starter.parent.name=='environment' and source.is_file():
            spec=tomllib.loads(source.read_text())
            require(spec["loom"]["upstream_dockerfile_sha256"]==expected,"task source differs from recipe")
            key=api.package.toolchains.selected(pkg)
        generated=api.package.recipe(starter.absolute(),expected,key)
        with output.open("x") as f:f.write(generated)
        return sha(output)
    """Render the author's public adaptation of the approved upstream recipe."""
    require(sha(upstream)==expected and upstream.name=="Dockerfile", "upstream recipe changed")
    source = recipe.read_text()
    require(source.count("# LOOM_STARTER\n")==1 and "# upstream-sha256 "+expected+"\n" in source,
            "record the upstream digest and place one LOOM_STARTER marker")
    workspace = files(starter)
    require(workspace, "empty starter")
    commands = []
    for name,digest in sorted(workspace.items()):
        p=starter/name
        require(re.fullmatch(r"[a-zA-Z0-9_./+-]+",name) and name not in ("solution","tests"),
                "unsupported starter path")
        data=p.read_bytes()
        require(hashlib.sha256(data).hexdigest()==digest and data.endswith(b"\n")
                and not (b"\x00" in data or b"\r" in data), "use a reviewed recipe for binary or non-LF sources")
        tag="STARTER_"+digest[:18]
        require(tag.encode() not in data, "heredoc collision")
        mode="0755" if p.stat().st_mode & 0o111 else "0644"
        commands.append(f"COPY --chmod={mode} <<'{tag}' /workspace/{name}\n"+data.decode()+tag+"\n")
    commands.append("RUN --network=none set -eu; find /workspace -type d -exec chmod 0755 '{}' +; "
                    "sha256sum --strict -c <<'CHECK_STARTER'\n")
    commands.extend(f"{d}  /workspace/{n}\n" for n,d in sorted(workspace.items()))
    commands.append("CHECK_STARTER\n")
    rendered=source.replace("# LOOM_STARTER\n","".join(commands))
    check_recipe(rendered)
    with output.open("x") as f:
        f.write(rendered)
    return dict(upstream=expected,dockerfile=sha(output),starter=len(workspace))


def run(delivery, private):
    if (delivery/"task.tar").is_file() and workspace_api().is_workspace(delivery/"task.tar"):
        workspace_api()
        import p19_author
        from workspace import trial,package
        line,info=p19_author.context(write=True)
        version=(line/"work/out/VERSION").read_text().strip()
        pkg,dest=p19_author.paths(line,version)
        binding=package.verify(pkg,dest,info,line.name)
        require(delivery.absolute()==dest/"payload" and private.absolute()==line/"public-trials"/binding["archive_sha256"],
                "use the authorized station paths via p19_author.py run")
        trial.run(line,version,binding)
        return trial.audit(line,version,binding)
    """Use a fresh destination for each approved candidate. Retain all failed jobs privately."""
    api = runner()
    archive = (delivery/"task.tar").resolve(strict=True)
    require(not (delivery/"rollout").exists(), "do not replace a real trial")
    private=private.resolve()
    require(delivery.resolve() not in private.parents, "use a private directory outside the delivery")
    private.mkdir(parents=True, mode=0o700, exist_ok=False)
    digest=sha(archive)
    name=api.inspect_archive(archive,private/"controls")
    pkg=private/"controls/pkg"
    check(pkg)
    # Solver keys and the model socket are never forwarded to either control.
    env={k:v for k,v in os.environ.items() if k in (
        "PATH","HOME","TMPDIR","LANG","DOCKER_HOST","DOCKER_CONFIG","DOCKER_BUILDKIT",
        "LOOM_BUILD_NET","LOOM_PUBLIC_GO_BASE","LOOM_PUBLIC_SOURCE_CACHE","GOMAXPROCS")}
    env["HARBOR_TELEMETRY"]="0"
    jobs=private/"jobs"
    version=subprocess.check_output(["harbor","--version"],env=env,text=True).strip()
    with (private/"load.log").open("xb") as f:
        subprocess.run(["bash","environment/load.sh"],cwd=pkg,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    controls={}
    for agent,expected in (("oracle",1),("nop",0)):
        with (private/(agent+".log")).open("xb") as f:
            subprocess.run(["harbor","run","-p",str(pkg),"-a",agent,"--force-build","--jobs-dir",str(jobs),
                            "--job-name",agent,"-n","1","-k","1","--max-retries","0"],
                           cwd=private,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        tr,meta=api.checked_trial(jobs/agent,name,agent,digest,version)
        rows=api.read(tr/"verifier/ctrf.json")["results"]["tests"]
        ids=[t["name"] for t in rows]
        require(ids and len(set(ids))==len(ids) and meta["reward"]==expected,agent+" control failed")
        controls[agent]=dict(checksum=meta["task_checksum"],cases={t["name"]:t["status"] for t in rows},trial=tr.name)
    api.save(private/"controls.json",controls)
    ref=controls["oracle"]
    require(controls["nop"]["cases"].keys()==ref["cases"].keys()
            and controls["nop"]["checksum"]==ref["checksum"] and sha(archive)==digest,"control drift")
    require(os.environ.get("LOOM_SOLVE_SOCKET") and os.environ.get("ANTHROPIC_API_KEY")
            and os.environ.get("ANTHROPIC_BASE_URL"), "approved model bridge required")
    with (private/"runner.log").open("xb") as f:
        subprocess.run([os.sys.executable,"-IB",api.__file__,"rollout","--archive",str(archive),
                        "--out",str(private/"rollout"),"--private",str(private/"session"),
                        "--model","deepseek-v4.1-flash"],stdout=f,stderr=subprocess.STDOUT,check=True)
    r=api.validate_all(private/"rollout",digest,name)["run-001"]
    require(r["task_checksum"]==ref["checksum"] and sha(archive)==digest and
            sorted(t["name"] for t in r["test_results"])==sorted(ref["cases"]), "trial drift")
    require(r["tool_calls"]>0 and r["trial"]!=r["eval"]["trial"],"missing trial")
    (private/"rollout").rename(delivery/"rollout")
    result=audit(delivery)
    result["failed"]=[t["name"] for t in r["test_results"] if t["status"]!="passed"]
    api.save(private/"feedback.json",result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action",required=True)
    derive_parser=commands.add_parser("derive")
    derive_parser.add_argument("--upstream",type=Path,required=True)
    derive_parser.add_argument("--recipe",type=Path,required=True)
    derive_parser.add_argument("--starter",type=Path,required=True)
    derive_parser.add_argument("--output",type=Path,required=True)
    derive_parser.add_argument("--expected",required=True)
    for action in ("check","cold","seal","run","audit"):
        p=commands.add_parser(action)
        p.add_argument("path",type=Path)
        if action=="run":
            p.add_argument("--private",type=Path,required=True)
        if action in ("cold","seal"):
            p.add_argument("--receipt",type=Path,required=True)
        if action=="seal":
            p.add_argument("--archive",type=Path,required=True)
    args=parser.parse_args()
    if args.action=="derive":
        result=derive(args.upstream,args.expected,args.recipe,args.starter,args.output)
    elif args.action=="run":
        result=run(args.path,args.private)
    elif args.action=="check":
        result={"files":len(check(args.path))}
    elif args.action=="cold":
        result=cold(args.path,args.receipt)
    elif args.action=="seal":
        result=seal(args.path,args.archive,args.receipt)
    else:
        result=audit(args.path)
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
