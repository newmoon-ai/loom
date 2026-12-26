"""Verify the complete checkpoint identity. A checkpoint never implies publication rights."""
from pathlib import Path
import hashlib
import json
import re

LANES = {'01': '01-bugfix', '02': '02-feature', '03': '03-terminal', '04': '04-program-rebuild', '05': '05-spec-to-repo', '06': '06-refactor', '07': '07-migration', '08': '08-ci-gates', '09': '09-test-eng', '10': '10-env-build'}
ROOT = Path(__file__).resolve().parents[3] / "local/lanes"

def need(ok):
    if not ok:
        raise ValueError("invalid P19 checkpoint (not eligible for publication)")

def raw(path):
    need(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1)
    return path.read_bytes()

def sha(path):
    return hashlib.sha256(raw(path)).hexdigest()

RELEASE_KINDS = {"repo2env-checkpoint-v221": "V221",
                 "repo2env-checkpoint-v224": "V224",
                 "repo2env-checkpoint-c551503-1k": "c551503-1k"}


def project_readback(payload):
    """Keep only archive proof fields and the digest of the original receipt."""
    need(isinstance(payload, bytes))
    source = json.loads(payload)
    need(isinstance(source, dict) and isinstance(source.get("release"), dict)
         and isinstance(source.get("files"), dict))
    out = {k:source.get(k) for k in ("verified", "state", "version", "repo", "repo_id",
                                      "iid", "revision", "dockerfile_sha256")}
    out["release"] = source["release"].get("name")
    out["readback_sha256"] = hashlib.sha256(payload).hexdigest()
    out["files"] = {}
    for key, obj in source["files"].items():
        need(isinstance(obj, dict))
        out["files"][key] = {field:obj.get(field) for field in ("bytes", "sha256")}
    return out


def _verify_readback(data, meta, rid):
    """Match the five objects recorded at intake without copying transport details."""
    proof = meta.get("readback")
    need(isinstance(proof, dict) and proof.get("verified") is True
         and proof.get("state") == "READBACK_VERIFIED"
         and proof.get("version") == proof.get("release") == meta["version"]
         and proof.get("repo_id") == proof.get("repo") == rid
         and proof.get("iid") == meta["id"] and proof.get("revision") == meta["commit"]
         and proof.get("dockerfile_sha256") == meta["parts"]["Dockerfile"][1])
    digest = data.get("readback_sha256")
    need(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest)
         and digest == proof.get("readback_sha256"))
    files = proof.get("files")
    need(isinstance(files, dict) and set(files) == {rid+"/"+n for n in meta["parts"]})
    for name, (size, h) in meta["parts"].items():
        obj = files[rid+"/"+name]
        need(isinstance(obj, dict) and type(obj.get("bytes")) is int
             and obj["bytes"] == size and obj.get("sha256") == h)


def _verify_source(data, meta, start, home, rid):
    """Match the two local packaging receipts and an independent offline load."""
    need("readback" not in meta and "readback_sha256" not in data)
    evidence = home / "source.json"
    need(evidence.is_file() and not evidence.is_symlink())
    digest = sha(evidence)
    need(digest == data.get("source_proof_sha256") == meta.get("transfer") == start.get("load"))
    proof = json.loads(raw(evidence))
    need(isinstance(proof, dict) and proof.get("repo") == rid
         and proof.get("iid") == meta["id"] and proof.get("commit") == meta["commit"]
         and type(proof.get("loaded")) is bool
         and proof.get("host") == meta.get("source_host")
         and isinstance(proof.get("host"), str)
         and re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", proof["host"]))
    for key in ("checkpoint", "result", "manifest"):
        value = proof.get(key)
        need(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value))
    need(proof["checkpoint"] == meta.get("source_sha256") == data.get("checkpoint_sha256")
         and proof["result"] == meta.get("result_sha256") == data.get("result_sha256")
         and proof["manifest"] == data.get("selection_sha256"))
    hashes = proof.get("hashes")
    need(isinstance(hashes, dict) and hashes == meta["parts"]
         and all(type(value[0]) is int for value in hashes.values()))


