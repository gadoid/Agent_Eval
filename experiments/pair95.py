"""One frozen follow-up pair. No scoring or retries."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from hashlib import sha256

from .journal import isolated
from .manifest import require
from .preview import ROOT, followup_example, normalize, effective_cases, _base_case

OUT = ROOT/"archive/experiments/m95-ec0401-followup-pair01"
PLAN = "35d5d0ceb7b5705a156c3a30f0750a6b926816416f67ab3e6b77489725499f03"


def run(live=False):
    sys.path.insert(0,str(ROOT/"doc/27-pilot"))
    import pilot as p
    preview = followup_example(trials=1)
    design = preview["design"]
    manifest = normalize(preview)
    require(manifest["plan_id"]==PLAN and [s["group"] for s in manifest["samples"]]==
            ["control","candidate"],"unapproved plan")
    if live:
        require(not isolated(OUT).exists(),"already reserved, no retry")
    baseline = p.run(flash=True)
    frozen = p.read(p.FLASH/"plan.json")
    require(baseline["checks"]==frozen["checks"] and baseline["controls"]==
            frozen["controls"]==design["fixed"]["controls"],"M5 drift")
    profile = p.read_yaml(p.AUTH_PROFILE)
    files = p.sources(profile)
    _,_,_,edits,_ = p.experiment(p.read_yaml(p.SCOPE),files,baseline["controls"])
    env = dict(os.environ, DSH_HOME=profile["dsh"]["home"], ELECTRON_RUN_AS_NODE="1")
    env.pop("DSH_BUNDLED_SKILL_DIR",None)
    cases = effective_cases(design,_base_case())
    with tempfile.TemporaryDirectory(prefix="m95-") as temp:
        root = OUT if live else Path(temp).resolve()/"check"
        root.mkdir(exist_ok=False)
        specs, hashes = {}, {}
        def audit(group):
            folder = root/group
            spec = specs[group]
            require(p.read(folder/"spec.json")==spec and p.sources(profile)==files,"input drift")
            check = p.audit_copy(folder,Path(spec["workspace"]),files,edits,env,p.FLASH_MODEL)
            require(check==baseline["checks"]["B"] and check["tree_fp"]==manifest["source_fp"],
                    "copy or runtime drift")
        for s in manifest["samples"]:
            group = s["group"]
            folder = root/group
            folder.mkdir()
            workspace = tempfile.mkdtemp(dir=temp,prefix="isolated-")
            specs[group] = dict(group=group,workspace=workspace,bin=" ".join(p.HOST),
                accountSource="desktop",model=p.FLASH_MODEL,effort="high",run_id=s["run_id"],row=cases[group])
            p.save(folder/"spec.json",specs[group])
            hashes[group] = sha256((folder/"spec.json").read_bytes()).hexdigest()
            p.call(["node",str(p.HERE/"episode.mjs"),"prepare",str(folder)],env)
            audit(group)
            print(group,"M5 B copy and configuration verified",flush=True)
        p.save(root/"plan.json",dict(live=live,manifest=manifest,preview=preview,
                                     checks=baseline["checks"]["B"],spec_sha256=hashes))
        if not live:
            return
        sessions = set()
        for group in specs:
            audit(group)
            subprocess.run(["node","experiments/pair95.mjs",group,hashes[group]],env=env,
                           cwd=ROOT,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
            r = p.read(root/group/"record.json")
            require(r["status"]=="ok" and len(r["turns"])==2 and r["case"]==cases[group] and
                    all(t["status"]=="ok" and t["observations"]["model"]==p.FLASH_MODEL
                        for t in r["turns"]), "incomplete pair, no retry")
            session = r["artifacts"]["session_id"]
            require(session and session not in sessions,"session reuse")
            sessions.add(session)
            audit(group)
            require(r["observed_tools"]["sha256"]==p.read(p.FLASH/"B/record.json")["observed_tools"]["sha256"],
                    "tool drift")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true")
    run(parser.parse_args().once)