def checkpoint(data,meta,start,home,rid):
    """Distinguish locally packaged sources from verified releases and legacy checkpoints."""
    key=data.get("manifest_kind")
    need(key is None or isinstance(key,str))
    version=RELEASE_KINDS.get(key)
    if version != "c551503-1k":
        need(not {"source_proof_sha256","selection_sha256","checkpoint_sha256","result_sha256"}.intersection(data)
             and not {"transfer","source_host","source_sha256","result_sha256"}.intersection(meta))
    if version is None:
        need(key in ("checkpoint-index",None)
             and data.get("upstream_version") not in RELEASE_KINDS.values()
             and meta.get("version") not in RELEASE_KINDS.values()
             and "readback" not in meta and "readback_sha256" not in data
             and not (isinstance(meta.get("receipt"),dict)
                      and meta["receipt"].get("version") in RELEASE_KINDS.values()))
        need(data["docker"]=="checkpoints/review/"+meta["batch"]+"/"+rid)
        return
    batch=meta["batch"]
    need(isinstance(batch,str) and re.fullmatch(r"[a-z0-9][a-z0-9_.-]*",batch))
    need(data.get("upstream_version")==meta.get("version")==version and
         data["docker"]=="checkpoints/logs/"+batch+"/runs/"+rid+"/checkpoint")
    parts=meta["parts"]
    need(isinstance(parts,dict) and set(parts)=={"Dockerfile","HANDBOOK.md","README.md","image.tar.gz","build-log.tar.gz"})
    for name,value in parts.items():
        need(isinstance(value,list) and len(value)==2 and type(value[0]) is int and value[0]>0
             and isinstance(value[1],str) and re.fullmatch(r"[0-9a-f]{64}",value[1]))
        if name in ("Dockerfile","HANDBOOK.md","README.md"):
            need(sha(home/name)==value[1] and (home/name).stat().st_size==value[0])
    need(data.get("readme_sha256")==parts["README.md"][1]
         and data.get("build_log_sha256")==parts["build-log.tar.gz"][1])
    need(data.get("probe_sha256")==sha(home/"start.json") and start.get("offline") is True
         and start.get("clean") is True and re.fullmatch("[0-9a-f]{40}",str(start.get("tree"))))
    receipt=meta.get("receipt")
    need(isinstance(receipt,dict) and type(receipt.get("build_rc")) is int and receipt["build_rc"]==0
         and receipt.get("revision")==meta["commit"] and receipt.get("iid")==meta["id"]
         and receipt.get("repo")==rid and receipt.get("dockerfile_sha256")==parts["Dockerfile"][1]
         and re.fullmatch("[0-9a-f]{64}",str(receipt.get("confirmation_sha256")))
         and re.fullmatch("[0-9a-f]{64}",str(receipt.get("receipt_sha256"))))
    # V221 was already in use before projected readbacks were supported.
    need(receipt.get("version", "V221") == version)
    if version=="c551503-1k":
        _verify_source(data,meta,start,home,rid)
    elif version=="V224" or "readback" in meta or "readback_sha256" in data:
        _verify_readback(data,meta,rid)
    need(data.get("facts_sha256")==sha(home/"facts.json"))
    facts=json.loads(raw(home/"facts.json"))
    need(facts["repo"]==rid and facts["image"]==meta["id"] and facts["probe_empty"] is False
         and type(facts.get("probe_rc",0)) is int and facts.get("probe_rc",0)==0)


def check(line, repo_id=None, adapter=None):
    line = Path(line)
    idx = line.parents[1].name
    pool=line.parents[2]
    need(pool==ROOT or (pool.name=='lanes' and pool.parent.parent==ROOT.parent and
         re.fullmatch(r'wave(?:[2-9]|[1-9][0-9]+)',pool.parent.name)))
    need(idx in LANES and line.parent == pool/idx/"lines" and line.resolve()==line)
    if adapter is not None:
        need(Path(adapter) == Path(__file__).resolve().parents[2]/"adapters"/LANES[idx])
    need(raw(line/"PUBLISH-HOLD").startswith(b"Local checkpoint."))
    data = json.loads(raw(line/"intake.json"))
    rid = repo_id or raw(line/"REPO_ID").decode().strip()
    if (line/"REPO_ID").exists():
        need(raw(line/"REPO_ID").decode().strip() == rid)
    need(re.fullmatch(r"[a-zA-Z0-9._-]+__[a-zA-Z0-9._-]+",rid) and rid==data["repo"])
    suffix = data.get("variant","")
    need(isinstance(suffix,str) and (not suffix or re.fullmatch(r"-q[0-9]{2}",suffix)))
    need(line.name == "p19-"+idx+"-"+rid.lower()+suffix)
    need(data["pipeline"]==LANES[idx] and data["upstream_status"]=="checkpoint" and data["publishable"] is False)
    home = pool/idx/"superset"/rid
    need(home.resolve()==home)
    meta=json.loads(raw(home/"input.json"))
    start=json.loads(raw(home/"start.json"))
    need(meta["verified"] is True and start["ok"] is True and meta["repo"]==start["repo"]==rid)
    need(meta["id"]==start["id"]==data["config_digest"] and re.fullmatch("sha256:[a-f0-9]{64}",meta["id"]))
    need(data["commit"]==meta["commit"]==start["commit"] and re.fullmatch("[a-f0-9]{40}",meta["commit"]))
    need(data["manifest_digest"]=="sha256:"+sha(home/"input.json") and meta["batch"]==start["batch"])
    checkpoint(data,meta,start,home,rid)
    need(meta["parts"]["image.tar.gz"][1]==data["archive_sha256"] and re.fullmatch("[a-f0-9]{64}",data["archive_sha256"]))
    for filename,key in (("Dockerfile","dockerfile_sha256"),("HANDBOOK.md","handbook_sha256")):
        need(sha(home/filename)==data[key]==meta["parts"][filename][1])
    if pool!=ROOT or suffix:
        need(data.get("scope_sha256")==sha(line/"DESIGN-SCOPE.md"))
    return data


def admit(line,rid,adapter):
    import os
    import subprocess
    data=check(Path(line),rid,adapter)
    daemon=os.environ.get('LOOM_FORCE_DOCKER_HOST') or os.environ.get('LOOM_DOCKER_HOST','')
    need(os.environ.get('LOOM_BATCH')=='P19-checkpoint' and daemon.startswith('unix:///') and
         os.environ.get('DOCKER_HOST')==daemon)
    iid=data['config_digest']
    got=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',iid],text=True,timeout=600)
    need(got.strip()==iid)
    return data


if __name__=='__main__':
    import sys
    admit(*sys.argv[1:])
    print('Local checkpoint verified. Publication is disabled.')
